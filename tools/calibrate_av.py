"""Measure the flash and impulse in a retimed synthetic clip, including the final mux."""
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import av_sync
import video_encoder


def calibration(folder: Path, offset_ms: int, cycle: int, pipeline: tuple[str, ...]) -> float:
    """A flash 100 ms into the picture, an impulse offset_ms later on the same clock. The audio track starts 20 ms late,
    so a retime that ignores its mux timestamp fails."""
    folder.mkdir(parents=True, exist_ok=True)
    video, sink, log, out = (folder / n for n in ("raw.mkv", "audio.f32", "probe.log", "out.mkv"))
    frames = np.zeros((30, 144, 256, 4), dtype=np.uint8)
    frames[6, av_sync.CELL:] = 255
    rows = []
    for i, frame in enumerate(frames):
        n = i + 1
        for cell in range(av_sync.CELLS - 1):
            if not cell or n & (1 << (cell - 1)):
                frame[:av_sync.CELL, av_sync.CELL * cell:av_sync.CELL * (cell + 1)] = 255
        rows.append(f"P {n} 0 {10_000_000 + i * 10_000_000 // 60:x}")
    log.write_text("\n".join(rows), encoding="utf-8")
    subprocess.run(["gst-launch-1.0", "-q", "fdsrc", "!", "rawvideoparse", "format=bgrx", "width=256",
                    "height=144", "framerate=60/1", "!", *pipeline, "!", "matroskamux", "!", "filesink",
                    f"location={video}"], input=frames.tobytes(), check=True, timeout=15)
    samples = np.zeros((24000, 2), dtype="<f4")
    samples[(80 + offset_ms) * 48] = .75
    samples.tofile(sink)
    reads = [(1_020_000_000 + i * 10**9 // 48000, i, min(cycle, len(samples) - i))
             for i in range(0, len(samples), cycle)]
    timing = av_sync.retime(video, sink, reads, log, out)
    if timing["frame_presents"] != list(range(1, 31)):
        raise ValueError("missing or misread flash sequence")
    times = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_frames", "-show_entries",
                                                "frame=media_type,pts_time", "-of", "json", str(out)]))["frames"]
    picture = [float(f["pts_time"]) for f in times if f["media_type"] == "video"]
    audio = next(float(f["pts_time"]) for f in times if f["media_type"] == "audio")

    def decode(*args):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out), *args, "-"])

    pixels = np.frombuffer(decode("-vf", "scale=1:1", "-pix_fmt", "gray", "-fps_mode", "passthrough",
                                  "-f", "rawvideo"), np.uint8)
    sound = np.frombuffer(decode("-f", "f32le"), "<f4")[::2]
    if pixels.max() < 200 or sound.max() < .7:
        raise ValueError("missing flash or impulse")
    measured = (audio + sound.argmax() / 48000 - picture[pixels.argmax()]) * 1000
    if abs(measured - offset_ms) > 1:
        raise ValueError(f"expected {offset_ms} ms, measured {measured:.3f} ms")
    return measured


def main():
    pipeline = video_encoder.encoder(256, 144, 60)
    print(" ".join(pipeline))
    with tempfile.TemporaryDirectory() as tmp:
        for offset, cycle in ((-30, 256), (0, 480), (45, 1024)):
            measured = calibration(Path(tmp) / str(cycle), offset, cycle, pipeline)
            print(f"{cycle} frames, expected {offset} ms, measured {measured:.3f} ms")


if __name__ == "__main__":
    main()
