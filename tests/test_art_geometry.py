from __future__ import annotations

from PIL import Image

from wozmod.art import vector


def test_header_compaction_does_not_move_other_rows_or_clip_alpha_origin(monkeypatch, letters, hires_sheet):
    monkeypatch.setattr(vector, "COMPACT_HEADER", {(4060, 33, 3): ("Alder horizon", 0.75, 1.5)})
    fill = (214, 192, 116, 255)
    served = Image.new("RGBA", (256, 256))
    for row in range(4):
        served.paste(fill, (4, row * 56 + 14, 100, row * 56 + 46))

    def rendered_label(request):
        options, s = request["options"], request["scale"]
        hscale = float(options[options.index("--hscale") + 1]) if "--hscale" in options else 1
        width = round(100 * hscale * s)
        image = Image.new("RGBA", (width + 2 * s, 20 * s))
        image.paste(fill, (s, 2 * s, width + s, 18 * s))
        return image, {"ink": [s, 2 * s, width + s, 18 * s], "baseline": 18 * s}

    letters(rendered_label)
    faces = {"header": {"rows": [{"wo1-x360": [493, 13, 0], "texts": [None, None, None, "Alder horizon"]}]}}
    edit = {"bands": [(56 * row, 56 * (row + 1)) for row in range(4)],
            "rows": [[{"wo1-x360": [493, 13, 0], "row": row}] for row in range(4)]}
    compact, ordinary = (hires_sheet(served, {"faces": faces, "textures": [dict(edit, entry=entry, item=item)]},
                                     entry, item, plate=(256, 224, 224, 0))[entry, item][1]
                         for entry, item in [(4060, 33), (4080, 38)])
    untouched = served.crop((0, 0, 256, 168)).resize((768, 504), Image.Resampling.NEAREST)
    assert compact.crop((0, 0, 768, 504)).getchannel("A").tobytes() == untouched.getchannel("A").tobytes()
    assert compact.crop((0, 0, 768, 504)).tobytes() == ordinary.crop((0, 0, 768, 504)).tobytes()
    # the compact row starts at 1.5 texels, its 75 texels of ink from the label's own left; the ordinary one keeps
    # the official left of 4 and its 100 texels
    assert compact.crop((0, 504, 768, 672)).getbbox() == (round(1.5 * 3), 30 * 3, round(1.5 * 3) + 75 * 3, 46 * 3)
    assert ordinary.crop((0, 504, 768, 672)).getbbox() == (4 * 3, 30 * 3, (4 + 100) * 3, 46 * 3)
