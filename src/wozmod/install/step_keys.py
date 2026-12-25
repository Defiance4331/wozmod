"""Checkout keys describe the build inputs. A release also knows the exact result of each step.

The release hashes the complete set of destination names and hashes, scoped to the inputs and settings
it built with. Voices can legitimately differ across machines. Only that step may also reuse a local
result bound to the packaged voice program, its inputs and the recorded inventory. Movies have donor pins.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import sys
import tomllib
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from platform import machine

from wozmod import platform, resources
from wozmod.install import manifest
from wozmod.install.manifest import Manifest, StepKeyError

SCHEME = 3
RELEASE_SCHEME = 4


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def key(document) -> str:
    return digest(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())


def _file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


ONLY_STEP_USING_NATIVE_FILE = {
    "src/pixels.rs": "art",
    **{f"src/{name}.rs": "voices" for name in
       ("align", "cuda", "lips", "network", "scenes", "separator", "speech", "vulkan")},
}


def _step_toolchain(found: Manifest, toolchain: dict) -> dict:
    """The part of toolchain that can change this step's output. A native file counts for every step unless
    ONLY_STEP_USING_NATIVE_FILE gives it to one."""
    selected = toolchain.copy()
    if "ffmpeg" not in found.starts:
        selected.pop("ffmpeg", None)
        selected.pop("voice_encoder", None)
    if "native" in selected:
        selected["native"] = {path: digest for path, digest in selected["native"].items()
                              if ONLY_STEP_USING_NATIVE_FILE.get(path, found.step) == found.step}
    return selected


def mod_part(found: Manifest, root: Path, toolchain: dict) -> dict:
    """The mod's part of a step's key, as one JSON document (see the module docstring)."""
    modules = {name: manifest.source_file(root, name) for name in found.modules}
    return {"scheme": SCHEME, "step": found.step, "inputs": list(found.inputs), "installer": found.installer,
            "modules": {name: _file_digest(path) if path else None for name, path in modules.items()},
            "bundled": {name: _file_digest(root / name) if (root / name).is_file() else None for name in found.bundled},
            "environment": list(found.environment), "starts": list(found.starts), "toolchain": _step_toolchain(found, toolchain)}


def _req_name(requirement: str) -> str | None:
    """Distribution name of a PEP 508 requirement when unconditional (no extra marker)."""
    spec, _, marker = requirement.partition(";")
    if marker and "extra" in marker:
        return None
    if match := re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec):
        return re.sub(r"[-_.]+", "-", match.group(1)).lower()
    return None


def _runtime_packages() -> list[str]:
    """Installed runtime dependencies of wozmod (transitively, including wozmod-native), excluding dev tools."""
    seeds: list[str] = []
    pyproject = resources.root() / "pyproject.toml"
    if pyproject.is_file():
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        for req in (*project.get("dependencies", ()), *project.get("optional-dependencies", {}).get("native", ())):
            if name := _req_name(req):
                seeds.append(name)
    if not seeds:
        try:
            for req in importlib.metadata.requires("wozmod") or ():
                if name := _req_name(req):
                    seeds.append(name)
        except importlib.metadata.PackageNotFoundError:
            pass
        seeds.append("wozmod-native")
    installed = {re.sub(r"[-_.]+", "-", d.name).lower(): d for d in importlib.metadata.distributions()}
    seen: dict[str, str] = {}
    todo = list(seeds)
    while todo:
        name = todo.pop()
        if name in seen or name not in installed:
            continue
        dist = installed[name]
        seen[name] = f"{dist.name}=={dist.version}"
        for req in dist.requires or ():
            if dep := _req_name(req):
                todo.append(dep)
    return sorted(seen.values())


def live_toolchain(*, need_ffmpeg: bool = True) -> dict:
    """A checkout's: the Python, its runtime packages, the native codec's binary and the ffmpeg on this machine."""
    native = importlib.util.find_spec("wozmod_native")
    binaries = [] if native is None or not native.origin else sorted(
        p for p in Path(native.origin).parent.iterdir() if p.suffix in {".so", ".pyd", ".dll"})
    ffmpeg = resources.ffmpeg() if need_ffmpeg else None
    if ffmpeg:
        run = platform.run_hidden([ffmpeg, "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        ffmpeg = {"binary": _file_digest(Path(shutil.which(ffmpeg) or ffmpeg)), "version": run.stdout}
    encoder = resources.voice_encoder() if need_ffmpeg else None
    voice_encoder = _file_digest(Path(encoder)) if encoder else None
    return {"python": [sys.version, platform.NAME, machine()],
            "packages": _runtime_packages(),
            "native": {p.name: _file_digest(p) for p in binaries}, "ffmpeg": ffmpeg,
            **({"voice_encoder": voice_encoder} if voice_encoder else {})}


def shipped_document(root: Path, outputs: dict[str, dict[str, str]],
                     lettering: Path, voice_program: str) -> dict:
    """Only checksums and the source manifests needed by the frozen read gate go into the package."""
    found = manifest.manifests(root)
    if outputs.keys() != found.keys() or not all(outputs.values()):
        raise StepKeyError("expected a nonempty output for every install step")
    seen = set(movie_keys()) | {"d3d9.dll"}
    steps = {}
    for step, spec in found.items():
        files = outputs[step]
        if duplicates := seen.intersection(files):
            raise StepKeyError(f"multiple steps produce {min(duplicates)}")
        seen.update(files)
        player = player_part(spec, lettering)
        steps[step] = {"manifest": manifest.source_parts(spec), "output": output_key(player, files)}
    steps["voices"]["program"] = voice_program
    return {"scheme": RELEASE_SCHEME, "platform": platform.release_name(), "steps": steps}


def _stock_pieces(found: Manifest) -> str:
    read = [[p.file, p.at, p.length, p.sha256, p.decoded_sha256] for p in found.stock]
    return digest(json.dumps([list(found.stock_stamp), read]).encode())


def _donor_pins(found: Manifest) -> dict:
    from wozmod.donors import DISCS
    from wozmod.donors.inventory import DONORS

    members = {disc: {f.path: f.sha256 for f in DONORS[disc].files} for disc in DISCS}
    pins = {disc: {name: members[disc][name] for name in names} for disc, names in found.donors.items()}
    if found.programs:
        pins["programs"] = {disc: DISCS[disc].program.plain.sha256 for disc in found.programs}
    return pins


def lettering_file(root: Path | None = None) -> Path:
    """The lettering.zip a step build gets where its install names none: the release's own, else a checkout's
    WOZMOD_LETTERING (steps.Inputs.environment)."""
    bundled = Path(root or resources.root()) / "lettering.zip"
    if bundled.is_file() or "WOZMOD_LETTERING" not in os.environ:
        return bundled
    return Path(os.environ["WOZMOD_LETTERING"])


def _lettering(lettering: Path) -> str:
    """The bytes of the lettering.zip the install gives the step: a checkout's need not be the release's (decision 55),
    so its pin would keep the art built from another one."""
    try:
        return _file_digest(lettering)
    except OSError as error:
        raise StepKeyError(f"{lettering} cannot be read ({error.strerror}), so the art step has no key") from None


def _speech_pins() -> str:
    from wozmod.voices.phones import MODEL

    return key(MODEL)


def _separator_pins() -> str:
    from wozmod.voices.separation import MODEL

    return key(MODEL)


PLAYER_INPUTS: dict[str, Callable[[Manifest, Path], object]] = {
    "game": lambda found, lettering: _stock_pieces(found),
    "donors": lambda found, lettering: _donor_pins(found),
    "lettering": lambda found, lettering: _lettering(lettering),
    "speech": lambda found, lettering: _speech_pins(),
    "separator": lambda found, lettering: _separator_pins(),
}


def player_part(found: Manifest, lettering: Path) -> dict:
    return {"inputs": {name: PLAYER_INPUTS[name](found, lettering) for name in found.inputs},
            "environment": {name: os.environ.get(name) for name in found.environment}}


@lru_cache(maxsize=4)
def _live_toolchain() -> str:
    return json.dumps(live_toolchain())


def step_key(document: dict) -> dict:
    """The build key and the individual input hashes compared in the install log."""
    parts = {"mod": document["mod"] if isinstance(document["mod"], str) else key(document["mod"]),
             **{name: key(value) for name, value in document["player"]["inputs"].items()},
             "environment": key(document["player"]["environment"])}
    return {"key": key(parts), "parts": parts}


def output_key(player: dict, files: dict[str, str]) -> str:
    """The same files are evidence only for the player inputs and settings used to build them."""
    return key([player, files])


def installed_key(identity: dict, files: dict[str, str]) -> str:
    """A release binds the local result to the program and inputs that produced it."""
    if "output" not in identity:
        return identity["key"]
    return key([identity["key"], files])


def matches(step: str, identity: dict, previous: str, files: dict[str, str]) -> bool:
    if "output" not in identity:
        return previous == identity["key"]
    if output_key(identity["player"], files) == identity["output"]:
        return True
    return step == "voices" and previous == installed_key(identity, files)


def keys(root: Path | None = None, toolchain: dict | None = None, lettering: Path | None = None) -> dict[str, dict]:
    """Checkout keys feed developer verification. Release keys never depend on checkout tools."""
    root = Path(root or resources.root())
    lettering = lettering or lettering_file(root)
    found = manifest.manifests(root)
    shipped = root / manifest.SHIPPED
    if not shipped.is_file():
        if toolchain is None:
            toolchain = json.loads(_live_toolchain())
        return {step: step_key({"mod": mod_part(spec, root, toolchain), "player": player_part(spec, lettering)})
                for step, spec in found.items()}

    document = json.loads(shipped.read_bytes())
    if document.get("scheme") != RELEASE_SCHEME or document.get("platform") != platform.release_name():
        raise StepKeyError(f"{manifest.SHIPPED} has the wrong scheme or platform")
    result = {}
    for step, spec in found.items():
        entry = document["steps"][step]
        output = entry.get("output")
        mod = entry.get("program") if step == "voices" else output
        if not all(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) for value in (mod, output)):
            raise StepKeyError(f"{manifest.SHIPPED} has incomplete {step} keys")
        player = player_part(spec, lettering)
        identity = step_key({"mod": mod, "player": player})
        result[step] = {**identity, "output": output, "player": player}
    return result


def movie_keys() -> dict[str, str]:
    """Each movie's place in the game folder, with its key: the pin it is copied and checked against."""
    from wozmod.movies import movie_donors

    return {f"wozmod/movie/{f.path}": f.sha256 for donor in movie_donors().values() for f in donor.files}
