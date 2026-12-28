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

Run parameter sweeps and ablations on Linux under Wine/DXVK first, and use the
Windows 11 VM (`tools/windows_vm.py`, software WARP at ~8 FPS) only to confirm a
final candidate or gate a release. Use `game_harness.py measure on|off --root RUN`
around timed windows so boot and routing stay under the shared game lock.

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
toolchain. The Windows build reads the MinGW-w64 runtime version from the cross-compiler
headers. Linux builds reject host libraries. A missing owner or licence stops packaging. Use
`WOZMOD_FONT_PYTHON` to select Python with FontForge, Cairo, Pillow and NumPy.

Focused tests run in one process. Verification shares available CPUs and limits
workers by available memory. Override with `WOZMOD_TEST_WORKERS=N`. Keep the release timing checks on an otherwise idle machine.
A missed target still fails verification. Compare the same scenario and settings
on the unchanged revision before attributing a miss to the change.

## Speech audits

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
(Vulkan or CUDA). The CLI loads the model once per batch of up to 1024 independent clips
(`--batch-size`).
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

## Recordings

### Check an encoder

Run `uv run python tools/calibrate_av.py` once with `WOZMOD_VIDEO_ENCODER=x264enc`
and once with `WOZMOD_VIDEO_ENCODER=vah264enc`, set before the game starts. It
checks flash and impulse offsets through encoding, retiming and muxing. That is
file timing: physical display and speaker latency stay unmeasured.

On VA hardware the harness probes GPU conversion and encoding together. Above
120 Hz it tries a separate conversion queue and the encoder's speed preset with
one reference frame, and probes the standard VA path if the driver refuses. Use
`WOZMOD_VIDEO_ENCODER=vapostproc` to require GPU conversion and VA encoding.

### Read the timing evidence

The game probe uses Wine's 10 MHz monotonic counter. The private monitor logs the
graph timestamp and frame count of each buffer at 48 kHz.

- The stop report lists failed or discontinuous recordings in `dropped_recordings`
  and unfinished ones in `pending_videos`. Read a pending timing file after its
  retiming finishes.
- Inspect the timing JSON for unread codes, gaps between Presents, duplicate frames
  and monitor drift. Compare the harness log for buffer exhaustion.
- A gap can occur before capture, when the compositor displays fewer frames than
  the game presents.
- Use a clip as A/V sync evidence only when its audio is continuous and its monitor
  drift is checked.

### Record the screen for one battle phase

`--capture` records what the compositor shows. Run it through `tools/bench.py` when
comparing rates, with a separate output directory per run. The size defaults to
1920x1080.

```sh
WOZMOD_VIDEO_TRACE=1 uv run python tools/frame_tie_play.py run free-melee \
  --install work/install --cycles 1 --rates 240 --seconds 8 --capture \
  --capture-size 1280x720 --out work/scratch/capture-240
```

The optional trace counts frames at the PipeWire source and after H.264 parsing
across the whole clip. The phase report separately counts successful calls with no
recorded marker and the distinct high-rate game ticks the markers represent.

A phase is covered when markers bracket both boundaries. Footage proves
frame-exact behaviour only when `all_calls_seen` is true: several calls can share
a game tick, and a compositor can skip successful calls.

### Record every game tick

`--capture-ticks` reads the back buffer at the first submission of each high-rate
game tick, before presentation. Use `--capture` for what the compositor shows. It
needs the test runtime, GStreamer app development files (`gstreamer-app-1.0`), an
unscaled output up to 1920x1080 and a rate above 60.

```sh
uv run python tools/frame_tie_play.py run free-melee --install work/install \
  --no-oracle --cycles 1 --rates 240 --seconds 8 --capture-ticks \
  --capture-size 1920x1080 --out work/scratch/ticks-240
```

Use `--no-oracle` for video evidence alone: the trace of game code can make the
game advance several ticks between submissions. To investigate that interaction,
run a separate comparison with the trace enabled.

The command fails on a missing first submission, a skipped tick, an unread marker,
an incomplete interval or a game that lost its normal clock. Compare
`first_captured` with `first_submissions`: a tick that started before the interval
can also have calls inside it. The stop report still flags gaps between Present
calls, including deliberately omitted repeat submissions.

Four staging surfaces delay GPU readback by three submissions, and eight shared
slots feed the encoder. The recorder skips a submission while the encoder still
owns its slot. The measured phase starts after pre-roll and ends before the
recorder stops.

### Compare release performance

The release measurement step writes `performance.json` beside its JUnit report. To
compare, set `WOZMOD_PERFORMANCE_REFERENCE` to that file from the unchanged tree on
the same machine with equivalent settings. Both tests keep their original
thresholds, so a miss blocks release even when the reference misses too.
