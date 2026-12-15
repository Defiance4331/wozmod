"""Measure MenuSans ability labels from local WO2 X360 textures with the font Python.

Run with PYTHONPATH=src python3 tools/font_fidelity.py DONORS > work/baseline.json
and repeat with --baseline work/baseline.json after changing the drawings.
Use --search-pen to screen nearby shared weights on two colour roles and report
the third separately. No drawing, donor text or image is written to the report.
Losses are percentage points, lower is better. This pilot does not certify a face.
"""

from __future__ import annotations

import argparse
from collections import defaultdict, deque
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import mean, median
from unittest.mock import patch

import numpy as np
from PIL import Image


def fill(image):
    """Light ink over the dark ability rim, using the production placement estimator."""
    pixels = np.asarray(image, dtype=float)
    return pixels[..., 3] / 255 * np.clip((pixels[..., :3].max(2) - 100) / 140, 0, 1)


def spans(mask):
    columns = (mask >= 0.5).any(axis=0)
    return np.flatnonzero(np.diff(np.r_[False, columns, False])).reshape(-1, 2)


def centered(mask):
    """Translate the coverage centroid to a common origin without resizing the ink."""
    y, x = np.indices(mask.shape)
    cy, cx = (float((coord * mask).sum() / mask.sum()) for coord in (y, x))
    canvas = np.zeros((64, 64))
    for dy in (0, 1):
        for dx in (0, 1):
            iy = 31 - int(cy) + dy
            ix = 31 - int(cx) + dx
            weight = abs(cy % 1 - dy) * abs(cx % 1 - dx)
            canvas[iy : iy + len(mask), ix : ix + mask.shape[1]] += weight * mask
    return canvas


def distance(a, b):
    """Soft intersection-over-union loss, in percentage points."""
    return float(100 * np.abs(a - b).sum() / np.maximum(a, b).sum())


def shape(mask):
    y, x = np.where(mask > 0)
    return centered(mask[y.min() : y.max() + 1, x.min() : x.max() + 1])


def join_step(paths, box):
    """Right edge discontinuity across the round e crossbar, in design units."""
    from wozmod.fonts.menu_effects import coverage, path

    _, top, right, bottom = box
    scale = 64
    cy = (top + bottom) / 2
    band = coverage(
        lambda ctx: path(ctx, paths, 256 - right * scale, 8 - cy * scale, scale),
        320,
        16,
    )
    upper, lower = (np.flatnonzero(row >= 0.5)[-1] for row in (band[5], band[10]))
    return float(upper - lower) / scale


def premult(image):
    rgba = np.asarray(image, dtype=float) / 255
    rgba[..., :3] *= rgba[..., 3:]
    return rgba


def phase_errors(observed, single, ratio):
    """Translate the 3x drawing by each possible whole texel before box sampling."""
    w, h = single.size
    scaled = single.resize((round(w * ratio), h), Image.Resampling.BICUBIC)
    size = ((scaled.width + 8) // 3, (h + 8) // 3)
    losses = []
    for dy in range(3):
        for dx in range(3):
            canvas = Image.new("RGBA", (size[0] * 3, size[1] * 3))
            canvas.paste(scaled, (dx, dy))
            predicted = shape(fill(canvas.resize(size, Image.Resampling.BOX)))
            losses.append(distance(observed, predicted))
    return losses


def sampling_control(crop):
    """Measure the loss the sampling procedure assigns to the donor itself.

    At phase (0,0) only RGBA conversion rounding remains. The other phases
    deliberately place its edges across sampling cells. This is a sensitivity
    check, not a lower bound or a correction to subtract from candidate loss.
    """
    enlarged = crop.resize((3 * crop.width, 3 * crop.height), Image.Resampling.NEAREST)
    return phase_errors(shape(fill(crop)), enlarged, 1)


def placed_phases(losses, y):
    """Keep all horizontal phases at the actual vertical position of the label."""
    start = (y % 3) * 3
    return losses[start : start + 3]


def max_cluster(mask: np.ndarray) -> int:
    """Largest 8-connected True component in a boolean mask."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    best = 0
    ys, xs = np.where(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist(), strict=True):
        if seen[y0, x0]:
            continue
        q = deque([(y0, x0)])
        seen[y0, x0] = True
        cnt = 0
        while q:
            y, x = q.popleft()
            cnt += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if (
                        0 <= ny < h
                        and 0 <= nx < w
                        and mask[ny, nx]
                        and not seen[ny, nx]
                    ):
                        seen[ny, nx] = True
                        q.append((ny, nx))
        if cnt > best:
            best = cnt
    return best


def count_notches(paths, scale_to_1x: float) -> int:
    """Count visible notches: two >=15 deg opposite-turning corners <1.0 1x-px apart."""
    notches = 0
    for c in paths:
        if len(c) < 3:
            continue
        n = len(c) - 1
        corners = []
        for i in range(n):
            seg_in = c[1 + (i - 1) % n]
            seg_out = c[1 + i]
            p = seg_in[-1]
            p_prev = (
                seg_in[-2]
                if seg_in[0] == "C"
                else (c[0] if i == 0 else c[1 + (i - 2) % n][-1])
            )
            p_next = seg_out[1]
            v1 = (p[0] - p_prev[0], p[1] - p_prev[1])
            v2 = (p_next[0] - p[0], p_next[1] - p[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2)
            if l1 > 1e-6 and l2 > 1e-6:
                ang = math.degrees(
                    math.acos(
                        max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                    )
                )
                if ang >= 15.0:
                    corners.append((p, v1[0] * v2[1] - v1[1] * v2[0]))
        for i in range(len(corners)):
            (p1, s1), (p2, s2) = corners[i], corners[(i + 1) % len(corners)]
            if (
                math.hypot(p2[0] - p1[0], p2[1] - p1[1]) * scale_to_1x < 1.0
                and (s1 * s2) < 0
            ):
                notches += 1
    return notches


def aligned_glyph(donor_mask: np.ndarray, single: Image.Image, ratio: float) -> dict:
    """Sub-pixel align a 3x candidate onto the unblurred 1x donor grid (1/3 px steps).

    Returns soft-IoU loss, binary-IoU loss (100*(1-IoU)), max red/blue 8-connected
    clusters, and best sub-pixel offset in 1x pixels. Exact donor texels score 0.0.
    """
    w, h = single.size
    sw = max(1, round(w * ratio))
    scaled = single.resize((sw, h), Image.Resampling.BICUBIC) if sw != w else single
    ys, xs = np.where(donor_mask > 0)
    crop = donor_mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    dh, dw = crop.shape
    pad = 2
    H, W = dh + 2 * pad, dw + 2 * pad
    obs = np.zeros((H, W))
    obs[pad : pad + dh, pad : pad + dw] = crop

    sc_fill = fill(scaled)
    sy_idx, sx_idx = np.where(sc_fill > 0)
    if not len(sy_idx) or not obs.sum():
        return dict(
            soft=100.0,
            bin=100.0,
            max_red=int((obs >= 0.5).sum()),
            max_blue=0,
            dx=0.0,
            dy=0.0,
        )
    scy = float(
        (sy_idx * sc_fill[sy_idx, sx_idx]).sum() / sc_fill[sy_idx, sx_idx].sum()
    )
    scx = float(
        (sx_idx * sc_fill[sy_idx, sx_idx]).sum() / sc_fill[sy_idx, sx_idx].sum()
    )
    oy, ox = np.indices((H, W))
    ocy = float((oy * obs).sum() / obs.sum()) * 3 + 1.0
    ocx = float((ox * obs).sum() / obs.sum()) * 3 + 1.0
    base_y, base_x = round(ocy - scy), round(ocx - scx)

    best_soft = 100.0
    best_down = np.zeros_like(obs)
    best_off = (0, 0)
    for dy in range(-4, 5):
        for dx in range(-4, 5):
            can = Image.new("RGBA", (W * 3, H * 3))
            can.paste(scaled, (base_x + dx, base_y + dy))
            down = fill(can.resize((W, H), Image.Resampling.BOX))
            loss = distance(obs, down)
            if loss < best_soft:
                best_soft = loss
                best_down = down
                best_off = (dy, dx)

    obs_bin = obs >= 0.5
    pred_bin = best_down >= 0.5
    inter = int((obs_bin & pred_bin).sum())
    union = int((obs_bin | pred_bin).sum())
    bin_loss = 100.0 * (1.0 - inter / max(1, union))
    return dict(
        soft=best_soft,
        bin=bin_loss,
        max_red=max_cluster(obs_bin & (~pred_bin)),
        max_blue=max_cluster(pred_bin & (~obs_bin)),
        dx=round(best_off[1] / 3.0, 4),
        dy=round(best_off[0] / 3.0, 4),
    )


def placement_shifts(
    donor_fill: np.ndarray, actual_fill: np.ndarray, text_len: int
) -> dict | None:
    """Measure per-letter horizontal center shifts (ours - donor) in 1x pixels."""
    d_cuts, a_cuts = spans(donor_fill), spans(actual_fill)
    if len(d_cuts) != text_len or len(a_cuts) != text_len:
        return None
    dxs = [
        float((al + ar) / 2 - (dl + dr) / 2)
        for (dl, dr), (al, ar) in zip(d_cuts, a_cuts, strict=True)
    ]
    yy = np.arange(donor_fill.shape[0])[:, None]
    dy = float(
        (yy * actual_fill).sum() / max(1e-9, actual_fill.sum())
        - (yy * donor_fill).sum() / max(1e-9, donor_fill.sum())
    )
    return dict(
        per_letter=dxs,
        mean_abs_dx=mean(abs(v) for v in dxs),
        max_abs_dx=max(abs(v) for v in dxs),
        signed_mean_dx=mean(dxs),
        dy=dy,
    )


def compare(old, new):
    if (
        new["repeat_noise"] != old["repeat_noise"]
        or new["ambiguous"] != old["ambiguous"]
    ):
        raise ValueError("donor sample changed")
    if "donor_control" in old and old["donor_control"] != new.get("donor_control"):
        raise ValueError("donor sampling control changed")
    for field in ("steps", "rows", "glyphs", "contours"):
        if old[field].keys() != new[field].keys():
            raise ValueError(f"coverage changed for {field}")
    changes = {}
    for key, values in new["glyphs"].items():
        previous = old["glyphs"][key]
        if values == previous:
            continue
        if min(values) > max(previous):
            changes[key] = "worse across phases"
        elif max(values) < min(previous):
            changes[key] = "better across phases"
        else:
            changes[key] = "overlapping ranges"
    return dict(
        glyphs=changes,
        worse_rows={
            metric: [
                key
                for key, row in new["rows"].items()
                if row[metric] > old["rows"][key][metric]
            ]
            for metric in ("ink", "alpha", "rgba")
        },
        contour_changes={
            k: v for k, v in new["contours"].items() if v != old["contours"][k]
        },
        steps={k: v for k, v in new["steps"].items() if v},
        rows={
            k: {m: v - old["rows"][k][m] for m, v in row.items()}
            for k, row in new["rows"].items()
        },
    )


def measure(root, *, ability_only=False):
    from wozmod.art import build, imaging, lettering, vector, words
    from wozmod.fonts import menu, menusans
    from wozmod.fonts.menu_references import reference

    words.use(root)
    sources = build.x360_entries(root / "wo2-x360/linkdata_ens", [13])
    names = ["rounded.ability"] if ability_only else menu.STYLES
    axes = {name: menu._style(name)["axes"] for name in names}
    steps, contours, notches = {}, {}, {}
    groups = defaultdict(list)
    for name, axis in axes.items():
        glyphs = menusans.glyphs(axis)
        # Hash the emitted paths and bounds, independent of paint and positioning.
        digest = sha256(json.dumps(glyphs, sort_keys=True).encode()).hexdigest()
        groups[digest].append(name)
        if axis.construction == "round":
            steps[name] = join_step(*glyphs["e"])
            contours[name] = len(glyphs["e"][0])
            sy_1x = menu.STYLES[name]["cap"] / menusans.CAP
            notches[name] = {
                ch: n
                for ch, (paths, _) in glyphs.items()
                if (n := count_notches(paths, sy_1x)) > 0
            }
    rows, errors, noise, ambiguous = {}, {}, {}, []
    controls, placed_errors, aligned, aligned_controls, placements = {}, {}, {}, {}, {}
    for item in range(60, 78):
        key = f"4079.{item}"
        row = reference(key, 0)
        ref = row["original"]
        entry, member, texture = ref["ens"]
        if ref["donor"] != "wo2-x360":
            raise ValueError(key)
        donor = imaging.rgba(sources[entry][member].textures[texture]).crop(ref["crop"])
        text = words.resolved(row["pc_text"])
        style = menu.style_for("rounded.ability", role=row["role_variant"])
        label = menu.render(text, dict(style, scale=3))
        geom = vector.row_geometry(
            donor, lambda r, g, b, a: a / 255 * max(0, (max(r, g, b) - 100) / 140)
        )
        ratio = min(
            1, (geom[1] - geom[0]) * 3 / (label.info["ink"][2] - label.info["ink"][0])
        )
        layout = dict(
            style="rounded.ability",
            role=row["role_variant"],
            text=text,
            left=geom[0],
            baseline=geom[2],
            sampled_window=[0, 0, 112, 35],
        )
        # Supply the in-process candidate at the same seam as a pre-rendered layer.
        with patch.object(lettering, "header", return_value=(label, label.info)):
            placed = vector.native_menu_art(
                4079,
                item,
                layout,
                donor,
                {("wo2-x360", entry): sources[entry]},
                3,
                True,
            )
        native = placed.resize(donor.size, Image.Resampling.BOX)
        target, actual = fill(donor), fill(native)
        rows[key] = dict(
            ink=distance(target, actual),
            alpha=distance(premult(donor)[..., 3], premult(native)[..., 3]),
            rgba=distance(premult(donor), premult(native)),
        )
        shift = placement_shifts(target, actual, len(text))
        if shift is not None:
            placements[key] = shift
        # Reject touching letters instead of assigning the wrong donor box.
        placement = placed.info["native_layout"]["hires_placement"]
        baseline = placement["y"] + label.info["baseline"]
        cuts = spans(target)
        if len(cuts) != len(text):
            ambiguous.append(key)
            continue
        repeats = defaultdict(list)
        for j, (ch, (left, right)) in enumerate(zip(text, cuts, strict=True)):
            observed = shape(target[:, left:right])
            single = menu.render(ch, dict(style, scale=3))
            location = f"{key}/{j}"
            errors[location] = phase_errors(observed, single, ratio)
            donor_crop = donor.crop((int(left), 0, int(right), donor.height))
            controls[location] = sampling_control(donor_crop)
            aligned[location] = aligned_glyph(target[:, left:right], single, ratio)
            aligned_controls[location] = aligned_glyph(
                target[:, left:right],
                donor_crop.resize(
                    (3 * donor_crop.width, 3 * donor_crop.height),
                    Image.Resampling.NEAREST,
                ),
                1.0,
            )
            # The standalone and full label can have different top padding.
            origin = baseline - single.info["baseline"]
            placed_errors[location] = placed_phases(errors[location], origin)
            if not any(np.array_equal(observed, other) for _, other in repeats[ch]):
                for index, other in repeats[ch]:
                    noise[f"{key}/{index}/{j}"] = distance(observed, other)
                repeats[ch].append((j, observed))
    return dict(
        styles=len(axes),
        groups=list(groups.values()),
        contours=contours,
        notches=notches,
        axes=len(set(axes.values())),
        steps=steps,
        rows=rows,
        glyphs=errors,
        aligned=aligned,
        aligned_control=aligned_controls,
        placements=placements,
        donor_control=controls,
        placed_y=placed_errors,
        repeat_noise=noise,
        ambiguous=ambiguous,
    )


def search_pen(root):
    """Screen shared weights on 4079.60–71. Reserve 72–77 for reporting only."""
    from wozmod.fonts.menu_styles import STYLES

    style = STYLES["rounded.ability"]
    x, y = style["axes"]["pen"]
    trials = []
    # A tenth of a gain changes a 2.15–2.45 unit stem by roughly a quarter pixel here.
    for dx, dy in [(0, 0), (-0.1, 0), (0.1, 0), (0, -0.1), (0, 0.1)]:
        pen = (x + dx, y + dy)
        with patch.dict(style["axes"], pen=pen):
            result = measure(root, ability_only=True)
        if not trials:
            baseline = result
        delta = compare(baseline, result)
        trial = {"pen": pen}
        for name, items in (("fit", range(60, 72)), ("held_out", range(72, 78))):
            keys = {f"4079.{item}" for item in items}
            trial[name] = dict(
                shape=mean(
                    median(v)
                    for k, v in result["glyphs"].items()
                    if k.split("/")[0] in keys
                ),
                rgba=mean(result["rows"][k]["rgba"] for k in sorted(keys)),
                worse=[
                    k
                    for k, v in delta["glyphs"].items()
                    if k.split("/")[0] in keys and v == "worse across phases"
                ],
            )
        trials.append(trial)
    eligible = [
        t
        for t in trials
        if not t["fit"]["worse"] and t["fit"]["rgba"] <= trials[0]["fit"]["rgba"]
    ]
    best = min(eligible, key=lambda t: t["fit"]["shape"])
    return dict(trials=trials, shortlist=best["pen"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("donors", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--search-pen", action="store_true")
    args = parser.parse_args()
    report = measure(args.donors)
    if args.search_pen:
        report["pen_search"] = search_pen(args.donors)
    if args.baseline:
        old = json.loads(args.baseline.read_text(encoding="utf-8"))
        report["delta"] = compare(old, report)
    print(json.dumps(report, indent=2))
