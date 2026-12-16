# wozmod's ffmpeg

Each release zip carries our own static build of FFmpeg at `_internal/ffmpeg/bin/`, with only the parts the installer
uses. `packaging/pins.json` pins it by name, SHA-256 and size per system, beside the `d3d9.dll` and `lettering.zip` pins. The proven programs stay in the main
checkout's `work/release-assets/` (untracked, outside `tools/cleanup.py`): `packaging/build.py` and
`packaging/build_windows.sh` take them from there, checked against the pin, and so does the timed install test
(`tests/test_install_e2e.py`), so its time is a player's. Nothing builds ffmpeg but the procedure below, which runs only
when the recipe changes (installer decision 56). A checkout's own installs run the `ffmpeg` on `PATH`.

A lost program comes back from the latest published release zip that carries it (`_internal/ffmpeg/bin/ffmpeg`, or
`ffmpeg.exe` for Windows, checked against the pin), else from the procedure below. The installer downloads nothing.

| File | Holds |
|---|---|
| `components.json` | the demuxers, muxers, decoders, encoders, filters, protocols and outside libraries a full install runs, by ffmpeg's names |
| `components.py` | records an install's ffmpeg runs, derives `components.json`, turns it into configure flags, checks a build, and replays every recorded run with another build |
| `build.sh` | builds the program for Linux or Windows from pinned sources, reproducibly |
| `voice_encoder.c` | single-clip in-memory donor voice transcoder (`libavformat`/`libavcodec`/`libswresample` + `libvorbis`/`libogg`) loaded by `native/src/lib.rs` |
| `build_voice.sh` | builds `libwozmod_voice.so` / `wozmod_voice.dll` (portable `x86-64`, `-O3` `libvorbis`) from the same pinned sources, reproducibly |
| `licenses/` | FFmpeg's, libogg's, libvorbis's and libsoxr's licence texts, which the zip ships beside `packaging/FFMPEG-NOTICE.txt` |

## Linux release SDK

Linux packaging builds the Rust extension and PocketSphinx with the same GCC driver as the
voice library. `packaging/linux_sdk.py` fetches the AlmaLinux 8 BaseOS RPMs listed in
`packaging/alma8-sha256.txt`, checks every digest including cached files in `work/alma8-rpms/`,
and unpacks a private target directory per build. The host supplies GCC 16 and binutils.
Normal development builds keep using the local toolchain. When refreshing the SDK, verify
the replacement RPMs against AlmaLinux's signed packages before updating their names and
hashes together. Recheck both Linux components and the installed payload.

The frozen application uses the player's libgcc_s and zlib. Packaging checks the ELF
dependencies and required version names against the packaged libraries and AlmaLinux 8
(glibc 2.28), and rejects higher declared CPU requirements. Exercise the extracted zip
on baseline x86-64 as well. ELF metadata cannot identify every instruction a program runs.

## Rebuilding the voice library

Run `python3 tools/machine_lock.py packaging/ffmpeg/build_voice.sh linux work/voice`
or replace `linux` with `windows`. Check the library with the native voice tests and compare
a full install with the proven payload before updating its separate `voice_encoder` pin.
Keep each versioned library beside the standalone programs in the main checkout's
`work/release-assets/`. A voice rebuild leaves the standalone pins alone. Rebuilding
the standalone program against another math library can change audio and lip timing.

## When the installer's ffmpeg use changes

A new ffmpeg option, input format or codec in `formats/audio.py`, `voices/` (with `voices/dream_movies.py`, which runs
ffmpeg itself) or `text/contexts.py` needs a component the build lacks, and the install then stops with ffmpeg's error. Record a full dev install with the ffmpeg you trust, and
derive the list again:

```
python3 packaging/ffmpeg/components.py shim work/ffmpeg-record --real "$(command -v ffmpeg)" \
  --log work/ffmpeg-record.jsonl --keep work/ffmpeg-corpus
PATH=$PWD/work/ffmpeg-record:$PATH uv run wozmod install ...   # every input on the command line
python3 packaging/ffmpeg/components.py summarize work/ffmpeg-record.jsonl --write packaging/ffmpeg/components.json
```

The summary also lists the codecs ffmpeg found no parser for. A build that lacks a parser the trusted ffmpeg used
shows up there as a codec the trusted run did not list.

## A new build

Only for a change to the recipe: the FFmpeg version, `components.json`, or the source of a library it bundles
(libvorbis, libogg, libsoxr), with `build.sh` that names them. A compiler update is no reason: the 2026-11-19 rebuild
with Fedora 45's compilers gave other bytes but the same outputs on every one of an install's 2,775 ffmpeg runs, on
both systems.

1. Raise the build number in `VERSION` in `build.sh` (`8.1.3-wozmod1` → `8.1.3-wozmod2`) for any change to it or to
   `components.json`.
2. Build each program, under the machine lock: `python3 tools/machine_lock.py packaging/ffmpeg/build.sh linux OUT`,
   and the same with `windows`. Building twice gives the same bytes.
3. Check that it converts the same: `components.py replay LOG CORPUS PROGRAM --write HASHES` with the corpus kept
   above, for the old and the new program of each system (`--runner wine` for Windows), and compare the two hash
   files. Every run must match, or each difference explained. Then install the Windows zip on Windows (a real
   install, not Wine).
4. Put each program's name, SHA-256 and size in `packaging/pins.json`, and the programs in `work/release-assets/`.
   The step keys cover the pin, so the next update rebuilds the voices, text and art with the new program.
