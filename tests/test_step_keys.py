"""The install step keys (wozmod.install.step_keys): a step's key changes with exactly what its output depends on.

The tests build a small repository in tmp_path. What the keys assume, that neither the worker count nor the
environment changes a step's output, is held elsewhere: install/steps.py fixes every worker's environment
(tests/test_steps.py), workers.ordered_map joins in hand-out order (tests/test_workers.py), the speech threads decode
each line as a fresh decoder would (tests/test_voices_phones.py), and a partial menu art build on one worker in
another environment writes the install build's entries (tests/test_art_build.py). What a step reads (bundled files,
disc members, modules, programs) the read gate holds to the key's manifest in every build from source
(install/gate.py, tests/test_gate.py).
"""
from __future__ import annotations

import dataclasses
import json
import textwrap
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from wozmod.install import manifest, step_keys, steps

STEPS = set(steps.STEPS)
ROWS = [{"key": "a1", "ref": ["wo1-x360", "ens", 3, "dialog", 1], "en": "Donor wording"},
        {"key": "b2", "en": "Our wording"}]
REPO = {
    "src/wozmod/__init__.py": '"""The package."""\n',
    "src/wozmod/version.py": '__version__ = "1"\n',
    "src/wozmod/resources.py": 'PACKAGED = ("data/art", "data/text", "data/movies.json", "data/stock_pieces.json", "runtime")\n',
    "src/wozmod/install/__init__.py": """
        from wozmod.lib import helper
        from wozmod.version import __version__ as VERSION

        NICE = 10

        def _text_table(game, donors, out):
            from wozmod.text import build
            build(out)

        def _voice_banks(game, donors, speech, out, jobs):
            from wozmod.voices import run
            run(NICE)

        def _menu_art(game, donors, lettering, staging, out, jobs):
            from wozmod.art import compose
            compose()

        def install():
            helper()
            return VERSION, DLL
        """,
    "src/wozmod/text.py": 'from wozmod import shared\nTEXT = "data/text"\nMOVIES = "data/movies.json"\ndef build(out): pass\n',
    "src/wozmod/shared.py": 'SHARED_H = "runtime/shared.h"\n',
    "src/wozmod/voices/__init__.py": "from .build import run\n",
    "src/wozmod/voices/build.py": 'TABLE = "data/text/table.json"\ndef run(nice):\n    from wozmod import deep\n',
    "src/wozmod/deep.py": 'import os\nKNOB = os.environ.get("WOZMOD_VOICE_KNOB")\n',
    "src/wozmod/art.py": 'from wozmod import shared\nMAPPING = "data/art/map.json"\n'
                         'def compose(): pass\n',
    "src/wozmod/lib.py": "def helper(): pass\n",
    "data/stock_pieces.json": json.dumps({"format": 1, "stamp": [1, 2], "pieces": {
        "OROCHI_Z.exe": [[512, 16, "aa", "text"]], "LINKDATA1": [[4079, "bb", None, "voices art", 1]],
        "LINKDATA2": [], "data/Sound/Voice/Voice.bin": [[7, "cc", "", 1]]}}),
    "data/text/table.json": json.dumps({"rows": ROWS}),
    "data/text/movie_captions.json": "{}",
    "data/art/map.json": "{}",
    "data/movies.json": "[]",
    "data/checks/route.toml": "",
    "runtime/shared.h": "#define SITE 0x10\n",
    "runtime/english_runtime.c": "int x;",
    "uv.lock": "lock",
    "native/src/lib.rs": "fn main() {}",
    "packaging/pins.json": json.dumps({"d3d9.dll": {"size": 2, "sha256": "dl"}, "lettering.zip": {"size": 2, "sha256": "le"},
                                       "ffmpeg": {"linux": {"sha256": "ff"}, "windows": {"sha256": "fw"}}}),
}


def _repo(tmp_path: Path) -> Path:
    for name, text in REPO.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(textwrap.dedent(text), encoding="utf-8")
    return tmp_path


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _repin_member(monkeypatch, disc: str, member: str) -> None:
    from wozmod.donors.inventory import DONORS

    donor = DONORS[disc]
    files = tuple(dataclasses.replace(f, sha256="0" * 64) if f.path == member else f for f in donor.files)
    assert files != donor.files, member
    monkeypatch.setitem(DONORS, disc, dataclasses.replace(donor, files=files))


def _repin_program(monkeypatch, disc: str) -> None:
    from wozmod.donors import DISCS

    each = DISCS[disc]
    plain = dataclasses.replace(each.program.plain, sha256="0" * 64)
    monkeypatch.setitem(DISCS, disc, dataclasses.replace(each, program=dataclasses.replace(each.program, plain=plain)))


def _table(rows: list[dict]) -> str:
    return json.dumps({"rows": rows})


def test_each_step_key_changes_with_exactly_the_inputs_its_output_depends_on(tmp_path, monkeypatch):
    """Bug: an input drops out of a step's key, so a stale step stays installed (a donor pin or the speech model
    changes and the old voices are kept); or one leaks into the wrong key, so a caption edit or a DLL-only release
    rebuilds the voices for minutes."""
    from wozmod.voices import phones

    root = _repo(tmp_path)
    install, pieces, table = root / "src/wozmod/install/__init__.py", root / "data/stock_pieces.json", root / "data/text/table.json"
    toolchain = {"python": "3.14.0", "ffmpeg": "8.1"}
    lettering = tmp_path / "lettering.zip"
    lettering.write_bytes(b"bundle")
    edits = {
        "a stock piece only the text reads": ({"text"}, lambda: _edit(pieces, '"aa"', '"ab"')),
        "a stock entry the voices and the art read": ({"voices", "art"}, lambda: _edit(pieces, '"bb"', '"bc"')),
        "a clip wozmod only serves": (set(), lambda: _edit(pieces, '"cc"', '"cd"')),
        "a disc member only the voices read": ({"voices"}, lambda: _repin_member(monkeypatch, "wo2-x360", "link_vodat.bdx")),
        "a disc member all three read": (STEPS, lambda: _repin_member(monkeypatch, "wo2-x360", "linkdata_ens.idx")),
        "a dub schedule only the text reads": ({"text"}, lambda: _repin_member(monkeypatch, "wo1-x360", "linkdata_fns/369.bin")),
        "a decrypted program": ({"text", "art"}, lambda: _repin_program(monkeypatch, "wo2-psp")),
        "the WO2 X360 program": (STEPS, lambda: _repin_program(monkeypatch, "wo2-x360")),
        "the lettering bundle": ({"art"}, lambda: lettering.write_bytes(b"other bundle")),
        "the DLL and lettering pins, which an install does not check": (set(), lambda: _edit(root / "packaging/pins.json", '"dl"', '"dm"')),
        "the speech model": ({"voices"}, lambda: monkeypatch.setattr(phones, "MODEL", {"en-us/mdef": (1, "other")})),
        "a translation's English": ({"text", "voices"}, lambda: table.write_text(_table([ROWS[0], {**ROWS[1], "en": "Other"}]), encoding="utf-8")),
        "a translation's donor pointer": ({"text", "voices"},
                                          lambda: table.write_text(_table([{**ROWS[0], "ref": ["x"]}, ROWS[1]]), encoding="utf-8")),
        "a caption file of the text": ({"text"}, lambda: (root / "data/text/movie_captions.json").write_text('{"a": 1}', encoding="utf-8")),
        "an art recipe": ({"art"}, lambda: (root / "data/art/map.json").write_text('{"row": 1}', encoding="utf-8")),
        "the movie list": ({"text"}, lambda: (root / "data/movies.json").write_text("[1]", encoding="utf-8")),
        "a define the text and the art read": ({"text", "art"}, lambda: (root / "runtime/shared.h").write_text("#define SITE 0x11\n", encoding="utf-8")),
        "the runtime's own C (a DLL-only release)": (set(), lambda: (root / "runtime/english_runtime.c").write_text("", encoding="utf-8")),
        "the version": (set(), lambda: _edit(root / "src/wozmod/version.py", "1", "2")),
        "a module imported inside a function": ({"voices"}, lambda: _edit(root / "src/wozmod/deep.py", "import os", "import os  # x")),
        "a package's __init__": ({"voices"}, lambda: _edit(root / "src/wozmod/voices/__init__.py", "run", "run  # x")),
        "the step function": ({"voices"}, lambda: _edit(install, "run(NICE)", "run(NICE + 1)")),
        "an installer value the step names": ({"voices"}, lambda: _edit(install, "NICE = 10", "NICE = 11")),
        "a setting only the art reads": ({"art"}, lambda: monkeypatch.setenv("WOZMOD_ART_TRACE", "1")),
        "a setting no step declares": (set(), lambda: monkeypatch.setenv("WOZMOD_VOICE_KNOB", "1")),
        "the worker count": (set(), lambda: monkeypatch.setenv("WOZMOD_JOBS", "3")),
        "another environment variable": (set(), lambda: monkeypatch.setenv("LANG", "ja_JP.SJIS")),
        "the Python runtime": (STEPS, lambda: toolchain.update(python="3.14.1")),
        "the ffmpeg executable": ({"voices"}, lambda: toolchain.update(ffmpeg="8.2")),
        "a module only the rest of the installer loads": (set(), lambda: _edit(root / "src/wozmod/lib.py", "pass", "return")),
        "installer code outside the steps": (set(), lambda: _edit(install, "helper()", "helper(); helper()")),
        "data the release does not bundle": (set(), lambda: (root / "data/checks/route.toml").write_text("x = 1", encoding="utf-8")),
    }

    def keys():
        return {step: found["key"] for step, found in step_keys.keys(root, dict(toolchain), lettering).items()}

    wrong = []
    for name, (expected, edit) in edits.items():
        before = keys()
        edit()
        after = keys()
        changed = {step for step in STEPS if after[step] != before[step]}
        if changed != expected:
            wrong.append(f"{name}: changed {sorted(changed)}, expected {sorted(expected)}")
    assert wrong == []


def test_every_part_of_a_manifest_is_in_its_steps_key(tmp_path, monkeypatch):
    """Bug: the key leaves out a part of the manifest the read gate admits (the programs a step starts, a setting, a
    disc's program, the record's stamp), so the gate lets a step read what its key does not cover and a stale step
    stays installed. A new Manifest field fails here until it has a change below and the key hashes it."""
    from wozmod.donors import DISCS

    root = _repo(tmp_path)
    found = manifest.manifests(root)["voices"]
    changes = {
        "step": None,
        "inputs": found.inputs[:-1],
        "installer": {**found.installer, "_other": "0" * 64},
        "modules": (*found.modules, "wozmod.other"),
        "bundled": (*found.bundled, "data/text/other.json"),
        "donors": {disc: names[:-1] for disc, names in found.donors.items()},
        "programs": tuple(DISCS) if not found.programs else (),
        "stock_stamp": (0, 0),
        "stock": found.stock[:-1],
        "environment": (*found.environment, "WOZMOD_OTHER"),
        "starts": (*found.starts, "other"),
    }

    def key(each: manifest.Manifest) -> str:
        monkeypatch.setattr(manifest, "manifests", lambda root=None: {"voices": each})
        return step_keys.keys(root, {})["voices"]["key"]

    before = key(found)
    unchanged = [f.name for f in dataclasses.fields(found) if changes[f.name] is not None
                 and key(dataclasses.replace(found, **{f.name: changes[f.name]})) == before]
    assert (unchanged, before == key(dataclasses.replace(found))) == ([], True)


def test_a_module_edited_between_two_manifests_is_read_again(tmp_path):
    """Bug: the parsed-module cache is keyed by the module's name or path rather than its bytes, so after an edit
    that adds an import the manifest keeps the old closure, and the gate refuses the step's new module (or the key
    misses it) until the process restarts."""
    root = _repo(tmp_path)
    before = {step: "wozmod.lib" in found.modules for step, found in manifest.manifests(root).items()}
    _edit(root / "src/wozmod/shared.py", 'SHARED_H', 'from wozmod import lib\nSHARED_H')
    after = {step: "wozmod.lib" in found.modules for step, found in manifest.manifests(root).items()}
    assert (before, after) == ({"text": False, "voices": False, "art": False}, {"text": True, "voices": False, "art": True})


def test_a_step_function_that_takes_an_unkeyed_input_is_refused(tmp_path):
    """Bug: _build starts passing a step a new input; the key leaves it out and the old output is kept."""
    root = _repo(tmp_path)
    _edit(root / "src/wozmod/install/__init__.py", "def _text_table(game, donors, out)", "def _text_table(game, donors, table, out)")
    with pytest.raises(step_keys.StepKeyError, match="table"):
        step_keys.keys(root, {})


def _outputs():
    return {step: {f"wozmod/{step}.bin": "1" * 64} for step in STEPS}


def _ship(root, outputs, program):
    lettering = root / "lettering.zip"
    lettering.write_bytes(b"bundle")
    document = step_keys.shipped_document(root, outputs, lettering, program)
    (root / manifest.SHIPPED).write_text(json.dumps(document), encoding="utf-8")
    return step_keys.keys(root)


def test_the_shipped_keys_are_the_ones_the_release_source_gives_and_follow_the_players_pins(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    found = manifest.manifests(root)
    outputs = _outputs()
    release = _ship(root, outputs, "f" * 64)
    (root / "src").rename(root / "no-source")
    assert manifest.manifests(root) == found
    for step, identity in step_keys.keys(root).items():
        assert step_keys.matches(step, identity, "old key", outputs[step])
        assert not step_keys.matches(step, identity, "old key", {})
    (root / "lettering.zip").write_bytes(b"other bundle")
    monkeypatch.setenv("WOZMOD_DREAM_ENGINE", "cpu")
    _edit(root / "data/stock_pieces.json", '"aa"', '"ab"')
    for step, identity in step_keys.keys(root).items():
        previous = step_keys.installed_key(release[step], outputs[step])
        assert not step_keys.matches(step, identity, previous, outputs[step])


class Frozen:
    """The archive entries read from the packaged program, without importing PyInstaller in developer tests."""
    options = ["hash_seed=0"]

    def __init__(self, names):
        self.toc = {"__main__": b"bootstrap"}
        self.modules = dict.fromkeys([*names, "wozmod.install", "wozmod.install.steps", "wozmod.art"], b"module")

    def open_embedded_archive(self, name):
        assert name == "PYZ.pyz"
        return SimpleNamespace(toc=self.modules, extract=self.modules.__getitem__)

    def extract(self, name):
        return self.toc[name]


@pytest.fixture
def packaged(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "packaging"))
    import voice_program

    root = _repo(tmp_path)
    voices = manifest.manifest("voices", root)
    archive = Frozen(voices.modules)
    internal = root / "stage"
    internal.mkdir()

    def fingerprint():
        return voice_program.fingerprint(archive, internal, voices)

    return internal, archive, fingerprint


def test_shipped_keys_isolate_private_codecs_and_keep_unknown_sources_shared(packaged):
    internal, archive, fingerprint = packaged
    before = fingerprint()
    (internal / "d3d9.dll").write_bytes(b"new runtime")
    (internal / "lettering.zip").write_bytes(b"new lettering")
    assert fingerprint() == before
    (internal / "unknown.dll").write_bytes(b"shared")
    assert fingerprint() != before


def test_a_release_built_with_another_rust_compiler_keeps_no_step(packaged):
    """A different compiled codec invalidates every changed result, even when its sources did not change."""
    internal, _, fingerprint = packaged
    codec = internal / "wozmod_native.so"
    codec.write_bytes(b"compiler one")
    root = internal.parent
    outputs = _outputs()
    first = _ship(root, outputs, fingerprint())
    codec.write_bytes(b"compiler two")
    changed = {step: {f"wozmod/{step}.bin": "2" * 64} for step in STEPS}
    second = _ship(root, changed, fingerprint())
    for step in STEPS:
        previous = step_keys.installed_key(first[step], outputs[step])
        assert not step_keys.matches(step, second[step], previous, outputs[step])


def test_a_cross_build_names_the_compiler_it_declares_without_running_one(packaged, monkeypatch):
    """Windows identifies the compiler's actual output under Wine, where no compiler is available."""
    internal, _, fingerprint = packaged
    monkeypatch.setenv("PATH", "")
    codec = internal / "wozmod_native.pyd"
    codec.write_bytes(b"first build")
    first = fingerprint()
    codec.write_bytes(b"second build")
    assert fingerprint() != first


def test_the_text_and_art_keys_hold_no_voices_module():
    """Bug: a text or art module imports from wozmod.voices (at its top or inside a function), so every voice-only
    update changes the text and art keys and every player rebuilds those steps with it."""
    found = manifest.manifests()
    voices = {step: [m for m in found[step].modules if m.split(".")[:2] == ["wozmod", "voices"]] for step in ("text", "art")}
    assert voices == {"text": [], "art": []}


def test_voice_encoder_pin_changes_only_the_voices_step_key(packaged):
    internal, _, fingerprint = packaged
    root = internal.parent
    outputs = _outputs()
    before = _ship(root, outputs, fingerprint())
    for runtime in ("ffmpeg", "libwozmod_voice.so", "libonnxruntime.so", "onnxruntime.dll",
                    "vcruntime140.dll", "separator.spv", "wozmod_voice.dll"):
        (internal / runtime).write_bytes(b"changed")
        after = _ship(root, outputs, fingerprint())
        assert {step for step in STEPS if before[step] != after[step]} == {"voices"}, runtime
        before = after


def test_repacking_the_python_library_keeps_local_voices_until_a_module_changes(packaged):
    internal, _, fingerprint = packaged

    def release(*modules):
        with zipfile.ZipFile(internal / "base_library.zip", "w") as library:
            for name, data in modules:
                library.writestr(name, data)
        return _ship(internal.parent, _outputs(), fingerprint())["voices"]

    a, b = ("a.pyc", b"first"), ("pkg/b.pyc", b"second")
    local = {"wozmod/voices.bin": "2" * 64}
    previous = step_keys.installed_key(release(a, b), local)
    assert step_keys.matches("voices", release(b, a), previous, local)
    for modules in ((a,), (a, ("pkg/b.pyc", b"edited")), (a, ("other.pyc", b"second"))):
        assert not step_keys.matches("voices", release(*modules), previous, local)


def test_a_duplicate_python_module_cannot_hide_behind_another_copy(packaged):
    internal, _, fingerprint = packaged
    with zipfile.ZipFile(internal / "base_library.zip", "w") as library:
        library.writestr("a.pyc", b"first")
        with pytest.warns(UserWarning, match="Duplicate name"):
            library.writestr("a.pyc", b"second")
    with pytest.raises(ValueError, match="a.pyc"):
        fingerprint()


def test_frozen_voice_code_ignores_line_moves_and_art_but_tracks_executable_changes(packaged):
    _, archive, fingerprint = packaged
    name = "wozmod.voices.build"
    source = "def convert():\n    return 1"
    archive.modules[name] = compile(source, name, "exec")
    first = fingerprint()
    archive.modules[name] = compile("# comment\n" + source, name, "exec")
    archive.modules["wozmod.art"] = b"new art tooling"
    assert fingerprint() == first
    archive.modules[name] = compile(source.replace("1", "2"), name, "exec")
    assert fingerprint() != first
    del archive.modules[name]
    with pytest.raises(ValueError, match="wozmod.voices.build"):
        fingerprint()


def test_packaging_refuses_empty_or_shared_outputs(tmp_path):
    root = _repo(tmp_path)
    for group in ({}, _outputs()["art"], {"d3d9.dll": "2" * 64}):
        with pytest.raises(step_keys.StepKeyError):
            _ship(root, _outputs() | {"voices": group}, "e" * 64)


def test_an_imported_constant_is_not_a_second_module_on_case_insensitive_disks(tmp_path):
    root = _repo(tmp_path)
    (root / "src/wozmod/discs.py").write_text("DISCS = ()\n", encoding="utf-8")
    _edit(root / "src/wozmod/text.py", "import shared", "import DISCS, discs")
    names = manifest.manifest("text", root).modules
    assert "wozmod.discs" in names and "wozmod.DISCS" not in names


def test_bad_release_metadata_cannot_fall_back_to_a_checkout_key(tmp_path):
    root = _repo(tmp_path)
    _ship(root, _outputs(), "a" * 64)
    path = root / manifest.SHIPPED
    doc = json.loads(path.read_bytes())
    path.write_text(json.dumps(doc | {"platform": "another"}), encoding="utf-8")
    with pytest.raises(step_keys.StepKeyError):
        step_keys.keys(root)
    del doc["steps"]["voices"]["program"]
    for contents in (json.dumps(doc), "{", "[]"):
        path.write_text(contents, encoding="utf-8")
        with pytest.raises(step_keys.StepKeyError):
            step_keys.keys(root)


def test_live_toolchain_hashes_only_runtime_packages(monkeypatch):
    """Bug: live_toolchain hashes every installed dev tool (pytest, ruff, capstone), so upgrading or adding a dev
    package invalidates every step's checkout key and reference build cache."""
    import importlib.metadata

    dists = [
        SimpleNamespace(name="pillow", version="12.1.0", requires=[]),
        SimpleNamespace(name="wozmod-native", version="0.1.0", requires=[]),
        SimpleNamespace(name="pytest", version="9.0.2", requires=[]),
        SimpleNamespace(name="ruff", version="0.15.12", requires=[]),
    ]
    monkeypatch.setattr(importlib.metadata, "distributions", lambda: dists)
    before = step_keys.live_toolchain(need_ffmpeg=False)["packages"]
    assert before == ["pillow==12.1.0", "wozmod-native==0.1.0"]
    dists.append(SimpleNamespace(name="new-dev-tool", version="1.0.0", requires=[]))
    assert step_keys.live_toolchain(need_ffmpeg=False)["packages"] == before
    dists[0] = SimpleNamespace(name="pillow", version="12.2.0", requires=[])
    assert step_keys.live_toolchain(need_ffmpeg=False)["packages"] == ["pillow==12.2.0", "wozmod-native==0.1.0"]
