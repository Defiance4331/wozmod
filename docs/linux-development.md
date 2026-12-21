# Linux development

Run `uv run python tools/doctor.py` from a checkout. It checks local tools, reads the
MinGW package notice, fingerprints the renderer, resolves the work volume and encodes
synthetic frames. It creates two temporary virtual pads and reads a button press
from each. Close other controller clients before running it. A successful probe does not establish game or audio compatibility.

## Running the game

Use system Wine with 32-bit Windows application support, its PulseAudio driver,
Xvfb with xvfb-run, bubblewrap with overlay support, Gamescope with Xwayland,
PipeWire, WirePlumber and pipewire-pulse. Supply DXVK's **32-bit** d3d9.dll and
dxgi.dll under the main checkout's `work/dxvk/x32/` or point `WOZMOD_DXVK` at
their directory. The harness also finds packaged DXVK in `/usr/share/dxvk/x32/`. These developer dependencies stay outside the release.

Keep the local stock_backup path and test inputs in the main checkout's
`work/harness.toml`. Use the checkout's disposable install and the main checkout's
save fixtures. For example, run
`uv run python tools/run_check.py --install work/install --to title --name smoke --video`.
End a manual run with `uv run python tools/game_harness.py stop --root RUN`.

A fresh Wine version or changed DXVK files produce a new prefix on first use.
Each run sees its own writable overlay. No Steam installation or custom launcher
is needed. Screenshots use gamescopectl. For video, install GStreamer with
PipeWire, H.264 parsing, Matroska and a working NVENC, VA-API or x264 encoder.
The PipeWire source must support `use-bufferpool=false` to release compositor
buffers before queueing. Retiming requires a C compiler, pkg-config, PipeWire
development files (1.0.5 or later), FFmpeg with libx264, ffprobe and mkvmerge.

## Building and testing

Use MinGW-w64 i686 for the proxy and x86_64 for the Windows installer. Put the
cross tools and rustup on PATH. Install rust-src and rust-docs for the active
toolchain. The Windows build reads the MinGW runtime licence from
RPM, pacman or dpkg. Linux builds reject host libraries. A missing owner or licence stops packaging. Use
`WOZMOD_FONT_PYTHON` to select Python with FontForge, Cairo, Pillow and NumPy.

Focused tests run in one process. Verification shares available CPUs and limits
workers by available memory. Override with `WOZMOD_TEST_WORKERS=N`. Keep the release timing checks on an otherwise idle machine.
A missed target still fails verification. Compare the same scenario and settings
on the unchanged revision before attributing a miss to the change.

For speech checks, see the commands in `tools/asr_audit.py`. The CPU and
whisper.cpp candidate caches are separate from the existing reviewed transcripts.
Use a Vulkan-enabled whisper-cli for accelerated execution. Compare its reported
device and verdicts with the CPU run before relying on acceleration.

Add `--compare` to a candidate command to evaluate the same reviewed cases
without replacing the reviewed cache. This includes all unresolved lines and up
to five short, five borderline and five high-scoring matches per donor.
`work/asr/comparison-*.json` reports verdict changes and simulated swaps with a
rival line that the reviewed recognizer could distinguish. A missed swap includes
an unclear verdict. A false acceptance is a swap classified as a match.
These controls cannot estimate the frequency of real assignment errors.

## Isolated build tools

On x86-64 Linux with Docker and bubblewrap, prepare a private font worker once.
Keep the printed absolute path for subsequent shells and use it for verification.

```sh
WOZMOD_FONT_PYTHON=$(python3 tools/machine_lock.py tools/sdk/prepare-renderer)
export WOZMOD_FONT_PYTHON
WOZMOD_FONT_GEOMETRY=1 uv run pytest -q tests/test_art_lettering.py tests/test_fonts_rendering.py
```

The worker uses a read-only copy of the Arch snapshot's /usr, including Python,
FontForge, Cairo, Pillow and NumPy. The host needs no FontForge package.
Other distro FontForge builds can change outline bounds and the
24 px Latin raster. Keep Tk installed for the Python running pytest.

To rebuild the standalone converters, run each command separately.
The compiler image provides both static glibc
and the UCRT cross tools. The first build needs network access for dependencies
and checksummed sources. Docker receives the recipe directory read-only and a
private build directory. Outputs under `work/sdk/ffmpeg/out/` are candidates only.
Follow the [FFmpeg checks](../packaging/ffmpeg/README.md) before changing pins.

```sh
python3 tools/machine_lock.py tools/sdk/build-ffmpeg linux
python3 tools/machine_lock.py tools/sdk/build-ffmpeg windows
```

## Headless controller access

Run `tools/setup-pads` as the trusted developer account on a systemd host with
sudo, udev and setfacl. This grants that account persistent input injection
through uinput and uhid, including outside the harness. Use it only on a trusted
machine. The event and hidraw rules match virtual harness pads only.
Run `uv run python tools/doctor.py` after setup and after reboot.

To revoke access, stop pad runs, remove the account's
`/etc/udev/rules.d/90-wozmod-UID.rules`, reload udev rules and remove that
account's ACL entries on `/dev/uinput` and `/dev/uhid` with `setfacl -x u:UID`.
Remove `/etc/modules-load.d/wozmod.conf` when no account needs it.

## Checking recordings

Set `WOZMOD_VIDEO_ENCODER=x264enc` or `WOZMOD_VIDEO_ENCODER=vah264enc` before
starting the game. Run `uv run python tools/calibrate_av.py` with each selection
to check flash and impulse offsets through encoding, retiming and muxing.
This tests file timing. It cannot measure physical display or speaker latency.

The game probe uses Wine's 10 MHz monotonic counter. The private monitor
logs the graph timestamp and frame count of each buffer at 48 kHz.
Inspect the timing JSON for unread codes, gaps between Presents, duplicate
frames and monitor drift. A gap can occur before capture if the compositor
displays fewer frames than the game presents. Compare the harness log for
buffer exhaustion. Treat discontinuous audio as unsuitable for sync evidence.
The stop report lists failed or discontinuous recordings in `dropped_recordings`
and unfinished ones in `pending_videos`. Check pending timing files after retiming finishes.

The release measurement step writes `performance.json` beside its JUnit report.
For comparison, set `WOZMOD_PERFORMANCE_REFERENCE` to that file from the unchanged
tree on the same machine with equivalent settings. Both tests retain their
original thresholds. Even if the reference misses a target, a miss blocks release.
