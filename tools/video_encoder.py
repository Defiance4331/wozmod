"""Check the entire BGRx to H.264 conversion on the device visible inside the game sandbox."""
import os
import subprocess
from functools import cache

# Above 120 Hz run conversion and encoding concurrently and limit reference frames.
# Probe both variants because VA drivers differ in their controls.
FAST_VA = ("vapostproc ! video/x-raw(memory:VAMemory),format=NV12 ! queue ! "
           "vah264enc bitrate=12000 target-usage=7 ref-frames=1")
ENCODERS = (
    "nvh264enc bitrate=12000",
    "vapostproc ! video/x-raw(memory:VAMemory),format=NV12 ! vah264enc bitrate=12000",
    "videoconvert ! video/x-raw,format=NV12 ! vah264enc bitrate=12000",
    "videoconvert ! video/x-raw,format=NV12 ! vaapih264enc bitrate=12000",
    "videoconvert ! video/x-raw,format=I420 ! x264enc bitrate=12000 speed-preset=ultrafast tune=zerolatency",
)


@cache
def encoder(width: int, height: int, hz: int) -> tuple[str, ...]:
    failures = []
    requested = os.environ.get("WOZMOD_VIDEO_ENCODER")
    choices = (ENCODERS[0], FAST_VA, *ENCODERS[1:]) if hz > 120 else ENCODERS
    for candidate in choices:
        if requested == "vapostproc":
            if not candidate.startswith("vapostproc "):
                continue
        elif requested and requested != candidate.split(" ! ")[-1].split()[0]:
            continue
        pipeline = (*candidate.split(), "!", "h264parse")
        try:
            subprocess.run(["gst-launch-1.0", "-q", "videotestsrc", "num-buffers=3", "!",
                            f"video/x-raw,format=BGRx,width={width},height={height},framerate={hz}/1",
                            "!", *pipeline, "!", "matroskamux", "!", "fakesink"],
                           capture_output=True, check=True, timeout=10)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            failures.append(f"{candidate}: {exc.stderr or exc}")
        else:
            return pipeline
    if not failures:
        raise ValueError(f"Unknown WOZMOD_VIDEO_ENCODER: {requested}")
    raise ValueError("No working H.264 encoder. " + " ".join(failures))


OFFLINE = ("-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-bf", "0")


def check_offline() -> str:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=1920x1080",
                    "-frames:v", "1", *OFFLINE, "-f", "null", "-"], check=True)
    return OFFLINE[1]
