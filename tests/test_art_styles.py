from __future__ import annotations

from types import SimpleNamespace

from PIL import Image

from wozmod.art import build, vector


class Texture:
    pixel_format = 8

    def __init__(self, image: Image.Image, payload: bytes = b"fixture"):
        self.image = image
        self.width, self.height = image.size
        self.payload = payload

    def decode_rgba(self) -> bytes:
        return self.image.tobytes()

    def encode_rgba(self, data: bytes) -> Image.Image:
        return Image.frombytes("RGBA", self.image.size, data)


def test_sound_rows_do_not_drop_labels_missing_from_harvested_face(monkeypatch, letters):
    records = {3: {"pc_text": "Orbit"}, 11: {"pc_text": "Signal"}}
    monkeypatch.setattr(vector, "reference", lambda texture, row: records.get(row))
    mapping = {"faces": {"sound": {"rows": [
        {"base": [4069, 24, 0], "texts": [None] * 35},
    ]}}}
    label, metrics = Image.new("RGBA", (4, 4), (220, 180, 40, 255)), {"baseline": 4, "ink": [0, 0, 4, 4]}
    letters(None, native=lambda requests, keep: [(label.copy(), metrics) for _ in requests])
    donors = vector.prepare_native_labels(mapping, entries={4069})
    image = vector.native_menu_payload(Texture(Image.new("RGBA", (600, 35 * 42))), {"entry": 4069, "item": 24}, donors)
    expected = Image.new("RGBA", image.size)
    for baseline in (157, 493):  # rows 3 and 11, each at its row's pen position
        expected.alpha_composite(label, (3, baseline - 4))
    assert image.tobytes() == expected.tobytes()


def test_ability_colour_roles_cannot_reuse_direct_donor_payload(monkeypatch, letters):
    colours = {
        "blue": (16, 64, 240, 255),
        "pink": (240, 48, 144, 255),
        "yellow": (240, 208, 32, 255),
    }
    families = [(item, role) for role, start in (("blue", 60), ("pink", 66), ("yellow", 72))
                for item in range(start, start + 6)]
    roles = {f"4079.{item}": role for item, role in families}
    monkeypatch.setattr(vector, "reference", lambda texture, row: {"pc_text": "Fixture", "role_variant": roles.get(texture)})
    metrics = {"baseline": 3, "ink": [0, 0, 4, 4]}
    target = Texture(Image.new("RGBA", (128, 64)), b"fixture")
    donor_art = Image.new("RGBA", target.image.size)
    donor_art.paste((200, 0, 200, 255), (2, 4, 10, 26))
    source = Texture(donor_art, b"incorrect")
    recipe = {"entry": 4079, "item": 60, "texture": 0, "wo1-x360": [507, 59, 0], "count": 18}
    letters(None, native=lambda requests, keep: [(Image.new("RGBA", (4, 4), colours[request["role"]]), metrics)
                                                 for request in requests])
    donors = {507: {item - 1: SimpleNamespace(textures=[source]) for item, _ in families},
              **vector.prepare_native_labels({"textures": [recipe]}, entries={4079})}
    failures = []
    for (_, edit), (item, role) in zip(vector.expanded(recipe), families, strict=True):
        image = build.payload(target, edit, donors, None)
        if not isinstance(image, Image.Image):
            failures.append((item, role, "returned donor payload", image))
            continue
        actual = {colour: count for count, colour in image.getcolors(image.width * image.height)}
        expected = {(0, 0, 0, 0): 128 * 64 - 16, colours[role]: 16}
        if image.size != target.image.size or actual != expected:
            failures.append((item, role, image.size, actual))
    assert not failures, failures


def test_stage_placement_does_not_clip_left_or_top_halo(monkeypatch, letters):
    monkeypatch.setattr(vector, "reference", lambda texture, row: None)  # no catalog rows: only the strip letters
    target = Texture(Image.new("RGBA", (32, 35)))
    failures = []
    for name, height, baseline, top in (("Tall", 35, 30, 0), ("Small", 10, 7, 22)):
        label = Image.new("RGBA", (10, height), (49, 32, 8, 32))
        label.paste((220, 180, 40, 255), (3, 2, 7, baseline))
        metrics = {"baseline": baseline, "ink": [3, 2, 7, baseline]}
        letters(None, native=lambda requests, keep, drawn=(label, metrics): [drawn for _ in requests])
        strip = {"strips": [{"entry": 4077, "item": 30, "count": 1}], "names": [name]}
        donors = vector.prepare_native_labels({"stage_names": strip}, entries={4077})
        expected = Image.new("RGBA", target.image.size)
        expected.alpha_composite(label, (0, top))
        image = build.payload(target, {"stage_name": name}, donors, None)
        if image.size != expected.size or image.tobytes() != expected.tobytes():
            failures.append((name, image.getbbox()))
    assert not failures, failures


def native_sheet(monkeypatch, letters, hires_sheet, item: int, fill_box: tuple, label, metrics):
    """4079.item's hires sheet with every label `label` (metrics `metrics`): an ability (60 to 77, a 35-high window)
    or the base label (80, 31 high), its pen at the left and baseline of the donor fill `fill_box` (stock texels)."""
    monkeypatch.setattr(vector, "reference", lambda texture, row: {"pc_text": "Fixture", "role_variant": "yellow"})
    fill = Image.new("RGBA", (128, 64))
    fill.paste((255, 255, 255, 255), fill_box)
    donors = {16: {0: SimpleNamespace(textures=[Texture(fill)])}}
    letters(lambda request: (label.copy(), metrics),
            native=lambda requests, keep: [(label.copy(), metrics) for _ in requests])
    mapping = {"textures": [{"entry": 4079, "item": item, "texture": 0, "wo1-x360": [16, 0, 0]}]}
    donors |= vector.prepare_native_labels(mapping, entries={4079})
    return hires_sheet(Image.new("RGBA", (128, 64)), mapping, 4079, item, native=True, donors=donors)[4079, item][1]


def test_triple_scale_glow_stays_inside_sampled_height(monkeypatch, letters, hires_sheet):
    """Bug: a faint glow row under the label hangs past the bottom of the window the quad samples, so the label
    must move up by the overhang, and only where its window is shorter than the label needs."""
    label = Image.new("RGBA", (48, 96))
    label.paste((214, 117, 107, 255), (4, 6, 44, 88))
    label.paste((16, 16, 16, 1), (8, 95, 40, 96))  # the glow: alpha 1, 15 px below the baseline
    metrics = {"baseline": 80, "ink": [8, 12, 40, 80]}
    failures = []
    for item, window in ((80, 31), (76, 35)):
        art = native_sheet(monkeypatch, letters, hires_sheet, item, (10, 2, 60, 27), label, metrics)
        y = 27 * 3 - 80  # the pen's baseline: 1
        y -= max(0, y + 96 - window * 3)  # moved up by the glow's overhang past the window
        expected = Image.new("RGBA", art.size)
        expected.alpha_composite(label, (10 * 3 - 8, y))
        if art.getchannel("A").tobytes() != expected.getchannel("A").tobytes():
            failures.append((item, art.getbbox(), expected.getbbox()))
    assert not failures, failures


def test_triple_scale_outline_moves_inside_the_left_edge(monkeypatch, letters, hires_sheet):
    """Bug: no left-edge rule, so a 4-px outline before a fill 3.82 px in stops the 3x build (4079.80)."""
    label = Image.new("RGBA", (48, 100))
    label.paste((214, 117, 107, 255), (4, 15, 44, 96))
    metrics = {"baseline": 87, "ink": [16, 27, 40, 88]}
    art = native_sheet(monkeypatch, letters, hires_sheet, 80, (3, 2, 60, 28), label, metrics)
    expected = Image.new("RGBA", art.size)
    expected.alpha_composite(label, (-4, 28 * 3 - 87))  # 3 * 3 - 16 = -7 puts the outline at -3: three right
    assert art.getchannel("A").tobytes() == expected.getchannel("A").tobytes()
