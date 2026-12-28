#!/bin/bash
# Build wozmod's in-process donor voice encoder library (libwozmod_voice.so / wozmod_voice.dll), LGPL.
#
#   packaging/ffmpeg/build_voice.sh linux|windows OUT_DIR
#
# OUT_DIR gets the shared library (libwozmod_voice-<VERSION>-linux.so or wozmod_voice-<VERSION>-windows.dll) and its
# SHA-256 and size for packaging/pins.json. Reuses the exact pinned FFmpeg, libogg and libvorbis source archives as
# packaging/ffmpeg/build.sh under work/ffmpeg-build/dl/. Targets portable baseline x86-64 (SSE2, all 64-bit CPUs)
# and compiles libvorbis at -O3. Needs: gcc, make, pkg-config, autoconf, automake, libtool,
# curl, and for Windows a UCRT MinGW x86_64 compiler (x86_64-w64-mingw32ucrt-gcc or x86_64-w64-mingw32-gcc).
set -euo pipefail

TARGET=${1:?usage: packaging/ffmpeg/build_voice.sh linux|windows OUT_DIR}
OUT=$(mkdir -p "${2:?usage: packaging/ffmpeg/build_voice.sh linux|windows OUT_DIR}" && cd "$2" && pwd)
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
HERE=$ROOT/packaging/ffmpeg

# Same pinned sources as packaging/ffmpeg/build.sh
FFMPEG_COMMIT=29e619e767cde9045a75c29bc9a8278ae7b3a98b
FFMPEG_URL=https://github.com/FFmpeg/FFmpeg/archive/$FFMPEG_COMMIT.tar.gz
FFMPEG_SHA256=8e4699bcb6a311772e8f513cc72ce27328891b82a598b82e7cff3dfe580875a0
OGG_COMMIT=06a5e0262cdc28aa4ae6797627a783b5010440f0
OGG_URL=https://github.com/xiph/ogg/archive/$OGG_COMMIT.tar.gz
OGG_SHA256=fd7ab06f9fe9ace6b75d4223cf9034c9648cbe9f16120a344ec82f27c605ca11
VORBIS_COMMIT=1b75110b5a2754ba1931d82dd83cb822b266a21d
VORBIS_URL=https://github.com/xiph/vorbis/archive/$VORBIS_COMMIT.tar.gz
VORBIS_SHA256=bd0f08c8a63debdce27dd71de7d953f9c92e410d1cfe263220bcb49fff2ab749

WORK=$ROOT/work/ffmpeg-build/voice-$TARGET
PREFIX=$WORK/prefix
REMAP="-ffile-prefix-map=$WORK=/wozmod -ffile-prefix-map=$ROOT=/wozmod"

case $TARGET in
  linux)
    VERSION=8.1.3-wozmod3
    CC=$(python3 "$ROOT/packaging/linux_sdk.py")
    export CC PATH="$(dirname "$CC"):$PATH"
    HOST=x86_64-pc-linux-gnu CROSS= PROGRAM=libwozmod_voice-$VERSION-linux.so
    CFLAGS="-static-libgcc -O2 -fno-ident -march=x86-64 -pipe -fPIC -DPIC -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fstack-clash-protection -pthread $REMAP"
    VORBIS_CFLAGS="-static-libgcc -O3 -fno-ident -march=x86-64 -pipe -fPIC -DPIC -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fstack-clash-protection -pthread $REMAP"
    STAGE_CFLAGS="-fvisibility=hidden -fno-semantic-interposition"
    LDFLAGS="-static-libgcc -O2 -pipe -fstack-protector-strong -fstack-clash-protection -Wl,-z,relro,-z,now -pthread -lm"
    TARGET_FLAGS=(--arch=x86_64 --target-os=linux --enable-pthreads --enable-pic)
    SHLIB_LDFLAGS=(-shared -static-libgcc -Wl,--exclude-libs,ALL -Wl,-z,relro,-z,now -pthread -lm)
    STRIP_FLAGS=(--strip-unneeded -R .comment) ;;
  windows)
    VERSION=8.1.3-wozmod2
    if command -v x86_64-w64-mingw32ucrt-gcc >/dev/null 2>&1; then
      HOST=x86_64-w64-mingw32ucrt
    else
      HOST=x86_64-w64-mingw32
    fi
    CROSS=$HOST- PROGRAM=wozmod_voice-$VERSION-windows.dll
    CFLAGS="-static-libgcc -O2 -fno-ident -march=x86-64 -pipe -D_FORTIFY_SOURCE=2 -fstack-protector-strong $REMAP"
    VORBIS_CFLAGS="-static-libgcc -O3 -fno-ident -march=x86-64 -pipe -D_FORTIFY_SOURCE=2 -fstack-protector-strong $REMAP"
    STAGE_CFLAGS="-fno-semantic-interposition"
    LDFLAGS="-static-libgcc -O2 -pipe -fstack-protector-strong"
    TARGET_FLAGS=(--arch=x86_64 --target-os=mingw32 --cross-prefix="$CROSS" --enable-w32threads)
    SHLIB_LDFLAGS=(-shared -static-libgcc -Wl,--exclude-libs,ALL -Wl,-T,"$WORK/no-ident.ld",--no-insert-timestamp -Wl,-Bstatic -lpthread -Wl,-Bdynamic -lbcrypt -lm)
    STRIP_FLAGS=(--strip-unneeded) ;;
  *) echo "usage: packaging/ffmpeg/build_voice.sh linux|windows OUT_DIR" >&2; exit 2 ;;
esac

for tool in "${CROSS}gcc" "${CROSS}strip" make pkg-config autoreconf libtoolize curl sha256sum python3; do
  command -v "$tool" >/dev/null || { echo "missing $tool (see the header of this script)" >&2; exit 1; }
done

export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1790713770
export PKG_CONFIG_LIBDIR=$PREFIX/lib/pkgconfig PKG_CONFIG_PATH=
rm -rf "$WORK" && mkdir -p "$WORK/src" "$ROOT/work/ffmpeg-build/dl"
printf 'SECTIONS { /DISCARD/ : { *(.rdata$zzz) } } INSERT BEFORE .rdata;\n' > "$WORK/no-ident.ld"

fetch() {
  local file=$ROOT/work/ffmpeg-build/dl/${1##*/}
  if [ ! -f "$file" ] || [ "$(sha256sum "$file" | cut -d' ' -f1)" != "$2" ]; then
    curl -fsSL -o "$file.part" "$1" && mv "$file.part" "$file"
  fi
  [ "$(sha256sum "$file" | cut -d' ' -f1)" = "$2" ] || { echo "$file does not match its pinned SHA-256" >&2; exit 1; }
  echo "$file"
}
unpack() {
  mkdir -p "$WORK/src/$2" && tar -xzf "$1" -C "$WORK/src/$2" --strip-components=1
}
FFMPEG_ARCHIVE=$(fetch "$FFMPEG_URL" "$FFMPEG_SHA256")
OGG_ARCHIVE=$(fetch "$OGG_URL" "$OGG_SHA256")
VORBIS_ARCHIVE=$(fetch "$VORBIS_URL" "$VORBIS_SHA256")
unpack "$FFMPEG_ARCHIVE" ffmpeg; unpack "$OGG_ARCHIVE" ogg; unpack "$VORBIS_ARCHIVE" vorbis

(cd "$WORK/src/ogg" && ./autogen.sh >/dev/null 2>&1 &&
 CFLAGS="$CFLAGS $STAGE_CFLAGS" LDFLAGS="$LDFLAGS" \
   ./configure --prefix="$PREFIX" --host="$HOST" --disable-shared --enable-static --with-pic >/dev/null &&
 make -j"$(nproc)" >/dev/null && make install >/dev/null)

(cd "$WORK/src/vorbis" && ./autogen.sh >/dev/null 2>&1 &&
 CFLAGS="$VORBIS_CFLAGS -I$PREFIX/include $STAGE_CFLAGS" LDFLAGS="$LDFLAGS -L$PREFIX/lib" \
   ./configure --prefix="$PREFIX" --host="$HOST" --disable-shared --enable-static --with-pic --disable-oggtest >/dev/null &&
 make -j"$(nproc)" >/dev/null && make install >/dev/null)

cd "$WORK/src/ffmpeg"
echo "$VERSION" > VERSION
./configure --prefix=/ffmpeg --pkg-config=pkg-config --pkg-config-flags=--static "${TARGET_FLAGS[@]}" \
  --disable-everything --disable-autodetect --disable-programs --disable-doc --disable-debug \
  --disable-network --disable-avdevice --disable-swscale --disable-avfilter --disable-x86asm \
  --enable-static --disable-shared \
  --enable-demuxer=wav \
  --enable-decoder=atrac3p --enable-decoder=pcm_f32le --enable-decoder=pcm_s16le \
  --enable-decoder=xma1 --enable-decoder=xma2 \
  --extra-cflags="$CFLAGS -I../../prefix/include $STAGE_CFLAGS" \
  --extra-ldflags="-L../../prefix/lib" \
  --extra-libs=-lm \
  > "$WORK/configure.log"
sed -i 's/^#define CC_IDENT .*/#define CC_IDENT "gcc"/' config.h
make -j"$(nproc)" libavformat/libavformat.a libavcodec/libavcodec.a libswresample/libswresample.a libavutil/libavutil.a >/dev/null

"${CROSS}gcc" $CFLAGS $STAGE_CFLAGS -Wall -Wextra -Werror \
  -I"$WORK/src/ffmpeg" -I"$PREFIX/include" \
  -c "$HERE/voice_encoder.c" -o "$WORK/voice_encoder.o"

"${CROSS}gcc" "$WORK/voice_encoder.o" \
  "$WORK/src/ffmpeg/libavformat/libavformat.a" \
  "$WORK/src/ffmpeg/libavcodec/libavcodec.a" \
  "$WORK/src/ffmpeg/libswresample/libswresample.a" \
  "$WORK/src/ffmpeg/libavutil/libavutil.a" \
  "$PREFIX/lib/libvorbisenc.a" \
  "$PREFIX/lib/libvorbis.a" \
  "$PREFIX/lib/libogg.a" \
  "${SHLIB_LDFLAGS[@]}" \
  -o "$WORK/$PROGRAM"

"${CROSS}strip" "${STRIP_FLAGS[@]}" -o "$OUT/$PROGRAM" "$WORK/$PROGRAM"

if grep -q -a -F "$ROOT" "$OUT/$PROGRAM"; then
  echo "$OUT/$PROGRAM holds the path $ROOT" >&2
  exit 1
fi

if [ "$TARGET" = windows ]; then
  python3 -I -c "
import sys
sys.path.insert(0, '$ROOT/packaging')
import windows_imports
needed = windows_imports.needed(open('$OUT/$PROGRAM', 'rb').read())
assert not needed, f'unexpected Windows DLL imports: {needed}'
print('Windows DLL imports OK (only system/UCRT DLLs)')
"
else
  nm -D --defined-only "$OUT/$PROGRAM" | grep -q " wozmod_voice_transcode$" || {
    echo "$OUT/$PROGRAM does not export wozmod_voice_transcode" >&2
    exit 1
  }
fi

(cd "$OUT" && sha256sum "$PROGRAM" > "$PROGRAM.sha256" && stat -c '%s %n' "$PROGRAM" && cat "$PROGRAM.sha256")
