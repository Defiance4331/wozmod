from __future__ import annotations

import hashlib
import importlib
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import fake_program
from wozmod.art import build, lettering, vector
from wozmod.art.bundle import MetricsOnly, read_bundle


renderer = importlib.import_module("wozmod.art.render")
RASTER = sorted(vector.RASTERS)[0]


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _recipe(tmp_path, monkeypatch):
    source = tmp_path / "text.json"
    source.write_text(json.dumps({"ALPHA": 1}), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    recipe = tmp_path / "recipe.json"
    monkeypatch.setattr(renderer, "RECIPE", recipe)
    request = {"kind": "header", "text": "ALPHA", "scale": 2,
               "raster": RASTER, "options": ["--look", "value_dim"]}
    identity = lettering.key(request)
    encoded = dict(request, text={"text_sha256": _digest("ALPHA")})
    squish = {"kind": "squish", "base": identity, "width": 3, "fill": [2, 6]}
    return recipe, identity, request, {"format_version": 2, "metrics_only": [],
                                     "requests": {identity: encoded, lettering.key(squish): squish}}


def test_render_cannot_drop_recipe_key_text_or_squish_with_raw_ink_instead_of_measured_fill(tmp_path, monkeypatch, letters):
    """Bug: a recipe key, text or squish is dropped, or a squish takes raw ink instead of the measured fill; the release
    bundle ships pixels compose only measures, or the full-width oracle bundle drops them."""
    recipe, identity, request, document = _recipe(tmp_path, monkeypatch)
    plain = {"kind": "squish", "base": identity, "width": 3, "fill": None}
    document["requests"][lettering.key(plain)] = plain
    document["metrics_only"] = [identity]
    recipe.write_text(json.dumps(document), encoding="utf-8")
    observed = []

    def synthetic(request):
        observed.append(request)
        image = Image.new("RGBA", (8, 2))
        image.putdata([(30 * x, 0, 0, 255) for _ in range(2) for x in range(8)])
        return image, {
            "baseline": 2, "ink": [1, 0, 7, 2],
            "pen": 1, "advance": 8, "size": [8, 2], "_lettering": identity, "counterpart": "BETA",
        }

    letters(synthetic, native=lambda requests: [], outlines=lambda folder: b"outlines")
    path = tmp_path / "letters.zip"
    result = renderer.render(path, jobs=2)
    layers, outlines = read_bundle(path, hashlib.sha256(recipe.read_bytes()).hexdigest())
    assert outlines == b"outlines"
    squish_key = lettering.key({"kind": "squish", "base": identity, "width": 3, "fill": [2, 6]})
    actual = {key: (image.size, metrics) for key, (image, metrics) in layers.items()}
    assert observed == [request]
    assert result["layers"] == 3
    assert actual == {
        identity: ((8, 2), {"baseline": 2, "ink": [1, 0, 7, 2],
                           "pen": 1, "advance": 8, "size": [8, 2]}),
        squish_key: ((7, 2), {"baseline": 2, "ink": [1.25, 0, 5.75, 2], "fill": [2, 5],
                             "pen": 1.25, "advance": 6, "size": [7, 2]}),
        lettering.key(plain): ((5, 2), {"baseline": 2, "ink": [1, 0, 4, 2],
                                       "pen": 1, "advance": 4, "size": [5, 2]}),
    }
    assert list(layers[squish_key][0].get_flattened_data())[:7] == [
        (0, 0, 0, 255), (21, 0, 0, 255), (67, 0, 0, 255), (105, 0, 0, 255),
        (142, 0, 0, 255), (188, 0, 0, 255), (0, 0, 0, 0),
    ]
    assert isinstance(layers[identity][0], MetricsOnly)
    renderer.render(tmp_path / "full.zip", full_width=True)
    full, _ = read_bundle(tmp_path / "full.zip", hashlib.sha256(recipe.read_bytes()).hexdigest())
    assert list(full[identity][0].get_flattened_data()) == [(30 * x, 0, 0, 255) for _ in range(2) for x in range(8)]


@pytest.mark.parametrize("bug, message", [
    ("unresolved_text", "unresolved text SHA-256"),
    ("changed_request", "request SHA-256 mismatch"),
    ("wrong_version", "format version"),
    ("missing_full_width_base", "no full-width base"),
    ("duplicate_request_key", "duplicate lettering recipe key"),
])
def test_render_cannot_ship_a_changed_or_unresolvable_recipe(tmp_path, monkeypatch, letters, bug, message):
    recipe, identity, _, document = _recipe(tmp_path, monkeypatch)
    letters(lambda request: (Image.new("RGBA", (8, 2)), {"baseline": 2, "ink": [1, 0, 7, 2], "fill": [1, 7]}),
            native=lambda requests: [], outlines=lambda folder: b"outlines")
    if bug == "unresolved_text":
        document["requests"][identity]["text"] = {"text_sha256": "0" * 64}
    elif bug == "changed_request":
        document["requests"][identity]["scale"] = 1
    elif bug == "wrong_version":
        document["format_version"] = 1
    elif bug == "missing_full_width_base":
        document["requests"].pop(identity)
    payload = json.dumps(document)
    if bug == "duplicate_request_key":
        encoded = json.dumps(document["requests"][identity])
        payload = '{"format_version":2,"metrics_only":[],"requests":{' + json.dumps(identity) + ':' + encoded + ',' + json.dumps(identity) + ':' + encoded + '}}'
    recipe.write_text(payload, encoding="utf-8")
    path = tmp_path / "letters.zip"
    with pytest.raises(ValueError, match=message):
        renderer.render(path)
    assert not path.exists()


def test_recipe_from_trace_cannot_keep_raw_label_text_or_change_a_request(tmp_path, monkeypatch):
    """Bug: the traced label text is written verbatim into the tracked recipe, or the
    encoded request no longer decodes to the request the build asked for."""
    source = tmp_path / "text.json"
    source.write_text(json.dumps({"rows": ["QUIT GAME", "RESUME"]}), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    monkeypatch.setattr(renderer, "RECIPE", tmp_path / "recipe.json")
    pause = {"kind": "pause", "text": "QUIT GAME", "scale": 2, "target": 61.5, "counterpart": "RESUME"}
    squish = {"kind": "squish", "base": lettering.key(pause), "width": 99.25, "fill": None}
    trace = tmp_path / "trace"
    trace.mkdir()
    for request in (pause, squish):
        (trace / f"{lettering.key(request)}.json").write_text(json.dumps(request), encoding="utf-8")
    (trace / f"{lettering.key(squish)}.pixels").touch()
    assert renderer.write_recipe([trace]) == 2
    written = (tmp_path / "recipe.json").read_text(encoding="utf-8")
    assert "QUIT GAME" not in written and "RESUME" not in written
    requests, _, metrics_only = renderer._load_requests()
    assert requests == {lettering.key(pause): pause, lettering.key(squish): squish}
    assert metrics_only == {lettering.key(pause)}


def test_traced_build_cannot_ship_a_full_width_label_it_draws_without_pixels(tmp_path, monkeypatch, letters):
    """Bug: a label drawn at full width is recorded as measured only (compose then fails),
    or reading a base inside its squish keeps that base's pixels in the release bundle."""
    source = tmp_path / "text.json"
    source.write_text(json.dumps(["FITS", "OVERFLOWS"]), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    monkeypatch.setattr(renderer, "RECIPE", tmp_path / "recipe.json")
    monkeypatch.setattr(lettering, "TRACE", str(tmp_path / "trace"))
    def drawn(request):
        image = Image.new("RGBA", (12, 4))
        image.paste((255, 255, 255, 255), (1, 0, 11, 4))
        return image, {"ink": [1, 0, 11, 4], "baseline": 4}

    letters(drawn)
    bases = {}
    for text in ("FITS", "OVERFLOWS"):
        bases[text] = lettering.key({"kind": "header", "text": text, "scale": 1, "raster": RASTER,
                                     "options": []})
        label, metrics = lettering.header(text, 1, RASTER)
        label, metrics = lettering.squeezed(label, metrics, (0, 20 if text == "FITS" else 5, 4), 1, True)
        Image.new("RGBA", (40, 8)).paste(label, (2, 2))
    renderer.write_recipe([tmp_path / "trace"])
    _, _, metrics_only = renderer._load_requests()
    assert metrics_only == {bases["OVERFLOWS"]}


def _cached_recipe(tmp_path, monkeypatch):
    """A recipe of two headers, three native labels and a squish, and a producer whose layers differ by request."""
    texts = ["ALPHA", "BETA", "GAMMA", "DELTA", "EPSILON"]
    source = tmp_path / "text.json"
    source.write_text(json.dumps(texts), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    recipe = tmp_path / "recipe.json"
    monkeypatch.setattr(renderer, "RECIPE", recipe)
    plain = [{"kind": "header", "text": text, "scale": 2, "raster": RASTER, "options": []}
             for text in texts[:2]]
    plain += [{"kind": "native", "text": text, "style": "sound.sound"} for text in texts[2:]]
    plain.append({"kind": "squish", "base": lettering.key(plain[0]), "width": 3, "fill": None})
    recipe.write_text(json.dumps({"format_version": 2, "metrics_only": [], "requests": {
        lettering.key(request): {name: {"text_sha256": _digest(value)} if name == "text" else value
                                 for name, value in request.items()} for request in plain}}), encoding="utf-8")

    def layer(text, scale):
        image = Image.new("RGBA", (len(text) + scale, 3))
        image.putdata([(len(text) * 20 + x, scale, 0, 255) for _ in range(3) for x in range(image.width)])
        return image, {"baseline": 3, "ink": [0.5, 0, len(text) + 0.25, 3], "text": text}

    drawn = []

    def produce(request):
        drawn.append(request["text"])
        return layer(request["text"], request["scale"])

    def native(requests):
        drawn.extend(request["text"] for request in requests)
        return [layer(request["text"], 1) for request in requests]

    return plain, drawn, dict(produce=produce, native=native, outlines=lambda folder: b"outlines")


def test_a_render_from_a_partial_layer_cache_ships_the_bundle_a_full_render_does(tmp_path, monkeypatch, letters):
    """Bug: a render that takes some layers from the cache pairs the native labels it still draws with the wrong
    requests, or a cached layer comes back with other pixels, mode or metrics, so the bundle differs from an
    uncached render's; or it redraws layers the cache holds."""
    plain, drawn, producer = _cached_recipe(tmp_path, monkeypatch)
    letters(producer.pop("produce"), **producer)
    monkeypatch.setattr(lettering, "font_python", lambda: "font-python")
    monkeypatch.setattr(renderer, "renderer_key", lambda python: "renderer")
    cache = tmp_path / "cache"
    renderer.render(tmp_path / "uncached.zip", jobs=2)
    expected = (tmp_path / "uncached.zip").read_bytes()
    runs = {}
    for name in ("cold", "warm", "partial"):
        if name == "partial":
            for request in (plain[0], plain[3]):
                (cache / "renderer" / f"{lettering.key(request)}.json").unlink()
            (cache / "renderer" / renderer.LayerCache.OUTLINES).unlink()
        drawn.clear()
        renderer.render(tmp_path / f"{name}.zip", jobs=2, cache=cache)
        runs[name] = ((tmp_path / f"{name}.zip").read_bytes() == expected, sorted(drawn))
    assert runs == {"cold": (True, ["ALPHA", "BETA", "DELTA", "EPSILON", "GAMMA"]), "warm": (True, []),
                    "partial": (True, ["ALPHA", "DELTA"])}


def test_the_layer_cache_key_changes_with_each_renderer_input(tmp_path, monkeypatch):
    """Bug: a renderer input drops out of the cache key, so a render after a change to the font code (the faces among
    it), the font Python or the system libraries serves layers the old renderer drew."""
    repo, python = tmp_path / "repo", tmp_path / "python"
    paths = [repo / "src/wozmod/fonts/menu.py", repo / "src/wozmod/art/lettering.py",
             repo / "src/wozmod/runtime/latin_font.py"]
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("a", encoding="utf-8")
    python = fake_program.program(python, "print('fontforge 20251009')\n")
    monkeypatch.setattr(renderer.build, "REPO", repo)
    edits = {**{path.relative_to(repo).as_posix(): lambda path=path: path.write_text("b", encoding="utf-8") for path in paths},
             "a new font module": lambda: (repo / "src/wozmod/fonts/new.py").write_text("a", encoding="utf-8"),
             "font Python libraries": lambda: fake_program.program(python, "print('fontforge 20260101')\n")}
    unchanged = []
    for name, edit in edits.items():
        before = renderer.renderer_key(str(python))
        edit()
        if renderer.renderer_key(str(python)) == before:
            unchanged.append(name)
    assert unchanged == []


def test_everything_the_font_python_imports_is_in_the_layer_cache_key(font_python):
    """Bug: a font module imports a module outside RENDERER_SOURCES, so an edit to that module leaves cached layers
    drawn by the old code."""
    python = font_python
    fonts = sorted(p.stem for p in (build.REPO / "src/wozmod/fonts").glob("*.py")
                   if p.stem not in {"__init__", "menu_references"})
    script = ("import importlib, sys\n"
              f"for name in {['wozmod.art.lettering', *(f'wozmod.fonts.{stem}' for stem in fonts)]!r}:\n"
              "    importlib.import_module(name)\n"
              "print('\\n'.join(sorted(m.__file__ for m in list(sys.modules.values()) if getattr(m, '__file__', None))))")
    run = subprocess.run([python, "-c", script], capture_output=True, text=True, env=lettering.font_environment(), encoding="utf-8")
    assert run.returncode == 0, run.stderr[-2000:]
    roots = [build.REPO / root for root in renderer.RENDERER_SOURCES]
    ours = [Path(f) for f in run.stdout.split() if Path(f).is_relative_to(build.REPO / "src")]
    outside = [f.relative_to(build.REPO).as_posix() for f in ours
               if f.name != "__init__.py" and not any(f == root or f.is_relative_to(root) for root in roots)]
    assert outside == []


def test_render_round_trips_serif_action_and_scaled_native_requests(tmp_path, monkeypatch, letters):
    """Bug: write_recipe or render rejects or drops serif, action, or scale=3 native requests, so an install using a
    pre-rendered lettering bundle fails on Wave 2/3/4 hi-res sheets."""
    source = tmp_path / "text.json"
    source.write_text(json.dumps(["ALPHA", "BETA", "GAMMA"]), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    recipe = tmp_path / "recipe.json"
    monkeypatch.setattr(renderer, "RECIPE", recipe)
    trace = tmp_path / "trace"
    trace.mkdir()
    reqs = [
        {"kind": "serif", "style": "card", "text": "ALPHA", "scale": 3, "max_width": 600},
        {"kind": "action", "style": "level_up", "text": "BETA", "scale": 3, "max_width": 480},
        {"kind": "native", "style": "sound.sound", "text": "GAMMA", "scale": 3},
    ]
    for req in reqs:
        ident = lettering.key(req)
        (trace / f"{ident}.json").write_text(json.dumps(req), encoding="utf-8")
        (trace / f"{ident}.pixels").touch()
    assert renderer.write_recipe([trace]) == 3

    def batch(colour):
        def _draw(items):
            return [(Image.new("RGBA", (6, 4), colour), {"ink": [0, 0, 6, 4], "baseline": 3}) for _ in items]
        return _draw

    letters(
        lambda r: (_ for _ in ()).throw(AssertionError(f"unexpected single produce: {r}")),
        native=batch((10, 20, 30, 255)),
        serif=batch((40, 50, 60, 255)),
        action=batch((70, 80, 90, 255)),
        outlines=lambda folder: b"outlines",
    )
    bundle = tmp_path / "letters.zip"
    result = renderer.render(bundle, jobs=2)
    assert result["layers"] == 3
    layers, _ = read_bundle(bundle, hashlib.sha256(recipe.read_bytes()).hexdigest())
    assert set(layers) == {lettering.key(r) for r in reqs}
    assert layers[lettering.key(reqs[0])][0].getpixel((0, 0)) == (40, 50, 60, 255)
    assert layers[lettering.key(reqs[1])][0].getpixel((0, 0)) == (70, 80, 90, 255)
    assert layers[lettering.key(reqs[2])][0].getpixel((0, 0)) == (10, 20, 30, 255)


def test_sharded_batch_render_matches_single_worker_bundle_bytes(tmp_path, monkeypatch, letters):
    """Bug: sharding a large ff or native batch drops, reorders or mis-pairs a request across shards, or diverges from
    a single-worker render."""
    count = renderer.BATCH_SHARD + 6
    texts = [f"ITEM_{index:02d}" for index in range(count)]
    source = tmp_path / "text.json"
    source.write_text(json.dumps(texts), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    recipe = tmp_path / "recipe.json"
    monkeypatch.setattr(renderer, "RECIPE", recipe)
    requests = {}
    for index, text in enumerate(texts):
        request = {"kind": "ff", "family": f"fam_{index % 3}", "text": text}
        requests[lettering.key(request)] = {**request, "text": {"text_sha256": _digest(text)}}
    recipe.write_text(json.dumps({"format_version": 2, "metrics_only": [], "requests": requests}), encoding="utf-8")

    shard_sizes = []

    def draw_ff(items):
        shard_sizes.append(len(items))
        return [(Image.new("RGBA", (4, 2), (int(item["text"][-2:]), len(item["family"]), 0, 255)),
                 {"ink": [0, 0, 4, 2], "text": item["text"]}) for item in items]

    letters(lambda r: (_ for _ in ()).throw(AssertionError(f"unexpected single produce: {r}")),
            ff=draw_ff, outlines=lambda folder: b"outlines")
    single, sharded = tmp_path / "single.zip", tmp_path / "sharded.zip"
    renderer.render(single, jobs=1)
    assert shard_sizes == [count]
    shard_sizes.clear()
    renderer.render(sharded, jobs=4)
    assert len(shard_sizes) > 1 and sum(shard_sizes) == count
    assert sharded.read_bytes() == single.read_bytes()
