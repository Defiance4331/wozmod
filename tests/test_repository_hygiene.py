"""The repository holds our own sources only: no game files, byte dumps, game text or machine paths.

`.gitignore` is the first guard; these tests catch what slips past it, such as a
build output copied into `docs/`, or a translation row that still carries its
Japanese source string.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import marshal
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

import check_comments
import pytest

REPO = Path(__file__).resolve().parents[1]


def _release_check():
    if str(REPO / "packaging") not in sys.path:
        sys.path.insert(0, str(REPO / "packaging"))
    import release_check

    return release_check

OWN_SUFFIXES = {"", ".c", ".comp", ".cu", ".h", ".java", ".json", ".lock", ".md", ".patch", ".py", ".rs", ".sh", ".spec",
                ".toml", ".tsv", ".txt", ".yml"}
PAYLOAD_SUFFIXES = {
    ".7z", ".avi", ".bdx", ".bik", ".bin", ".dds", ".dll", ".exe", ".flac", ".g1t", ".hdx", ".idx",
    ".img", ".iso", ".kovs", ".lnk", ".mkv", ".mp3", ".mp4", ".ogg", ".otf", ".png", ".ttf", ".wav",
    ".wmv", ".xex", ".zip",
}
DUMP_KEY_SUFFIXES = ("_hex", "_base64")
MACHINE_PATHS = ("/home/", "/Users/", "C:\\\\")
USER_HOME_PATHS = re.compile(r"(?<![A-Za-z0-9_.-])(?:/home/|/Users/|C:\\Users\\)", re.IGNORECASE)
JAPANESE = re.compile("[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff9f\uffe0-\uffe6]")
PRIVATE = re.compile(r"\bADR[ -]?\d+|\bprivate/")
PRIVATE_GUARDS = {".gitignore", "tests/test_repository_hygiene.py", "tests/test_githooks.py", "tools/githooks/commit-msg"}


TREE = pytest.mark.linux_only("checks the repository's own files, the same bytes whichever system runs the check, "
                              "listed by git, which the Windows test environment has no need for")


def _files() -> list[Path]:
    """The repository's files, as git lists them: tracked and untracked, ignored ones left out. An export of a tree
    (tools/verify.py runs there) has no .git and sits in the main checkout's ignored work/, where git lists nothing:
    there an empty repository lists the export's files, under the tree's own .gitignore."""
    listing = ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    if str(REPO) == os.environ.get("WOZMOD_EXPORT_ROOT") and (tree := os.environ.get("WOZMOD_TRACKED_TREE")):
        listed = subprocess.run(["git", "ls-tree", "-rz", "--name-only", tree], cwd=os.environ["WOZMOD_MAIN_CHECKOUT"],
                                capture_output=True, check=True).stdout.decode()
    elif (REPO / ".git").exists():
        listed = subprocess.run(["git", *listing], cwd=REPO, capture_output=True, check=True).stdout.decode()
    else:
        env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        with tempfile.TemporaryDirectory() as empty:
            subprocess.run(["git", "init", "-q", "--bare", empty], env=env, capture_output=True, check=True)
            listed = subprocess.run(["git", f"--git-dir={empty}", f"--work-tree={REPO}", *listing], cwd=REPO, env=env,
                                    capture_output=True, check=True).stdout.decode()
    return [REPO / name for name in listed.split("\0") if name and (REPO / name).is_file()]


def _text(path: Path) -> str | None:
    """The file as text, JSON with its \\u escapes decoded; None when it is not UTF-8."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None
    if path.suffix == ".json":
        text = json.dumps(json.loads(text), ensure_ascii=False)
    return text


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


@TREE
def test_only_our_source_and_data_types_are_tracked() -> None:
    """Bug: an extracted texture, sound or archive (.tga, .xma, .dat) is committed under a type no list names."""
    others = [str(p.relative_to(REPO)) for p in _files() if p.suffix.lower() not in OWN_SUFFIXES]

    assert others == []


@TREE
def test_on_an_export_the_checks_read_its_files(tmp_path) -> None:
    """Bugs: on an export of a tree (tools/verify.py runs there: no .git, inside the main checkout's ignored work/),
    git lists no file, so every check here passes whatever the tree holds; or the listing takes in what the tree's
    .gitignore leaves out, such as the run's own temporary files in the export's work/."""
    import shutil
    import sys

    # git exports GIT_DIR to hooks, so git init here would reinitialise ours: https://git-scm.com/docs/githooks
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    git = lambda *arguments: subprocess.run(["git", *arguments], cwd=tmp_path, env=env, check=True, capture_output=True)
    git("init", "-q")
    (tmp_path / ".gitignore").write_text("work/\n", encoding="utf-8")
    folder = tmp_path / "work/verify/trees/TREE"
    (folder / "tests").mkdir(parents=True)
    shutil.copy(Path(__file__), folder / "tests" / Path(__file__).name)
    (folder / "stock.bin").write_bytes(b"\0")
    (folder / ".gitignore").write_text("work/\n", encoding="utf-8")
    (folder / "work/test-tmp").mkdir(parents=True)
    (folder / "work/test-tmp/fit.so").write_bytes(b"\0")
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-n0", "-p", "no:cacheprovider", "-k",
                          "only_our_source", "tests"], cwd=folder, env=env, capture_output=True, encoding="utf-8")
    assert (run.returncode, "stock.bin" in run.stdout, "fit.so" in run.stdout) == (1, True, False), run.stdout


@TREE
def test_no_japanese_game_text_is_tracked() -> None:
    """Japanese is the game's own text; rows are keyed by hash, never by the stock string.
    Bug: the stock string is saved in the game's own Shift-JIS or UTF-16 (not UTF-8, so never searched), or as
    JSON \\u escapes, and slips past a search of the raw UTF-8 text."""
    offending = []
    for path in _files():
        text = _text(path)
        if text is None or JAPANESE.search(text):
            offending.append(str(path.relative_to(REPO)) + (" (not UTF-8)" if text is None else ""))

    assert offending == []


@TREE
def test_no_tracked_file_cites_the_private_notes() -> None:
    """Bug: a comment cites a private ADR number or private/ path, which the public repo cannot resolve and
    which once had to be scrubbed from history. The guards name the patterns on purpose."""
    offending = [f"{p.relative_to(REPO)}:{n}" for p in _files() if p.relative_to(REPO).as_posix() not in PRIVATE_GUARDS
                 for n, line in enumerate((_text(p) or "").splitlines(), 1) if PRIVATE.search(line)]

    assert offending == []


TEXT_CALLS = {"read_text": 0, "write_text": 1}
PROCESS_CALLS = {"run", "Popen", "check_output", "check_call", "call"}


@TREE
def test_no_tracked_file_holds_a_refused_comment() -> None:
    """Bug: a merge, a rebase or a commit past the hook brings an old comment back."""
    files = [path for path in _files() if path.suffix in check_comments.CHECKED]
    assert files
    assert [f"{path.relative_to(REPO)}:{comment.first}" for path in files
            for comment in check_comments.refused(path.name, path.read_text(encoding="utf-8"))] == []


def _unencoded(tree: ast.AST) -> list[int]:
    """Lines of calls that take the locale's text encoding: Path.read_text/write_text, the builtin open in text mode, a
    subprocess call with text=True or universal_newlines=True, each with no encoding named."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        named = {k.arg for k in node.keywords}
        if "encoding" in named:
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in TEXT_CALLS and len(node.args) <= TEXT_CALLS[func.attr]:
            found.append(node.lineno)
        elif isinstance(func, ast.Name) and func.id == "open" and len(node.args) < 4:
            mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
            if not (isinstance(mode, ast.Constant) and "b" in str(mode.value)) and (mode is None or isinstance(mode, ast.Constant)):
                found.append(node.lineno)
        elif isinstance(func, ast.Attribute) and func.attr in PROCESS_CALLS and any(
                k.arg in ("text", "universal_newlines") and isinstance(k.value, ast.Constant) and k.value.value is True
                for k in node.keywords):
            found.append(node.lineno)
    return found


@TREE
def test_text_files_and_program_output_name_their_encoding() -> None:
    """Bug: a text read, write or program output with no encoding takes the locale's: cp1252 on Windows, where UTF-8
    data (our translations, recipes, JSON) fails to decode or is written garbled, while Linux, UTF-8 everywhere,
    stays green. 247 such calls in tests/ and tools/ broke the suite on Windows Python before this check."""
    unencoded = []
    for path in _files():
        if path.suffix == ".py" and path.relative_to(REPO).parts[0] in ("src", "tests", "tools", "packaging"):
            unencoded += [f"{path.relative_to(REPO)}:{line}" for line in _unencoded(ast.parse(path.read_bytes()))]
    assert unencoded == [], "name the encoding (encoding=\"utf-8\" for our files)"


def test_the_encoding_check_finds_each_kind_of_unencoded_call() -> None:
    """Bug: the check above misses a kind of call (a positional mode, a subprocess with text=True), so it passes while
    such calls come back."""
    flagged = ("p.read_text()", "p.write_text(s)", "open(f)", "open(f, 'w')", "open(f, mode='r')",
               "subprocess.run(a, text=True)", "subprocess.check_output(a, universal_newlines=True)")
    allowed = ("p.read_text(encoding='utf-8')", "p.read_text('utf-8')", "p.write_text(s, 'utf-8')", "open(f, 'rb')",
               "open(f, mode='wb')", "open(f, encoding='cp932')", "subprocess.run(a, text=True, encoding='utf-8')",
               "subprocess.run(a, capture_output=True)", "p.read_bytes()")
    assert [code for code in flagged if not _unencoded(ast.parse(code))] == []
    assert [code for code in allowed if _unencoded(ast.parse(code))] == []


@TREE
def test_no_tracked_file_holds_a_user_home_path_or_username() -> None:
    """Bug: a developer home path (/home/..., /Users/..., C:\\Users\\...) or local username slips into any tracked
    source, script, or documentation file (not only JSON)."""
    rc = _release_check()
    user = Path.home().name
    user_pat = (re.compile(rf"(?<![A-Za-z0-9_]){re.escape(user)}(?![A-Za-z0-9_])", re.IGNORECASE)
                if len(user) >= 4 and user.lower() not in rc.GENERIC_USERS else None)
    offending = []
    for path in _files():
        rel = path.relative_to(REPO).as_posix()
        text = _text(path) or ""
        for lineno, line in enumerate(text.splitlines(), 1):
            if rel != "tests/test_repository_hygiene.py" and USER_HOME_PATHS.search(line):
                offending.append(f"{rel}:{lineno} (home path)")
            elif user_pat and user_pat.search(line):
                offending.append(f"{rel}:{lineno} (host username)")

    assert offending == []


@TREE
def test_json_holds_no_byte_dumps_or_machine_paths() -> None:
    offending = []
    for path in _files():
        if path.suffix != ".json":
            continue
        text = path.read_text(encoding="utf-8")
        if any(p in text for p in MACHINE_PATHS) or any(
            str(key).endswith(DUMP_KEY_SUFFIXES) for key in _keys(json.loads(text))
        ):
            offending.append(str(path.relative_to(REPO)))

    assert offending == []


def _wo1_pc_pointers(value, where: str = ""):
    """Where a JSON value names the Warriors Orochi PC donor, "wo1": a {"donor": "wo1"} source or a ["wo1", ...] ref."""
    if isinstance(value, dict):
        if value.get("donor") == "wo1":
            yield where
        for key, item in value.items():
            yield from _wo1_pc_pointers(item, f"{where}/{key}")
    elif isinstance(value, list):
        if value[:1] == ["wo1"]:
            yield where
        for index, item in enumerate(value):
            yield from _wo1_pc_pointers(item, f"{where}[{index}]")


@TREE
def test_no_data_points_into_the_warriors_orochi_pc_disc() -> None:
    """Bug: a reference crop, text row or art piece still names the Warriors Orochi PC disc, which no install reads."""
    found = [f"{path.relative_to(REPO)}{where}" for path in _files() if path.suffix == ".json"
             for where in _wo1_pc_pointers(json.loads(path.read_text(encoding="utf-8")))]
    assert found == []


def _pinned_speech_file(name: str, data: bytes) -> bool:
    """True for a release member under _internal/speech/ that is exactly the model file voices/phones.py pins."""
    from wozmod.voices.phones import MODEL

    _, _, inside = name.partition("/_internal/speech/")
    return bool(inside) and MODEL.get(inside) == (len(data), hashlib.sha256(data).hexdigest())


_TEXT_SUFFIXES = {".json", ".md", ".txt", ".ini"}
_FORBIDDEN_RELEASE_SUFFIXES = PAYLOAD_SUFFIXES - {".dll", ".exe", ".png", ".zip"}


def _check_game_member(full: str, suffix: str, data: bytes, offending: list[str]) -> None:
    if _pinned_speech_file(full, data):
        return
    if suffix in _FORBIDDEN_RELEASE_SUFFIXES:
        offending.append(full)
    elif suffix in _TEXT_SUFFIXES:
        text = data.decode("utf-8", "replace")
        if suffix == ".json":
            text = json.dumps(json.loads(text), ensure_ascii=False)
        if JAPANESE.search(text) or PRIVATE.search(text):
            offending.append(full)


def _scan_game_content(archive: zipfile.ZipFile, prefix: str, offending: list[str], *, nested: bool = False) -> None:
    for name in archive.namelist():
        full = prefix + name
        suffix = Path(name).suffix.lower()
        if suffix == ".zip":
            with zipfile.ZipFile(io.BytesIO(archive.read(name))) as inner:
                _scan_game_content(inner, f"{full}!", offending, nested=True)
            continue
        if nested and suffix not in _FORBIDDEN_RELEASE_SUFFIXES and suffix not in _TEXT_SUFFIXES:
            continue
        data = archive.read(name)
        _check_game_member(full, suffix, data, offending)
        rc = _release_check()
        if not nested and rc.PYINSTALLER_MAGIC in data:
            for inner_name, inner_data in rc.pyinstaller_members(data, f"{full}!"):
                _check_game_member(inner_name, Path(inner_name).suffix.lower(), inner_data, offending)


@pytest.mark.skipif(not os.environ.get("WOZMOD_RELEASE"), reason="set WOZMOD_RELEASE to release zips (os.pathsep list)")
def test_release_zips_carry_no_game_files_or_game_text() -> None:
    """Bug: a build output with game content (a texture, voice bank or archive entry, or a data file holding
    the stock Japanese) is packed into the release zip or into lettering.zip inside it."""
    offending = []
    for release in os.environ["WOZMOD_RELEASE"].split(os.pathsep):
        with zipfile.ZipFile(release) as archive:
            _scan_game_content(archive, f"{release}!", offending)

    assert offending == []


def _synthetic_pyinstaller(modules: dict[str, bytes]) -> bytes:
    """Minimal executable carrying a PyInstaller CArchive with a compressed PYZ.pyz holding modules."""
    rc = _release_check()
    body, toc = bytearray(b"PYZ\x00\x00\x00\x00\x00\x00\x00\x00\x00"), {}
    for name, payload in modules.items():
        compressed = zlib.compress(payload)
        toc[name] = (0, len(body), len(compressed))
        body.extend(compressed)
    struct.pack_into("!i", body, 8, len(body))
    body.extend(marshal.dumps(toc))
    pyz = bytes(body)
    entry_name = b"PYZ.pyz\x00"
    entry_len = rc.PYINSTALLER_ENTRY.size + len(entry_name)
    entry = rc.PYINSTALLER_ENTRY.pack(entry_len, 0, len(pyz), len(pyz), 0, b"z") + entry_name
    pkg_len = len(pyz) + len(entry) + rc.PYINSTALLER_COOKIE.size
    cookie = rc.PYINSTALLER_COOKIE.pack(rc.PYINSTALLER_MAGIC, pkg_len, len(pyz), len(entry), 314, b"libpython")
    return b"\x7fELFstub" + pyz + entry + cookie


def _synthetic_pe(timestamp: int, tail: bytes = b"") -> bytes:
    header = bytearray(0x60)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, 0x40)
    header[0x40:0x44] = b"PE\x00\x00"
    struct.pack_into("<I", header, 0x48, timestamp)
    return bytes(header) + tail


def test_the_machine_path_scan_reads_nested_zips_utf16_and_symbol_names(tmp_path) -> None:
    """Bug: the release scan reads only the zip's own members, skips PyInstaller's compressed PYZ modules, checks only
    UTF-8, checks only paths with slashes, or misses a bare username in a Wine path (C:\\users\\<user>), so a path or
    username in base_library.zip, a frozen _sysconfigdata module, or a Windows library ships."""
    machine = "/home/sampleuser"
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as nested:
        nested.writestr("lib.pyd", b"MZ" + f"{machine}/src/lib.rs".encode("utf-16-le"))
        nested.writestr("clean.txt", b"sampleuserish substring stays clean")
    frozen = _synthetic_pyinstaller({"_sysconfigdata_test": f"BINDIR={machine}/.local/python".encode(),
                                     "clean_mod": b"no path here"})
    release = tmp_path / "release.zip"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr("wozmod/wozmod", frozen)
        archive.writestr("wozmod/_internal/base_library.zip", inner.getvalue())
        archive.writestr("wozmod/_internal/lib.so", b"\x7fELF" + f"{machine}/.cargo/registry".encode())
        archive.writestr("wozmod/_internal/other.pyd", b"MZ_head_" + f"{machine}/build/x.lib".replace("/", "_").encode())
        archive.writestr("wozmod/_internal/wine.txt", b"C:\\users\\sampleuser\\AppData")
        archive.writestr("wozmod/LICENSE", b"GPL")
    assert _release_check().machine_paths(release, home=machine, user="sampleuser") == [
        "wozmod/wozmod!PYZ.pyz!_sysconfigdata_test",
        "wozmod/_internal/base_library.zip!lib.pyd",
        "wozmod/_internal/lib.so",
        "wozmod/_internal/other.pyd",
        "wozmod/_internal/wine.txt",
    ]


@pytest.mark.skipif(not os.environ.get("WOZMOD_RELEASE"), reason="set WOZMOD_RELEASE to release zips (os.pathsep list)")
def test_release_zips_carry_no_build_machine_paths() -> None:
    """Bug: a library or frozen module in the release keeps absolute paths or the username of the build machine
    (rustc's panic messages, C's __FILE__, linker symbol names, Wine paths, or Python's _sysconfigdata)."""
    rc = _release_check()
    found = [f"{release}!{name}" for release in os.environ["WOZMOD_RELEASE"].split(os.pathsep)
             for name in rc.machine_paths(Path(release))]
    assert found == []


def test_release_zip_packer_pins_timestamps_and_keeps_executable_bits(tmp_path) -> None:
    """Bug: packaging/build.py packs release zips with local file modification times or drops executable mode bits,
    or the timestamp check ignores non-fixed entries inside nested base_library.zip / lettering.zip."""
    rc = _release_check()
    spec = importlib.util.spec_from_file_location("packaging_build", REPO / "packaging/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    stage = tmp_path / "wozmod-test"
    (stage / "sub").mkdir(parents=True)
    launcher = stage / "wozmod-setup"
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    launcher.chmod(0o755)
    data = stage / "sub/info.txt"
    data.write_text("hello", encoding="utf-8")
    data.chmod(0o644)
    stored = stage / "sub/lettering.zip"
    with zipfile.ZipFile(stored, "w") as inner:
        inner.writestr(zipfile.ZipInfo("a.txt", rc.FIXED_ZIP_TIME), b"ok")
    packed = stage / "sub/recipes.zst"
    packed.write_bytes(b"zstd")
    base_lib = stage / "sub/base_library.zip"
    with zipfile.ZipFile(base_lib, "w") as inner:
        inner.writestr(zipfile.ZipInfo("m.pyc", rc.FIXED_ZIP_TIME), b"A" * 2048)
    os.utime(launcher, (1_700_000_000, 1_700_000_000))
    os.utime(data, (1_700_000_000, 1_700_000_000))
    archive_path = tmp_path / "out.zip"
    build.write_release_zip(stage, archive_path)
    assert rc.non_fixed_zip_times(archive_path) == []
    with zipfile.ZipFile(archive_path) as archive:
        assert archive.read("wozmod-test/sub/info.txt") == b"hello"
        assert archive.getinfo("wozmod-test/sub/lettering.zip").compress_type == zipfile.ZIP_STORED
        assert archive.getinfo("wozmod-test/sub/recipes.zst").compress_type == zipfile.ZIP_STORED
        assert archive.getinfo("wozmod-test/sub/base_library.zip").compress_type == zipfile.ZIP_DEFLATED
        if os.name == "posix":
            mode = stat.S_IMODE(archive.getinfo("wozmod-test/wozmod-setup").external_attr >> 16)
            assert mode & 0o111 == 0o111

    bad_nested = tmp_path / "bad_nested.zip"
    bad_base = io.BytesIO()
    with zipfile.ZipFile(bad_base, "w") as inner:
        inner.writestr(zipfile.ZipInfo("m.pyc", (2026, 12, 30, 12, 0, 0)), b"x")
    upstream_tcl = io.BytesIO()
    with zipfile.ZipFile(upstream_tcl, "w") as inner:
        inner.writestr(zipfile.ZipInfo("auto.tcl", (2026, 10, 1, 8, 0, 0)), b"y")
    with zipfile.ZipFile(bad_nested, "w") as archive:
        archive.writestr(zipfile.ZipInfo("wozmod/_internal/base_library.zip", rc.FIXED_ZIP_TIME), bad_base.getvalue())
        archive.writestr(zipfile.ZipInfo("wozmod/_internal/libtcl9.0.4.zip", rc.FIXED_ZIP_TIME), upstream_tcl.getvalue())
    assert rc.non_fixed_zip_times(bad_nested) == ["wozmod/_internal/base_library.zip!m.pyc ((2026, 12, 30, 12, 0, 0))"]


@TREE
def test_linux_build_bwrap_command_hides_home_and_pins_utc(tmp_path, monkeypatch) -> None:
    """Bug: packaging/build.py's Bubblewrap wrapper leaves /home exposed, drops TZ=UTC, or omits an input mount."""
    import argparse

    spec = importlib.util.spec_from_file_location("packaging_build", REPO / "packaging/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    for name in ("assets", "speech", "separator", "game", "donors", "rel"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("WOZMOD_GAME", str(tmp_path / "game"))
    monkeypatch.setenv("WOZMOD_DONORS", str(tmp_path / "donors"))
    monkeypatch.setenv("WOZMOD_RELEASE_ASSETS", str(tmp_path / "rel"))
    args = argparse.Namespace(assets=tmp_path / "assets", speech=tmp_path / "speech",
                              separator=tmp_path / "separator", tag="v0.4.0")
    cmd = build._bwrap_command(args)
    assert cmd[:5] == ["bwrap", "--clearenv", "--bind", "/", "/"]
    assert "--dev" in cmd and cmd[cmd.index("--dev") + 1] == "/dev"
    assert "--proc" in cmd and cmd[cmd.index("--proc") + 1] == "/proc"
    assert "--tmpfs" in cmd and cmd[cmd.index("--tmpfs") + 1] == "/home"
    env_pairs = {cmd[i + 1]: cmd[i + 2] for i, token in enumerate(cmd) if token == "--setenv"}
    assert env_pairs["HOME"] == "/tmp/wozmod-build/user"
    assert env_pairs["USER"] == "builder"
    assert env_pairs["TZ"] == "UTC"
    assert env_pairs["WOZMOD_IN_BWRAP"] == "1"
    assert env_pairs["WOZMOD_HARNESS_CONFIG"] == "/dev/null"
    assert "/home/" not in env_pairs["PATH"]
    assert cmd[-2:] == ["--tag", "v0.4.0"]


@TREE
def test_linux_stage_strips_debug_info_and_redundant_pillow_symlinks(tmp_path) -> None:
    """Bug: packaging/build.py ships duplicate Pillow shared libraries via symlinks or leaves DWARF debug info
    in Linux shared libraries."""
    spec = importlib.util.spec_from_file_location("packaging_build", REPO / "packaging/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    stage = tmp_path / "wozmod-linux"
    pillow = stage / "_internal/pillow.libs"
    pillow.mkdir(parents=True)
    src = tmp_path / "tiny.c"
    src.write_text("int exported(void) { return 42; }\n", encoding="utf-8")
    lib = pillow / "libtiny.so"
    subprocess.run(["gcc", "-g", "-shared", "-fPIC", "-o", str(lib), str(src)], check=True)
    link = stage / "_internal/libtiny.so"
    link.symlink_to("pillow.libs/libtiny.so")
    before = subprocess.check_output(["readelf", "-SW", str(lib)], text=True, encoding="utf-8")
    assert ".debug_info" in before
    build._strip_linux_stage(stage)
    assert not link.exists()
    assert lib.is_file()
    after = subprocess.check_output(["readelf", "-SW", str(lib)], text=True, encoding="utf-8")
    assert ".debug_info" not in after


@pytest.mark.skipif(not os.environ.get("WOZMOD_RELEASE"), reason="set WOZMOD_RELEASE to release zips (os.pathsep list)")
def test_release_zips_use_fixed_timestamps() -> None:
    """Bug: a release zip stores local modification times instead of FIXED_ZIP_TIME, so identical inputs pack to
    different archive bytes depending on when and where the build ran."""
    rc = _release_check()
    found = [f"{release}!{entry}" for release in os.environ["WOZMOD_RELEASE"].split(os.pathsep)
             for entry in rc.non_fixed_zip_times(Path(release))]
    assert found == []


def test_compiler_metadata_scan_catches_ident_and_debug_in_own_binaries_only(tmp_path) -> None:
    """Bug: the scan misses GCC ident banners, C DWARF sections, or non-zero PE link timestamps in our own compiled
    binaries, false-positives on Rust std's .debug_abbrev string constants in wozmod_native, or flags third-party
    libraries we do not compile."""
    release = tmp_path / "release.zip"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr("wozmod/_internal/d3d9.dll", _synthetic_pe(0, b"GCC: (GNU) 16.0"))
        archive.writestr("wozmod/wozmod-setup.exe", _synthetic_pe(0, b".debug_info"))
        archive.writestr("wozmod/_internal/wozmod_native.pyd", _synthetic_pe(1_798_627_760))
        archive.writestr("wozmod/_internal/wozmod_native_clean.pyd", _synthetic_pe(0, b".debug_abbrev"))
        archive.writestr("wozmod/_internal/wozmod_native.so", b"\x7fELF.debug_abbrev")
        archive.writestr("wozmod/_internal/libpython3.14.so.1.0", b"\x7fELFGCC: (GNU) 15.2.0")
        archive.writestr("wozmod/_internal/SDL3.dll", _synthetic_pe(1_796_085_742))
    assert _release_check().compiler_metadata(release) == [
        "wozmod/_internal/d3d9.dll",
        "wozmod/wozmod-setup.exe",
        "wozmod/_internal/wozmod_native.pyd",
    ]


@pytest.mark.skipif(not os.environ.get("WOZMOD_RELEASE"), reason="set WOZMOD_RELEASE to release zips (os.pathsep list)")
def test_release_binaries_strip_compiler_metadata() -> None:
    """Bug: our own compiled release binaries keep host compiler ident strings, DWARF debug sections, or PE link
    timestamps."""
    rc = _release_check()
    found = [f"{release}!{name}" for release in os.environ["WOZMOD_RELEASE"].split(os.pathsep)
             for name in rc.compiler_metadata(Path(release))]
    assert found == []

def _donor_archive_strings(root: Path, resolver) -> set[str]:
    """All folded strings from the immutable donor ENS archives and PSP pool, cached under work/verify/."""
    import inspect

    import checkout
    from wozmod.formats.linkdata import parse_wo1_index
    from wozmod.formats.scripts import donor_text

    inputs = [
        root / "wo1-x360/linkdata_ens.idx",
        root / "wo1-x360/linkdata_ens.lnk",
        root / "wo2-x360/linkdata_ens.idx",
        root / "wo2-x360/linkdata_ens.lnk",
        root / "wo2-psp/PSP_GAME/USRDIR/LINKDATA_NA.FNS",
    ]
    digest = hashlib.sha256()
    for path in inputs:
        st = path.stat()
        digest.update(f"{path.resolve()}\0{st.st_size}\0{st.st_mtime_ns}\n".encode("utf-8"))
    for func in (_donor_archive_strings, donor_text, type(resolver).psp_pool):
        digest.update(inspect.getsource(func).encode("utf-8"))
    cache = checkout.work() / "verify/donor-strings" / f"{digest.hexdigest()[:24]}.json"
    if cache.is_file():
        return set(json.loads(cache.read_bytes()))

    found: set[str] = set()

    def strings(data: bytes, decode):
        for match in re.finditer(rb"(?:(?<=\0)|^)[^\0]{2,}", data):
            try:
                text = decode(match.group())
            except ValueError:
                continue
            if text:
                found.add(" ".join(text.casefold().split()))

    for donor in ("wo1-x360", "wo2-x360"):
        stem = root / donor / "linkdata_ens"
        for ordinal in range(len(parse_wo1_index(stem.with_suffix(".idx").read_bytes(),
                                                 data_size=stem.with_suffix(".lnk").stat().st_size))):
            try:
                strings(resolver.entry(donor, ordinal), donor_text)
            except ValueError:
                continue
    found |= {" ".join(text.casefold().split()) for text in resolver.psp_pool() if text}
    cache.parent.mkdir(parents=True, exist_ok=True)
    part = cache.with_name(f".{cache.name}.{os.getpid()}.tmp")
    part.write_bytes(json.dumps(sorted(found)).encode("utf-8"))
    os.replace(part, cache)
    return found


def _donor_strings(root: Path) -> set[str]:
    """Every string the games show, case and spacing folded: their ENS archives, the PSP pool, and the program
    strings the text table and the art data point at (a program's other bytes, such as shader code, are not text)."""
    from wozmod.text.resolver import DonorResolver

    resolver = DonorResolver(root)
    found = _donor_archive_strings(root, resolver)
    table = json.loads((REPO / "data/text/table.json").read_text(encoding="utf-8"))
    pointers = [*_strings(table, refs=True),
                *(edit[2] for row in table["rows"] for edit in row.get("edits", []) if isinstance(edit[2], list)),
                *(ref for path in sorted((REPO / "data/art").glob("*.json"))
                  for ref in _strings(json.loads(path.read_text(encoding="utf-8")), refs=True))]
    found |= {" ".join(resolver.resolve(ref).casefold().split()) for ref in pointers if ref[1] == "pe"}
    return found


OWN_WORDS = {"231aedffacea10497c1851e05277da1baa518600f56ebd2123410bc90e7a0190"}
TEXT_CODE = ("data/", "src/wozmod/art/", "src/wozmod/fonts/", "src/wozmod/text/", "tests/")
FILE_NAME = re.compile(r"[\w-]+\.[A-Za-z0-9]{1,4}")


@pytest.mark.skipif(not (os.environ.get("WOZMOD_ART_WORDS") and os.environ.get("WOZMOD_DONORS")),
                    reason="set WOZMOD_ART_WORDS=1 and WOZMOD_DONORS (about a minute)")
@TREE
def test_tracked_text_stores_no_official_english() -> None:
    """Bug: an official word or line is typed into the data, a font table's keys, the lettering code or a test (in
    any case or spacing) instead of a pointer to its donor string, a letter map of its donor image or a hash.
    A word is three letters or more with a capital (identifiers and style names are lower case); a bare file name
    names a file, it is not text."""
    from wozmod.art import build, faces, vector

    official = _donor_strings(Path(os.environ["WOZMOD_DONORS"]))
    stored = [(f"{module.__name__} {name}", text) for module in (build, faces, vector)
              for name, value in vars(module).items() if name.isupper() for text in _strings(value)]
    for path in _files():
        where = path.relative_to(REPO).as_posix()
        if path.suffix == ".json" and where.startswith("data/"):
            stored += [(where, text) for text in _strings(json.loads(path.read_text(encoding="utf-8")))]
        elif path.suffix == ".py" and where.startswith(TEXT_CODE):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            stored += [(f"{where}:{node.lineno}", node.value) for node in ast.walk(tree)
                       if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    offending = sorted({f"{where}: {hashlib.sha256(text.encode()).hexdigest()[:12]}" for where, text in stored
                        if sum(c.isalpha() for c in text) >= 3 and any(c.isupper() for c in text)
                        and not FILE_NAME.fullmatch(text)
                        and hashlib.sha256(text.encode()).hexdigest() not in OWN_WORDS
                        and " ".join(text.casefold().split()) in official})

    assert offending == []


def _strings(value, refs: bool = False):
    """Every string in value, or with refs every donor pointer (a "ref" list)."""
    if isinstance(value, str) and not refs:
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if refs and key == "ref" and isinstance(item, list):
                yield item
                continue
            if not refs:
                yield str(key)
            yield from _strings(item, refs)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _strings(item, refs)
