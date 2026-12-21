# Linux development

Run `uv run python tools/doctor.py` from a checkout. It checks local tools, reads the
MinGW package notice, fingerprints the renderer, resolves the work volume and encodes
synthetic frames. A successful probe does not establish game or audio compatibility.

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
Retiming uses FFmpeg with libx264 and mkvmerge.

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

## Renderer checks

Use the generic Arch FontForge build for release-equivalent geometry.
The optimized 20251009-6.1 library changed outline bounds and the 24 px Latin
raster. Check with `uv run pytest -q tests/test_art_lettering.py tests/test_fonts_rendering.py`.
Install Tk for the Python that runs the test suite.

The virtual Xbox pad needs write access to `/dev/uinput` and read access to the
event node it creates. PlayStation emulation needs `/dev/uhid` and the resulting
hidraw node. A headless session may lack the desktop seat's device grants.
Give access only to the test devices. The harness supervises its own Wine children
and works with Linux's parent-only debugger policy.

To compare recording paths, set `WOZMOD_VIDEO_ENCODER=x264enc` or
`WOZMOD_VIDEO_ENCODER=vah264enc` before starting the game. The requested pipeline
must pass the same encoding probe. Inspect the recording's timing JSON for
unread markers and missing Presents. The sound clock assumes Wine's 10 MHz
monotonic performance counter and a 480-frame monitor cycle at 48 kHz.

The release measurement step writes `performance.json` beside its JUnit report.
For comparison, set `WOZMOD_PERFORMANCE_REFERENCE` to that file from the unchanged
tree on the same machine with equivalent settings. Both tests retain their
original thresholds. Even if the reference misses a target, a miss blocks release.
