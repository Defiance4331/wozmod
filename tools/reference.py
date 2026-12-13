"""Build and identify individual installer steps in a source checkout."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from wozmod import install, resources
from wozmod.install import gate, manifest, step_keys, steps
from wozmod.progress import Progress


def keys(names):
    root = resources.root()
    found = manifest.manifests(root)
    toolchain = step_keys.live_toolchain(need_ffmpeg=any("ffmpeg" in found[name].starts for name in names))
    return {name: step_keys.step_key({
        "mod": step_keys.mod_part(found[name], root, toolchain),
        "player": step_keys.player_part(found[name], step_keys.lettering_file(root)),
    })["key"] for name in names}


def build(step: str, folder: Path):
    spec = manifest.manifest(step)
    args = {name: Path(os.environ[f"WOZMOD_{name.upper()}"]) for name in spec.inputs}
    for name in ("staging", "out"):
        args[name] = folder / name
        args[name].mkdir()
    trace = folder / "trace.jsonl"
    steps.run({step: dict(args, jobs=install.worker_count())}, Progress(), folder / "build.log",
              mode=gate.ENFORCE, trace=trace)
    unread = gate.unread(spec, gate.records(trace))
    (folder / "unread.json").write_text(json.dumps(unread, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "keys":
        print(json.dumps(keys(sys.argv[2:])))
    else:
        build(sys.argv[1], Path(sys.argv[2]))
