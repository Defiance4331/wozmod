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
For GPU inference, configure the paths in the main checkout's ignored
`work/harness.toml`. Environment variables with the same names take precedence.

```toml
[speech]
WOZMOD_WHISPER_CLI = "/path/to/whisper-cli"
WOZMOD_WHISPER_MODEL = "/path/to/ggml-large-v3.bin"
```

With a model configured, `uv run --extra native python tools/asr_audit.py --compare`
uses whisper.cpp and requires a GPU backend announcement. Use a GPU-enabled build
(Vulkan or CUDA). The CLI loads the model once per batch of up to 256 independent clips.
Rerunning reuses completed transcripts. The CPU still handles decoding and
scoring. For CPU inference, select `--engine cpp-cpu` or use `--engine cpu`
with `uv run --extra native --with faster-whisper==1.2.1`. The default audit requires a configured
model and GPU. Only explicit CUDA runs can update the reviewed cache.

Add `--compare` to a candidate command to evaluate the same reviewed cases
without replacing the reviewed cache. This includes all unresolved lines and up
to five short, five borderline and five high-scoring matches per donor.
`work/asr/comparison-*.json` reports verdict changes and simulated swaps with a
rival line that the reviewed recognizer could distinguish. A missed swap includes
an unclear verdict. A false acceptance is a swap classified as a match.
These controls cannot estimate the frequency of real assignment errors.
Use `--compare-all` for every reviewed context. Check the changes, missed swaps
and false accepts in `work/asr/comparison-all-*.json` before relying on a candidate.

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

To measure a single battle phase after warm-up, run the following through
`tools/bench.py` when comparing rates. Use separate output directories.

```sh
WOZMOD_VIDEO_TRACE=1 uv run python tools/frame_tie_play.py run free-melee \
  --install work/install --cycles 1 --rates 240 --seconds 8 --capture \
  --capture-size 1280x720 --out work/scratch/capture-240
```

The default capture size is 1920x1080. The optional trace counts frames at
the PipeWire source and after H.264 parsing across the whole clip. The phase
report separately counts successful calls with no recorded marker and the
distinct high-rate game ticks represented by the markers. A phase is covered
when markers bracket both boundaries. Check `all_calls_seen` for completeness.
Several calls can share a game tick, and a compositor can skip successful
calls. Review footage with missing calls cannot prove frame-exact behaviour.
On VA hardware the harness probes GPU conversion and encoding together.
Above 120 Hz it tries a separate conversion queue and the encoder's speed
preset with one reference frame. If the driver refuses those controls, it
probes the standard VA path. Use `WOZMOD_VIDEO_ENCODER=vapostproc` to
require GPU conversion and VA encoding.

Use `--capture-ticks` in place of `--capture` to check the first submission
of each high-rate game tick. This requires the test runtime, GStreamer app
development files (`gstreamer-app-1.0`), an unscaled output up to 1920x1080
and a rate above 60. Four staging surfaces delay GPU readback by three
submissions. Eight shared slots feed the encoder. The recorder skips a
submission if the encoder still owns its slot. The measured phase starts
after pre-roll and ends before the recorder stops.

For video evidence alone, use `--no-oracle`. The optional trace of game code
can make the game advance multiple ticks between submissions. To investigate
that interaction, run a separate comparison with the trace enabled.

```sh
uv run python tools/frame_tie_play.py run free-melee --install work/install \
  --no-oracle --cycles 1 --rates 240 --seconds 8 --capture-ticks \
  --capture-size 1920x1080 --out work/scratch/ticks-240
```

A tick that started before the interval can also have calls inside it.
Compare `first_captured` with `first_submissions`. The command fails on a
missing first submission, skipped tick, unread marker, incomplete interval
or a game that lost its normal clock. Check monitor drift before using the
clip for A/V evidence. This path reads the back buffer before presentation,
so it cannot show compositor
behaviour. The stop report still flags gaps between Present calls, including
deliberately omitted repeat submissions. Use `--capture` for screen footage.

The release measurement step writes `performance.json` beside its JUnit report.
For comparison, set `WOZMOD_PERFORMANCE_REFERENCE` to that file from the unchanged
tree on the same machine with equivalent settings. Both tests retain their
original thresholds. Even if the reference misses a target, a miss blocks release.
