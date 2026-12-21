"""Speech-recognise each English voice clip and say whether its subtitle is the line it speaks (developer tool).

    uv run --extra native python tools/asr_audit.py [--limit N] [--ids 2442,5562]
    uv run --extra native --with faster-whisper==1.2.1 python tools/asr_audit.py --engine cpu [--limit N]

For every English-voice context of src/wozmod/text/contexts.py with a donor clip, it transcribes the clip and scores
the transcript against the context's shown English and against the donor lines of its neighbours and of every other
context behind the same table key. Verdict per context id: match (the shown English scores best), crossed (another
line scores clearly better), unclear. Writes work/asr/verdicts-<settings>.json (context ids, voice ids, clip hashes, verdicts,
scores) and work/asr/transcripts/ (game text: it stays in work/). Each transcript is cached by (clip SHA-256,
settings hash), so a rerun only does new or changed clips; tests/test_subtitle_contexts.py recomputes the verdicts
from those transcripts under WOZMOD_ASR=1 with verdicts() below.

GPU inference is the default. Set WOZMOD_WHISPER_MODEL or pass --model. Select cpu for faster-whisper int8.
cpp uses the installed whisper-cli (build with Vulkan for acceleration),
cpp-cpu disables its GPU. cuda reproduces the reviewed cache with nvidia-cublas-cu12 and nvidia-cudnn-cu12.
Candidate runs write separate verdicts until their accuracy has been checked against the reviewed cache.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import checkout

# Pinned so a rerun gives the same words: the library, the model and its Hugging Face revision, decoding and VAD.
# No VAD: its speech filter cut whole lines from WO2 PSP and some Xbox 360 clips (268 of the 585 clips that were not a
# match with it transcribe as their shown line without it; every match under 0.75 stays a match).
SETTINGS = {"faster_whisper": "1.2.1", "model": "Systran/faster-whisper-large-v3",
            "revision": "edaa852ec7e145841d8ffdb056a99866b5f0a478", "compute_type": "int8_float16", "beam_size": 5,
            "temperature": 0.0, "language": "en", "vad_filter": False, "condition_on_previous_text": False}
MATCH = 0.6  # the shown English must score this much to match (ratio of matching characters)
CROSSED_MARGIN = 0.15  # another line must beat the shown English by this much
CROSSED_FLOOR = 0.5  # and score this much itself: two near-zero scores name no line the clip says


def _norm(text: str) -> str:
    return " ".join("".join(c for c in text.casefold() if c.isalnum() or c.isspace()).split())


def score(heard: str, text: str) -> float:
    # At 200 characters the default heuristic can discard every common letter as an anchor.
    # A single early substitution then hides the rest of a nearly identical line.
    return SequenceMatcher(None, _norm(heard), _norm(text), autojunk=False).ratio()


def verdict(heard: str, shown: str, others: dict[str, str]) -> tuple[str, str | None, dict[str, float]]:
    """(match, crossed or unclear; the best other context; the scores) for one transcript. An other line with no
    words ("...") is no rival: an empty transcript would score 1.0 on it against any shown line."""
    others = {where: text for where, text in others.items() if _norm(text)}
    scores = {"shown": score(heard, shown), **{where: score(heard, text) for where, text in others.items()}}
    best = max(others, key=scores.get, default=None)
    return classify(scores["shown"], scores[best] if best else 0), best, scores


def transcripts(recipe: dict = SETTINGS) -> Path:
    """The transcript cache of these settings: <clip SHA-256>.txt per clip."""
    settings = hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:16]
    return checkout.work() / "asr/transcripts" / settings


def verdicts(contexts: list, heard: Callable[[object], str | None]) -> dict[str, tuple[str, str | None, dict]]:
    """Each voiced context's verdict by context id, scored on heard(context), its clip's transcript; a context whose
    transcript is None has none. The rivals are the neighbours and every other context behind the same table key."""
    by_id = {c.id: c for c in contexts}
    by_key: dict[bytes | None, list] = {}
    for context in contexts:
        by_key.setdefault(context.key, []).append(context)
    found = {}
    for context in contexts:
        if context.banked and (words := heard(context)) is not None:
            others = {o.id: o.text for o in by_key.get(context.key, []) if o is not context}
            others |= {n: by_id[n].text for n in context.neighbours if n in by_id}
            found[context.id] = verdict(words, context.text, others)
    return found


def _load_cuda() -> None:
    """Load the cuBLAS and cuDNN libraries of the nvidia wheels, which CTranslate2 finds only on the loader path."""
    import ctypes
    import importlib

    for name in ("nvidia.cublas.lib", "nvidia.cudnn.lib"):
        folder = Path(next(iter(importlib.import_module(name).__path__)))
        for library in sorted(folder.glob("lib*.so.*"), key=lambda f: "Lt" not in f.name):  # cublasLt first
            ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL)


def _samples(riff: bytes):
    """The clip as 16 kHz mono float samples, decoded by ffmpeg: faster-whisper's own decoder calls PyAV with an
    argument PyAV 15 removed."""
    import numpy

    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", "16000", "pipe:1"],
                         input=riff, capture_output=True, check=True).stdout
    return numpy.frombuffer(pcm, numpy.float32)


def speech_option(name: str) -> str | None:
    if value := os.environ.get(name):
        return value
    config = checkout.config()
    if config.is_file():
        return tomllib.loads(config.read_text(encoding="utf-8")).get("speech", {}).get(name)
    return None


def whisper_cli() -> Path:
    program = shutil.which(speech_option("WOZMOD_WHISPER_CLI") or "whisper-cli")
    if not program:
        raise FileNotFoundError("whisper-cli is missing")
    return Path(program).resolve()


def settings(engine: str, model: Path | None = None) -> dict:
    if engine == "cuda":
        return SETTINGS  # preserve the reviewed transcript cache
    if engine == "cpu":
        return dict(SETTINGS, compute_type="int8", device="cpu")
    if model is None:
        raise ValueError("whisper.cpp requires --model pointing to the large-v3 GGML model")
    program = whisper_cli()
    with model.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    # A private CLI build may keep the same executable across changes to its adjacent inference libraries.
    build = hashlib.sha256(program.read_bytes())
    for library in sorted({p.resolve() for pattern in ("libwhisper.so*", "libggml*.so*")
                           for p in program.parent.glob(pattern)}):
        build.update(hashlib.sha256(library.read_bytes()).digest())
    return dict(whisper_cpp=build.hexdigest(),
                model=digest, device=engine, batch_version=1, beam_size=5, language="en", temperature=0.0)


def cpp_batch(recipe: dict, model: Path, pending: dict[Path, bytes]) -> None:
    """Load the model once per batch. Publish only complete transcripts from the requested backend."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        command = [str(whisper_cli()), "-m", str(model.resolve()),
                   "-l", recipe["language"], "-bs", str(recipe["beam_size"]), "-tp", str(recipe["temperature"]),
                   "-nf", "-nt", "-otxt"]
        gpu = recipe["device"] == "cpp"
        if not gpu:
            command.append("-ng")

        def convert(item):
            index, riff = item
            name = f"{index}.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000",
                            "-c:a", "pcm_s16le", name], input=riff, check=True, cwd=folder)
            return name

        with ThreadPoolExecutor(max_workers=4) as workers:
            names = list(workers.map(convert, enumerate(pending.values())))
        for name in names:
            command.extend(["-f", name])
        with subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              encoding="utf-8", errors="replace") as process:
            backend = None
            tail = []
            for line in process.stderr:
                tail = (tail + [line])[-8:]
                if "whisper_backend_init_gpu: using " in line:
                    backend = line.strip()
                    print(backend, flush=True)
                if gpu and not backend and "processing '" in line:
                    process.kill()
                    break
            if gpu and not backend:
                raise RuntimeError("whisper-cli did not confirm a GPU backend. Check its build and device. " + "".join(tail))
            if process.wait():
                raise RuntimeError("whisper-cli failed. " + "".join(tail))
        for name, path in zip(names, pending, strict=True):
            words = (folder / (name + ".txt")).read_text(encoding="utf-8").strip()
            with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
                f.write(words)
            Path(f.name).replace(path)
        print(f"Cached {len(names)} transcripts", flush=True)


def transcriber(engine: str, recipe: dict):
    if engine == "cuda":
        _load_cuda()
    from faster_whisper import WhisperModel
    from huggingface_hub import snapshot_download
    model = WhisperModel(snapshot_download(recipe["model"], revision=recipe["revision"]),
                         device=engine, compute_type=recipe["compute_type"])

    def recognize_fast(riff: bytes) -> str:
        segments, _ = model.transcribe(_samples(riff), **{k: recipe[k] for k in (
            "beam_size", "temperature", "language", "vad_filter", "condition_on_previous_text")})
        return " ".join(s.text for s in segments)
    return recognize_fast


def panel(contexts, reviewed):
    """All unresolved clips and short, borderline and clear examples per donor."""
    groups = {}
    selected = set()
    for c in contexts:
        if not c.banked or c.id not in reviewed:
            continue
        row = reviewed[c.id]
        if row["verdict"] != "match":
            selected.add(c.id)
        else:
            groups.setdefault(c.banked[0], []).append((row["scores"]["shown"], len(c.text), c.id))
    for rows in groups.values():
        for sample in (sorted(rows), sorted(rows, reverse=True), sorted(rows, key=lambda r: r[1:])):
            selected.update(where for _, _, where in sample[:5])
    return selected


def compare(reviewed, candidate, selected):
    """Compare identical clips. Swap shown and rival scores to simulate a wrong subtitle."""
    changes, controls, accepted, missed = {}, 0, [], []
    for where in sorted(selected):
        old, new = reviewed[where], candidate[where]
        if new["clip_sha256"] != old["clip_sha256"]:
            raise ValueError(f"changed clip at {where}")
        if old["verdict"] != new["verdict"]:
            changes[where] = [old["verdict"], new["verdict"]]
        rival = old["best"]
        if old["verdict"] != "match" or not rival:
            continue
        # Only count swaps the reviewed recognizer can distinguish.
        if classify(old["scores"][rival], old["scores"]["shown"]) != "crossed":
            continue
        controls += 1
        result = classify(new["scores"][rival], new["scores"]["shown"])
        if result != "crossed":
            missed.append(where)
        if result == "match":
            accepted.append(where)
    return dict(cases=len(selected), changes=changes, swaps=controls, missed=missed, false_accepts=accepted)


def classify(shown, rival):
    if rival >= max(shown + CROSSED_MARGIN, CROSSED_FLOOR):
        return "crossed"
    return "match" if shown >= MATCH else "unclear"


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--limit", type=int, help="transcribe at most this many new clips (a pilot run)")
    parser.add_argument("--ids", help="only these voice ids, comma separated")
    parser.add_argument("--engine", choices=("cpu", "cuda", "cpp", "cpp-cpu"), default="cpp",
                        help="default: cpp (GPU required). Select cpu or cpp-cpu for CPU inference")
    parser.add_argument("--model", type=Path, default=speech_option("WOZMOD_WHISPER_MODEL"))
    parser.add_argument("--compare-all", action="store_true", help="compare every reviewed context")
    parser.add_argument("--compare", action="store_true", help="score a fixed panel against reviewed verdicts")
    args = parser.parse_args(argv)
    if args.engine.startswith("cpp") and not args.model:
        parser.error("set WOZMOD_WHISPER_MODEL or pass --model for whisper.cpp, or select --engine cpu")
    args.compare = args.compare or args.compare_all
    if args.compare and (args.ids or args.limit is not None or args.engine == "cuda"):
        parser.error("--compare requires an unrestricted candidate engine")
    return args


def main() -> int:
    args = parse_args()
    recipe = settings(args.engine, args.model)
    print(f"Speech engine: {args.engine}, transcript cache: {transcripts(recipe).name}", flush=True)
    from wozmod.formats.audio import donor_clips
    from wozmod.text.contexts import World, build_text_stage

    found = checkout.inputs()
    game, donors = Path(found["WOZMOD_GAME"]), Path(found["WOZMOD_DONORS"])
    out, cache = checkout.work() / "asr", transcripts(recipe)
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as stage:
        world = World(game, donors, build_text_stage(game, donors, Path(stage)), checkout.REPO / "data/text")
        found = world.contexts("english")
    wanted = {int(i) for i in args.ids.split(",")} if args.ids else None
    selected = None
    if args.compare:
        reviewed = json.loads((out / "verdicts.json").read_text(encoding="utf-8"))["verdicts"]
        selected = set(reviewed) if args.compare_all else panel(found, reviewed)
        if not selected:
            raise ValueError("no reviewed contexts in this checkout")

    def flush():
        import machine_lock

        with machine_lock.holding("build", f"speech audit ({len(pending)} clips)"):
            cpp_batch(recipe, args.model, pending)
            pending.clear()

    pending = {}
    recognize = None
    digests, new = {}, 0
    for clip in dict.fromkeys(c.banked for c in found if c.banked and (not wanted or c.voice_id in wanted)
                              and (selected is None or c.id in selected)):
        riff = donor_clips(world.banks, [clip])[clip]
        digest = hashlib.sha256(riff).hexdigest()
        cached = cache / f"{digest}.txt"
        if not cached.exists() and cached not in pending:
            if args.limit is not None and new >= args.limit:
                continue
            if args.engine.startswith("cpp"):
                pending[cached] = riff
                if len(pending) == 256:
                    flush()
            else:
                if recognize is None:
                    recognize = transcriber(args.engine, recipe)
                cached.write_text(recognize(riff), encoding="utf-8")
            new += 1
        digests[clip] = digest

    if pending:
        flush()

    def heard(context) -> str | None:
        return (cache / f"{digests[context.voice]}.txt").read_text(encoding="utf-8") if context.voice in digests else None

    by_id = {c.id: c for c in found}
    results = {where: {"voice_id": by_id[where].voice_id, "clip_sha256": digests[by_id[where].voice], "verdict": kind,
                       "best": best, "scores": scores}
               for where, (kind, best, scores) in verdicts(found, heard).items()}
    destination = out / ("verdicts.json" if args.engine == "cuda" and not wanted and args.limit is None
                         else f"verdicts-{cache.name}.json")
    report = {"settings": recipe, "verdicts": results}
    if args.compare:
        prefix = "comparison-all" if args.compare_all else "comparison"
        destination = out / f"{prefix}-{cache.name}.json"
        results = {where: results[where] for where in sorted(selected)}
        report["verdicts"] = results
        report["comparison"] = compare(reviewed, results, selected)
        print(json.dumps(report["comparison"]))
    destination.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"{len(results)} verdicts ({new} new transcripts) in {destination}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
