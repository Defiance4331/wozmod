#!/usr/bin/env python3
"""Play the Windows release zip on real Windows, in the local Windows 11 virtual machine: one command.

    uv run python tools/windows_vm.py build/packaging/wozmod-<version>-windows.zip [--out DIR] [--keep]

It starts the machine, puts its copy of the game back to stock, unzips the release, and then does what a player does,
on the desktop and without administrator rights: installs from the three discs, starts the game, goes from the title to
a Dream Mode battle, runs forward in it, and closes the window. It passes when the install says it finished, the battle
clock runs, the player's officer moves, and wozmod's own log ends as a normal close does. The machine is then shut
down. --keep leaves it running, for a look by hand (http://127.0.0.1:8007); the next run shuts it down first.

A pass writes a receipt for the zip's SHA-256 (receipt()), which packaging/publish_release.py requires before a release
is published. OUT (default work/winvm/runs/TIME) keeps the logs, the steps and a screenshot of each.

The machine is a KVM guest in a container (IMAGE) with 8 GB of RAM and no GPU, so Direct3D 9 draws on Microsoft's
software renderer: slow, and no test of a graphics driver. Its disk and SSH key live in the main checkout's work/winvm/.
The game, the discs and the decryption programs come from the main checkout's work/harness.toml ([tests], with
[tests-windows] over it), mounted read-only.

The release DLL has no test mailbox, so the route reads the stock game's own memory to know where it is (WATCHED).
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import json
import math
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import checkout
import machine_lock
from prepare_run import check_save

IMAGE = "dockurr/windows@sha256:16fd7c39a3e48bb946d29c59dc6015942e5b900a1fa5d7e5552053bfc48ee2ea"
NAME = "winvm-win11"
LOCK = ".windows-vm.lock"
SSH, MONITOR, VIEWER = 2223, 7101, 8007
USER = "Docker"
HOME = "C:\\wozmod-check"
GAME = "C:\\Games\\MOZ"
# The image's name for the container's /shared: https://github.com/dockur/windows/blob/v5.00/readme.md
SHARE = "\\\\host.lan\\Data"
SAVE = "full-unlock"
DISCS = {"--wo1-x360": "WOZMOD_WO1_X360_ISO", "--wo2-x360": "WOZMOD_WO2_X360_ISO", "--wo2-psp": "WOZMOD_WO2_PSP_ISO"}
TOOLS = {"--x360-tool": "WOZMOD_X360_TOOL", "--psp-tool": "WOZMOD_PSP_TOOL"}
ZIP_NAME = re.compile(r"wozmod-(\d+\.\d+\.\d+)-windows\.zip")


def folder() -> Path:
    return checkout.work() / "winvm"


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def receipt(sha256: str) -> Path:
    """Where the pass of the zip with this SHA-256 is recorded."""
    return folder() / "passed" / f"{sha256}.json"


def inputs() -> dict[str, Path]:
    """The player's files by their name in work/harness.toml, with the Windows build of each decryption program."""
    tables = tomllib.loads(checkout.config().read_text(encoding="utf-8"))
    table = tables["tests"] | tables.get("tests-windows", {})
    names = ("WOZMOD_GAME", *DISCS.values(), *TOOLS.values())
    return {name: Path(table[name].removeprefix("Z:")).resolve(strict=True) for name in names}


def log_problems(log: str) -> list[str]:
    """What a finished game's runtime.log says went wrong; [] after a healthy run that was closed normally."""
    lines = [line for line in log.splitlines() if line.strip()]
    found = [line for line in lines if line.startswith("crash:") or "wozmod is off" in line]
    if not any(line.startswith("installed: English text") for line in lines):
        found.append("runtime.log does not say that the English text and the patches went in")
    if not lines or not lines[-1].startswith("process exit"):
        found.append(f"runtime.log does not end with a normal close: {lines[-1] if lines else 'it is empty'}")
    return found


def quoted(text: str) -> str:
    """text as a PowerShell literal."""
    return "'" + text.replace("'", "''") + "'"


def read_script(path: str) -> str:
    """PowerShell that base64-encodes path with FileShare.ReadWrite|Delete so open logs (runtime.log) never fail."""
    lit = quoted(path)
    return (f"if (Test-Path {lit}) {{ "
            f"$fs = [IO.FileStream]::new({lit}, [IO.FileMode]::Open, [IO.FileAccess]::Read, "
            "[IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete); "
            "$ms = [IO.MemoryStream]::new(); "
            "try { $fs.CopyTo($ms); [Convert]::ToBase64String($ms.ToArray()) } "
            "finally { $ms.Dispose(); $fs.Dispose() } }")


def default_cpu_cores() -> int:
    """Half the host threads, clamped to 4..16, for fast Windows installs without starving the host."""
    return min(16, max(4, (os.process_cpu_count() or 8) // 2))


class Machine:
    """The guest: PowerShell over SSH, keys and screenshots through QEMU's monitor."""

    KEYS = {":": "shift-semicolon", "\\": "backslash", "-": "minus", ".": "dot"}

    @staticmethod
    def start(files: dict[str, Path], *, width: int = 1920, height: int = 1080, cpu_cores: int | None = None) -> None:
        """Start the guest with files (name in SHARE: file or folder) mounted read-only."""
        disk = folder() / "storage/win11"
        if not (disk / "data.img").is_file():
            raise SystemExit(f"windows_vm: no machine in {disk}; {folder() / 'README.md'} says how to make one")
        cores = default_cpu_cores() if cpu_cores is None else cpu_cores
        settings = {"VERSION": "11", "RAM_SIZE": "8G", "CPU_CORES": str(cores), "DISK_SIZE": "64G", "ALLOCATE": "N",
                    "USERNAME": USER, "PASSWORD": "admin", "MONITOR": "7100", "WIDTH": str(width), "HEIGHT": str(height),
                    "VGA": f"virtio,xres={width},yres={height}", "AUDIO": "Y"}
        ports = {VIEWER: 8006, SSH: 22, MONITOR: 7100}
        subprocess.run(["docker", "run", "--detach", "--rm", "--name", NAME, "--device", "/dev/kvm", "--device", "/dev/net/tun",
                        "--cap-add", "NET_ADMIN", "--stop-timeout", "180", "--cpu-shares", "128",
                        *(f"--env={name}={value}" for name, value in settings.items()),
                        *(f"--publish=127.0.0.1:{host}:{inside}" for host, inside in ports.items()),
                        f"--volume={disk}:/storage",
                        *(f"--volume={path}:/shared/{name}:ro" for name, path in files.items()), IMAGE],
                       check=True, stdout=subprocess.DEVNULL)

    @staticmethod
    def stop() -> None:
        """Shut Windows down and wait until its container is gone, if there is one."""
        def there() -> str:
            return subprocess.run(["docker", "ps", "--all", "--quiet", "--filter", f"name=^{NAME}$"], check=True,
                                  capture_output=True, text=True, encoding="utf-8").stdout.strip()

        if there():
            subprocess.run(["docker", "stop", "--time", "180", NAME], check=True, stdout=subprocess.DEVNULL)
        while there():
            time.sleep(1)

    def ready(self, after: str = "", timeout: float = 300) -> str:
        """Wait for the player's desktop, of a start of Windows other than after; that start's time."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
                booted = self.run("if (Get-Process explorer -ea 0) "
                                  "{ (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('o') }", 30)
                if booted and booted != after:
                    return booted
            time.sleep(2)
        raise TimeoutError(f"Windows did not reach its desktop in {timeout:.0f} s")

    def command(self, script: str) -> list[str]:
        encoded = base64.b64encode(("$ProgressPreference='SilentlyContinue'; " + script).encode("utf-16-le")).decode()
        keys = folder() / "ssh"
        return ["ssh", "-i", str(keys / "id_ed25519"), "-p", str(SSH), "-o", "StrictHostKeyChecking=accept-new",
                "-o", f"UserKnownHostsFile={keys / 'known_hosts.win11'}", "-o", "ConnectTimeout=10", "-o",
                "LogLevel=ERROR", f"{USER}@127.0.0.1", f"powershell -NoProfile -EncodedCommand {encoded}"]

    def run(self, script: str, timeout: float = 60) -> str:
        """script's output; RuntimeError when it fails."""
        done = subprocess.run(self.command("$ErrorActionPreference='Stop'; " + script + "\nexit 0"), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        if done.returncode:
            raise RuntimeError(f"the guest refused: {script[:200]}\n{done.stdout[-500:]}{done.stderr[-1500:]}")
        return done.stdout.strip()

    def monitor(self, line: str) -> None:
        with socket.create_connection(("127.0.0.1", MONITOR), timeout=5) as link:
            link.settimeout(5)
            self._prompt(link)
            link.sendall(line.encode() + b"\n")
            self._prompt(link)

    @staticmethod
    def _prompt(link: socket.socket) -> None:
        seen = b""
        while b"(qemu)" not in seen:
            if not (more := link.recv(4096)):
                raise RuntimeError("QEMU's monitor closed")
            seen = (seen + more)[-64:]

    def key(self, name: str, hold: float = 0.15) -> None:
        """Press a key as the guest's keyboard; the game buffers it, so a slow frame does not lose it."""
        self.monitor(f"sendkey {name} {int(hold * 1000)}")
        time.sleep(hold)

    def open(self, path: str) -> None:
        """Open path as the player would, from the Run window: unlike desktop(), what it starts gets the keyboard."""
        self.key("meta_l-r")
        time.sleep(2)
        for letter in path.lower():
            self.key(self.KEYS.get(letter, letter), hold=0.03)
        self.key("ret")

    def read(self, path: str) -> str:
        """The text of a file in the guest; "" when there is none."""
        found = self.run(read_script(path))
        return base64.b64decode(found).decode("utf-8", errors="replace")

    def screenshot(self, path: Path) -> None:
        inside = "/tmp/wozmod-shot.png"
        subprocess.run(["docker", "exec", NAME, "rm", "-f", inside], check=True)
        self.monitor(f"screendump {inside} -f png")
        subprocess.run(["docker", "cp", "-q", f"{NAME}:{inside}", str(path)], check=True)

    def desktop(self, program: str, arguments: str = "") -> None:
        """Start program on the logged-in desktop as the player would: in its own folder, without administrator rights."""
        self.run(f"""$action = New-ScheduledTaskAction -Execute {quoted(program)} -WorkingDirectory (Split-Path {quoted(program)}) \
{'-Argument ' + quoted(arguments) if arguments else ''}
$who = New-ScheduledTaskPrincipal -UserId {USER} -LogonType Interactive -RunLevel Limited
$how = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -MultipleInstances Parallel
Register-ScheduledTask -TaskName wozmod-check -Action $action -Principal $who -Settings $how -Force | Out-Null
Start-ScheduledTask -TaskName wozmod-check""")


WATCHED = {
    "scene": (0x7C8518,),
    "title": (0xC5D608,),
    "dream": (0xC275E4,),
    "camp": (0xC268D8,),
    "map": (0xC26994,),
    "row": (0xC2699C,),
    "clock": (0x801ECC,),
    "x": (0x7DDC30 + 0x14, 0x40),
    "z": (0x7DDC30 + 0x14, 0x48),
}


class Game:
    """The running game's memory, read from outside it: the release DLL answers no questions. The guest sends every
    WATCHED value a few times a second; the SSH server there does not pass on input to a program that already waits for
    some, so nothing is asked. A WATCHED row is an address in the stock 1.00 program, then the offsets to follow from
    the value there."""

    READER = """$k = Add-Type -PassThru -Namespace W -Name K -MemberDefinition \
'[DllImport("kernel32.dll")] public static extern bool ReadProcessMemory(IntPtr h, IntPtr a, byte[] b, int n, out int r);'
$p = Get-Process OROCHI_Z -ErrorAction Stop | Select-Object -First 1; $h = $p.Handle; $b = New-Object byte[] 4; $r = 0
$paths = @(PATHS)
while (-not $p.HasExited) {
  $said = foreach ($path in $paths) {
    $v = [uint32]0; $at = [int64]0
    foreach ($step in $path) {
      $at = [int64]$v + $step
      if ($k::ReadProcessMemory($h, [IntPtr]$at, $b, 4, [ref]$r)) { $v = [BitConverter]::ToUInt32($b, 0) } else { $v = [uint32]0; break }
    }
    $v
  }
  [Console]::Out.WriteLine($said -join ' ')
  Start-Sleep -Milliseconds 150
}"""

    def __init__(self, machine: Machine):
        paths = ", ".join(f"@({', '.join(str(step) for step in path)})" for path in WATCHED.values())
        self.reader = subprocess.Popen(machine.command(self.READER.replace("PATHS", paths)), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.changed = threading.Condition()
        self.seen: dict[str, int] | None = None
        self.count, self.over = 0, False
        threading.Thread(target=self._follow, daemon=True).start()

    def _follow(self) -> None:
        for line in self.reader.stdout:
            with self.changed:
                self.seen = dict(zip(WATCHED, map(int, line.split()), strict=True))
                self.count += 1
                self.changed.notify_all()
        with self.changed:
            self.over = True
            self.changed.notify_all()

    def now(self, timeout: float = 30) -> dict[str, int]:
        """The values as they are after this call; ProcessLookupError once the game has ended."""
        with self.changed:
            asked = self.count
            if not self.changed.wait_for(lambda: self.count > asked + 1 or self.over, timeout):
                raise TimeoutError("the guest sent no memory values")
            if self.over:
                raise ProcessLookupError("the game ended")
            return self.seen

    def close(self) -> None:
        self.reader.kill()
        self.reader.wait()


class Session:
    """One run: its steps, each with a screenshot and a line in OUT/steps.txt."""

    def __init__(self, machine: Machine, out: Path):
        self.machine, self.out = machine, out
        self.began, self.steps = time.monotonic(), 0
        self.game: Game | None = None

    def note(self, text: str) -> None:
        line = f"{time.monotonic() - self.began:6.0f} s  {text}"
        print(line, flush=True)
        with (self.out / "steps.txt").open("a", encoding="utf-8") as log:
            log.write(line + "\n")

    def done(self, name: str) -> None:
        self.steps += 1
        self.machine.screenshot(self.out / f"{self.steps:02d}-{name.replace(' ', '-')}.png")
        self.note(name)

    def prepare(self, package: Path) -> None:
        """A stock game, an unpacked release, the save, and Windows as a player has it: administrators work without
        administrator rights until they agree to more (the image's setup turns that off)."""
        machine = self.machine
        booted = machine.ready()
        policy = "HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System"
        if machine.run(f"(Get-ItemProperty {policy}).EnableLUA") != "1":
            machine.run(f"Set-ItemProperty {policy} EnableLUA 1; Restart-Computer -Force")
            machine.ready(after=booted)
        self.done("Windows is up")
        machine.run(f"""robocopy {SHARE}\\game {GAME} /MIR /NP /NFL /NDL /R:2 /W:2 | Out-Null
if ($LASTEXITCODE -ge 8) {{ throw "robocopy: $LASTEXITCODE" }}
if (Test-Path {HOME}) {{ Remove-Item -Recurse -Force {HOME} }}
if (Test-Path $env:APPDATA\\wozmod) {{ Remove-Item -Recurse -Force $env:APPDATA\\wozmod }}
New-Item -ItemType Directory {HOME}\\tools | Out-Null
Copy-Item {SHARE}\\tools\\* {HOME}\\tools
Expand-Archive {SHARE}\\{package.name} {HOME}\\release
$saves = [Environment]::GetFolderPath('MyDocuments') + '\\KOEI\\Musou OROCHI Z\\Savedata'
New-Item -ItemType Directory -Force $saves | Out-Null
Copy-Item -Force {SHARE}\\save.dat $saves
$link = (New-Object -ComObject WScript.Shell).CreateShortcut('{HOME}\\game.lnk')
$link.TargetPath = '{GAME}\\OROCHI_Z.exe'; $link.WorkingDirectory = '{GAME}'; $link.Save()""", 1500)
        self.note("the game is stock and the release unpacked")

    def install(self, package: Path, found: dict[str, Path]) -> None:
        machine, log, status = self.machine, f"{HOME}\\install.log", f"{HOME}\\install.status"
        given = [f"{option} {SHARE}\\{option[2:]}.iso" for option in DISCS]
        given += [f"{option} {HOME}\\tools\\{found[name].name}" for option, name in TOOLS.items()]
        machine.run(f"""Set-Content {HOME}\\install.cmd '@echo off
{HOME}\\release\\{package.stem}\\wozmod.exe install --game {GAME} {" ".join(given)} > {log} 2>&1
echo %errorlevel% > {status}'""")
        machine.desktop("C:\\Windows\\System32\\cmd.exe", f"/c {HOME}\\install.cmd")
        end = time.monotonic() + 3600
        while not (code := machine.read(status).strip()):
            if time.monotonic() > end:
                raise TimeoutError("the install did not finish in an hour")
            time.sleep(10)
        said = machine.read(log)
        (self.out / "install.log").write_text(said, encoding="utf-8")
        if code != "0" or "Installed in" not in said:
            raise RuntimeError(f"the install ended with {code}: {said[-800:]}")
        self.done("installed")

    def until(self, name: str, there: Callable[[dict[str, int]], bool], timeout: float, key: str = "") -> dict[str, int]:
        """Wait until the game is there, pressing key every 3 s."""
        end, press = time.monotonic() + timeout, time.monotonic()
        while not there(now := self.game.now()):
            if time.monotonic() > end:
                raise TimeoutError(f"the game did not reach: {name}; it is at {now}")
            if key and time.monotonic() > press:
                self.machine.key(key)
                press = time.monotonic() + 3
        time.sleep(1.5)
        self.done(name)
        return now

    def keys(self, *names: str) -> None:
        for name in names:
            self.machine.key(name)
            time.sleep(1.2)

    def play(self) -> None:
        """From the desktop to a Dream Mode battle, with its first scenario and the officers it recommends."""
        self.machine.open(f"{HOME}\\game.lnk")
        self.machine.run("while (-not (Get-Process OROCHI_Z -ea 0)) { Start-Sleep -Milliseconds 200 }", 60)
        self.game = Game(self.machine)
        self.until("title", lambda now: now["title"], 120, "esc")
        self.keys("ret", "down", "down", "ret")
        self.until("Dream Mode", lambda now: now["dream"], 30)
        self.keys("ret", "left", "left", "left", "ret", "ret")
        self.until("camp", lambda now: now["camp"], 30)
        self.keys("up", "ret")
        self.until("map", lambda now: now["map"] == 2, 90, "esc")
        self.keys("up")
        self.until("fight", lambda now: now["row"] & 0xFFFF == 6, 10)
        self.keys("ret")
        first = self.until("battle", lambda now: now["scene"] == 2 and now["x"] and now["clock"], 120, "spc")
        end = time.monotonic() + 60
        while True:
            self.machine.key("w", hold=1.5)
            now = self.game.now()
            moved = math.dist(place(first), place(now))
            if moved > 500 and now["clock"] > first["clock"] + 120:
                break
            if time.monotonic() > end:
                raise TimeoutError(f"in the battle the officer moved {moved:.0f} and the clock ran from {first['clock']} "
                                   f"to {now['clock']}")
            self.machine.key("spc")
        self.done("running")

    def close(self) -> None:
        """Close the game's window, as its X does, and read what wozmod logged."""
        self.machine.desktop("C:\\Windows\\System32\\taskkill.exe", "/im OROCHI_Z.exe")
        self.machine.run("if (Get-Process OROCHI_Z -ea 0) { Wait-Process OROCHI_Z -Timeout 30 }")
        if found := log_problems(self.logs()):
            raise RuntimeError("; ".join(found))
        self.note("closed, and the log is clean")

    def logs(self) -> str:
        """Keep the game's logs in OUT; runtime.log's text."""
        for name in ("runtime.crash.log", "runtime.log"):
            if text := self.machine.read(f"{GAME}\\wozmod\\{name}"):
                (self.out / name).write_text(text, encoding="utf-8")
        return text


def place(now: dict[str, int]) -> tuple[float, ...]:
    return struct.unpack("2f", struct.pack("2I", now["x"], now["z"]))


def exit_so_finally_runs(signum: int, frame: object) -> None:
    """A signal handler for a run told to stop: the default one ends the process at once and leaves the machine up."""
    sys.exit(128 + signum)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--out", type=Path, help="default work/winvm/runs/TIME")
    parser.add_argument("--keep", action="store_true", help="leave the machine running")
    options = parser.parse_args()
    package = options.zip.resolve(strict=True)
    if not ZIP_NAME.fullmatch(package.name):
        parser.error(f"{package.name} is not a Windows release zip")
    began = datetime.now().astimezone()
    out = options.out or folder() / "runs" / began.strftime("%Y-%m-%d_%H%M%S")
    out.mkdir(parents=True)
    found = inputs()
    check_save(SAVE)
    files = {"game": found["WOZMOD_GAME"], package.name: package, "save.dat": checkout.work() / "saves" / SAVE / "save.dat"}
    files |= {f"{option[2:]}.iso": found[name] for option, name in DISCS.items()}
    files |= {f"tools/{found[name].name}": found[name] for name in TOOLS.values()}
    signal.signal(signal.SIGTERM, exit_so_finally_runs)
    vm_lock, _ = machine_lock.take((LOCK,), package.name)
    try:
        with machine_lock.holding("build", f"windows_vm.py {package.name}") as row:
            machine = Machine()
            session = Session(machine, out)
            sha256, why = digest(package), ""
            try:
                machine.stop()
                machine.start(files)
                session.prepare(package)
                session.install(package, found)
                session.play()
                session.close()
                windows = machine.run("(Get-CimInstance Win32_OperatingSystem).Version")
            except (RuntimeError, OSError, subprocess.SubprocessError) as error:
                why = str(error)
                with contextlib.suppress(RuntimeError, OSError, subprocess.SubprocessError):
                    machine.screenshot(out / "failed.png")
                    session.logs()
            finally:
                if session.game:
                    session.game.close()
                if not options.keep:
                    machine.stop()
            row["status"] = int(bool(why))
    finally:
        os.close(vm_lock)
    if why:
        session.note(f"FAILED: {why}")
        return 1
    record = receipt(sha256)
    record.parent.mkdir(exist_ok=True)
    record.write_text(json.dumps({"zip": package.name, "sha256": sha256, "passed": began.isoformat(timespec="seconds"),
                                  "windows": windows, "run": str(out)}, indent=1) + "\n", encoding="utf-8")
    session.note(f"{package.name} passed on Windows {windows}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
