"""Identify the staged voice worker, including the code paths the packaging machine did not run."""

from __future__ import annotations

import hashlib
import marshal
import zipfile
from pathlib import Path
from types import CodeType

from wozmod import resources
from wozmod.install import manifest, step_keys


def _without_locations(code):
    """A comment can move every line. Keep executable instructions, constants and exception tables."""
    if not isinstance(code, CodeType):
        return code
    return code.replace(co_firstlineno=1, co_linetable=b"",
                        co_consts=tuple(_without_locations(c) for c in code.co_consts))


def _python_library(path: Path) -> str:
    """PyInstaller can write the same modules in a different order on every build."""
    modules = {}
    with zipfile.ZipFile(path) as library:
        for entry in library.infolist():
            if entry.filename in modules:
                raise ValueError(f"duplicate module in {path}: {entry.filename}")
            modules[entry.filename] = step_keys.digest(library.read(entry))
    return step_keys.key(modules)


def fingerprint(archive, internal: Path, voices: manifest.Manifest) -> str:
    """Hash the frozen imports allowed by the gate and all the shared runtime dependencies.

    Read the archive entries individually so an art module or a change in archive layout doesn't change the
    voice identity. The installer starts the workers and the separator, outside the step's own import closure.
    """
    python = archive.open_embedded_archive("PYZ.pyz")
    required = set(voices.modules) | {"wozmod.install", "wozmod.install.steps"}
    if missing := required.difference(python.toc):
        raise ValueError(f"the packaged voice worker lacks {sorted(missing)}")
    modules = {name: step_keys.digest(marshal.dumps(_without_locations(python.extract(name))))
               for name in python.toc if name in required or not name.startswith("wozmod.")
               or name.startswith("wozmod.install.")}
    scripts = {name: step_keys.digest(archive.extract(name)) for name in archive.toc if name != "PYZ.pyz"}

    # The gate limits authored data. Hash everything else, including unknown native dependencies,
    # model files, shaders, the bundled Python runtime, FFmpeg and its in-process encoder.
    excluded = {"d3d9.dll", "lettering.zip", manifest.SHIPPED}
    files = {}
    for path in manifest.files(internal):
        name = path.relative_to(internal).as_posix()
        if name in excluded or (name not in voices.bundled and any(
                name == root or name.startswith(root + "/") for root in resources.PACKAGED)):
            continue
        if name == "base_library.zip":
            files[name] = _python_library(path)
        else:
            with path.open("rb") as stream:
                files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return step_keys.key([archive.options, scripts, modules, files])
