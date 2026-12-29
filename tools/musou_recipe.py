"""Recompute the authored corrections for an officer from local fitted previews.

    uv run python tools/musou_recipe.py GAME PREVIEWS SLOT >work/recipe.json

PREVIEWS holds one disposable bank named SLOT-TIER.bin per fitted tier, with
the authored opening appended at the first free index and any fitted follow-up
at the next index. Review the result against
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
    """Bone -> its corrected axes. Adds to grids each new list of curve ends: -(i + 1) for end i of the original's
    sorted distinct ends, any other end as a fraction of duration times musou.SCALE."""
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
    current = json.loads((musou.RECIPES / name).read_text(encoding="utf-8"))
    model = current["model"]
    stock = archive(game / "LINKDATA1")
    bank = stock[key]
    rest = musou.bind_pose(stock[model])
    opening = action_fits(bank, rest, previews, slot, choices, action, first, first)
    result = dict(bank=key, model=model, action=action, source=opening["source"], first=first,
                  grids=opening["grids"], fits=opening["fits"])
    if follow := current.get("follow"):
        result["follow"] = action_fits(bank, rest, previews, slot, choices, follow["action"], first, first + 1)
    return result


def action_fits(bank, rest, previews, slot, choices, action, first, preview_index):
    source = struct.unpack_from("<H", bank, musou.word(bank, 16) + 18 + action * 36)[0]
    clip = musou.clip_data(bank, source)
    duration = struct.unpack_from("<f", clip, 16)[0]
    original = musou.tracks(clip)
    grids, fits = [], []
    for tier, target, attachments in choices:
        preview = (previews / f"{slot}-{tier}.bin").read_bytes()
        fitted = musou.tracks(musou.clip_data(preview, preview_index))
        for socket in (37, 39):
            if socket in original and not any(s == socket for _, s in attachments):
                fitted[socket] = original[socket]
        fit = corrections(original, fitted, rest, duration, grids)
        if fit not in fits:
            fits.append(fit)
        if first + fits.index(fit) != target:
            raise ValueError(f"Check the clip index for slot {slot}, tier {tier}")
    return dict(action=action, source=source, grids=grids, fits=fits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("previews", type=Path)
    parser.add_argument("slot", type=int)
    args = parser.parse_args()
    doc = json.dumps(recipe(args.game, args.previews, args.slot), separators=(",", ":"))
    print(doc.replace(']],"', ']],\n"').replace(',"fits":', ',\n"fits":'))
