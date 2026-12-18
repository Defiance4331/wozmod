"""Recompute the authored corrections for an officer from local fitted previews.

    uv run python tools/musou_recipe.py GAME PREVIEWS SLOT >work/recipe.json

PREVIEWS holds one disposable bank named SLOT-TIER.bin per fitted tier, with
the authored clip appended at the first free index. Review the result against
data/art/musou/NN.json. The index assigns each distinct fit a private clip number.
If two tiers start or stop sharing a fit, change the index before re-exporting.
Only export our own grip edits. Never commit the previews or source tracks.
"""

import argparse
import json
import struct
from pathlib import Path

from wozmod.art import musou
from wozmod.formats.linkdata import archive


def corrections(original, fitted, rest, duration, grids):
    knots = sorted({end for curves in original.values() for _, ends in curves for end in ends})
    references = {
        (tuple(values), ends): bone * 10 + axis
        for bone, curves in original.items()
        for axis, (values, ends) in enumerate(curves)
    }
    result = {}
    for bone, curves in sorted(fitted.items()):
        changes = []
        stock = original.get(bone, [])
        for axis, (values, ends) in enumerate(curves):
            old = stock[axis] if axis < len(stock) else None
            if old == (values, ends):
                changes.append(None)
                continue
            ref = references.get((tuple(values), ends))
            if ref is not None:
                changes.append(ref)
                continue
            # Negative numbers refer to the original knot list. Positive
            # numbers give normalized times introduced by the fit.
            grid = [-knots.index(t) - 1 if t in knots else round(t / duration * musou.SCALE) for t in ends]
            if grid not in grids:
                grids.append(grid)
            rule = [grids.index(grid)]
            start = 0
            for value, end in zip(values, ends, strict=True):
                base = musou.basis(old, rest[bone][axis], start, end)
                rule.append([round((v - b) * musou.SCALE) for v, b in zip(value, base, strict=True)])
                start = end
            changes.append(rule)
        if any(change is not None for change in changes):
            result[bone] = changes
    return result


def recipe(game, previews, slot):
    index = json.loads((musou.RECIPES / "index.json").read_text(encoding="utf-8"))
    name = f"{slot:02}.json"
    _, key, action, first, choices = index[name]
    model = json.loads((musou.RECIPES / name).read_text(encoding="utf-8"))["model"]
    stock = archive(game / "LINKDATA1")
    bank = stock[key]
    rest = musou.bind_pose(stock[model])
    source = struct.unpack_from("<H", bank, musou.word(bank, 16) + 18 + action * 36)[0]
    clip = musou.clip_data(bank, source)
    duration = struct.unpack_from("<f", clip, 16)[0]
    original = musou.tracks(clip)
    grids, fits = [], []
    for tier, target, attachments in choices:
        preview = (previews / f"{slot}-{tier}.bin").read_bytes()
        fitted = musou.tracks(musou.clip_data(preview, first))
        # An unused socket can contain an experimental track in a preview.
        for socket in (37, 39):
            if socket in original and not any(s == socket for _, s in attachments):
                fitted[socket] = original[socket]
        fit = corrections(original, fitted, rest, duration, grids)
        if fit not in fits:
            fits.append(fit)
        if first + fits.index(fit) != target:
            raise ValueError(f"Check the clip index for slot {slot}, tier {tier}")
    return dict(bank=key, model=model, action=action, source=source, first=first, grids=grids, fits=fits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("previews", type=Path)
    parser.add_argument("slot", type=int)
    args = parser.parse_args()
    doc = json.dumps(recipe(args.game, args.previews, args.slot), separators=(",", ":"))
    print(doc.replace(']],"', ']],\n"').replace(',"fits":', ',\n"fits":'))
