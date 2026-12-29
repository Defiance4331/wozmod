"""From the main checkout with work/stock-install, work/install and the local
model-distortion research kit, run uv run --with scipy python tools/audit_grips.py.
Replays player True Musou openings and any additional close-up action. Times
are seconds within each action. Distances are in model units. A review flag
is a geometric observation, not a verdict on visibility or artistic intent.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from html import escape
from grip_review import GripReview, surrounds_shaft, world_pose
from PIL import Image, ImageDraw
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor

kit = Path("work/handbacks/model-distortion")
if not __debug__ or not (kit / "grip-special/special.py").exists():
    raise SystemExit(
        "Requires Python assertions and the local work/handbacks/model-distortion kit"
    )
sys.path[:0] = [
    str(kit / p)
    for p in ("grip-special", "grip-motion", "grip-revision", "mesh-fit", "rig-audit")
]
os.environ["OPENBLAS_NUM_THREADS"] = os.environ["OMP_NUM_THREADS"] = "1"
import numpy as np
from special import (
    Shot,
    apply,
    contacts,
    geometry,
    entry,
    model,
    channels,
    table,
    num,
    profile,
    equipped,
)
from plates import arm_model, arm_tri
from rigid_grip import coverage
from anchor import surface
from pathfit import tracks
from profile_grip import decode
from wozmod.art.musou import clip_data, RECIPES

index = {
    r[0]: r
    for r in json.loads((RECIPES / "index.json").read_text(encoding="utf-8")).values()
}
plans = {
    (r["slot"], r["tier"]): r
    for r in map(
        json.loads,
        (kit / "mesh-fit/dual.jsonl").read_text(encoding="utf-8").splitlines(),
    )
}
plans.update(
    {
        (r["slot"], r["tier"]): r
        for r in json.loads(
            (kit / "grip-revision/rebuilt.json").read_text(encoding="utf-8")
        )
    }
)
names = {
    int(r["Slot"]): r["Officer"]
    for r in csv.DictReader((kit / "visible/coverage.csv").open(encoding="utf-8-sig"))
}
special = {
    23: "released",
    36: "released",
    39: "shield and released weapon",
    47: "cards",
    75: "wrist blades",
    78: "floating",
    83: "guard",
    84: "gesture",
    85: "floating",
    88: "arm mounts",
    92: "armor",
    94: "sleeves",
    95: "gauntlet",
}
limit = 0.499


def club(k, tier):
    """Reproduce the position hash and displacement of runtime/musou_draw.h."""
    src = (Path(__file__).resolve().parents[1] / "runtime/club_fit.h").read_text(
        encoding="utf-8"
    )
    pieces = []
    changed = set()
    for v, f, _, _ in geometry(entry(0x793930 + 20 * k + 4)):
        v = v.astype("<f4")
        n = len(v)
        if f"GRIP_HASH_{n} " in src:
            code = 2166136261
            for word in v.view("<u4").flat:
                code = ((code ^ int(word)) * 16777619) & 0xFFFFFFFF
            assert f"GRIP_HASH_{n} {code}u" in src
            block = src.split(f"grip_edits_{n}[] = {{")[1].split("};")[0]
            edits = re.findall(r"\{(\d+), \{([^}]+)\}", block)
            assert edits
            for i, ds in edits:
                v[int(i)] += np.fromstring(ds, sep=",")
            changed.add(n)
        pieces.append(v[f])
    assert changed == ({178, 632} if tier == 2 else {665})
    return np.vstack(pieces)


def holds(sc, end):
    w = sc.w
    if (w, sc.t) == (33, 3) or w in (40, 42, 46):
        return {(40, 37): (0, end), (41, 37 if w == 33 else 39): (0, end)}
    if w == 65:
        return {(40, 37): (0, end), (41, 37): (27 / 60, end)}
    if w in tracks:
        return {
            (h, s): (a / 60, b / 60 if b is not None else end)
            for h, s, _, a, b, _ in tracks[w]
        }
    if w in (35, 39, 93):
        sockets = {35: [37, 39], 39: [39], 93: [37]}[w]
        return {(40 if s == 37 else 41, s): (0, end) for s in sockets}
    return {
        (int(h), s): (0.75 * end if w == 73 and int(h) == 41 else 0, end)
        for h, (s, k, _) in plans[w, sc.t]["hands"].items()
    }


def nearest(a, b):
    return contacts(a, b, np.zeros(len(a), np.int32), radius=0)[-5, 0]


def support(sc, h, s, z, tri, p, arm):
    if sc.w in (35, 39):
        d = nearest(arm_tri(arm, z), p)
        return max(d, nearest(tri, p)) if sc.w == 35 else d
    if sc.w == 93:
        return nearest(tri, p)
    tags = np.concatenate([tags[f] for _, f, _, tags in sc.hands[h]])
    if sc.w == 29:
        knuckles = sc.ids[h][1:]
        seat = (tags < 50).any(1) & np.isin(tags, knuckles).any(1)
        return max(
            nearest(tri[seat & np.isin(tags, pair).any(1)], p)
            for pair in np.split(knuckles, 2)
        )
    d = contacts(tri, p, sc.groups[h], radius=0)[-5:, 0]
    if sc.w == 73 and h == 41:
        return max(d[1:])
    return max(max(d), nearest(tri[(tags < 50).any(1)], p))


def render(path, hands, props, h):
    """Draw two orthogonal views centered on the hand at the peak sample."""
    img = Image.new("RGB", (640, 320), "#111d2b")
    meshes = [hands[h], *props.values()]
    tris = np.vstack(meshes) - hands[h].mean((0, 1))
    scale = 125 / max(abs(tris[: len(hands[h])]).flat)
    for i, axes in enumerate(((0, 1, 2), (2, 1, 0))):
        view = tris[:, :, axes] * scale
        tile = Image.new("RGB", (320, 320), "#111d2b")
        draw = ImageDraw.Draw(tile)
        for j in view[:, :, 2].mean(1).argsort():
            a, b, c = view[j]
            n = np.cross(b - a, c - a)
            color = (255, 185, 85) if j < len(hands[h]) else (85, 200, 255)
            shade = 0.42 + 0.58 * abs(n[2]) / max(np.linalg.norm(n), 1e-10)
            draw.polygon(
                [(160 + x, 160 - y) for x, y, z in view[j]],
                fill=tuple(int(v * shade) for v in color),
            )
        img.paste(tile, (320 * i, 0))
    img.save(path)


def action_scan(sc, bank, act, clip, rate, out):
    c = clip_data(bank, clip)
    tr = {j: channels(c, o) for j, o in table(c)[1].items()}
    end = num(c, 16, "f")
    expected = holds(sc, end)
    parts = (
        sc.parts
        if act == sc.action
        else {(s, k): model(sc.w, k, act) for s, k in sc.parts}
    )
    assert all(h in sc.groups and any(p == s for p, k in parts) for h, s in expected)
    assert expected or sc.w in special
    arms = {h: arm_model(sc, h) for h, s in expected if sc.w in (35, 39, 93)}
    review = GripReview(act, profile(sc.w)["cut"], end)
    peaks = review.full
    record = review.record
    previous = {}
    counts = {}

    def pose(t):
        return world_pose(sc.bs, sc.bend(decode(sc.w, sc.bs, tr, t)))

    def meshes(z, t):
        hands = {h: sc.hand(h, z) for h in sc.groups}
        props = {(s, k): apply(at(t), z[s]) for (s, k), at in parts.items()}

        return hands, props

    def frame(t, step):
        z = pose(t)
        hands, props = meshes(z, t)
        if not hands:
            assert (
                sc.w == 94
                and props
                and all(np.isfinite(p).all() and len(p) for p in props.values())
            )
        for h, tri in hands.items():
            hit = contacts(tri, tri, sc.groups[h], True, radius=0)
            if len(hit):
                record("self", -min(hit[:, 0]), t, h, 0)
            for (s, k), p in props.items():
                distance = nearest(tri, p)
                choice = plans[sc.w, sc.t]["hands"].get(str(h))
                selected = not choice or sc.w in tracks or k == choice[1]
                start, stop = expected.get((h, s), (1, 0))
                held = selected and start - 1e-8 <= t <= stop + 1e-8
                if distance < 0:
                    record("clip" if held else "other", -distance, t, h, s)
                if sc.w in special and (h, s) not in expected:
                    record("proximity", -distance, t, h, s)
                if held:
                    if sc.w != 39:
                        record("separation", max(0, distance), t, h, s)
                    counts[h, s] = counts.get((h, s), 0) + 1
                    gap = support(sc, h, s, z, tri, p, arms.get(h))
                    record("gap", gap, t, h, s)
                    local = z @ np.linalg.inv(z[s])
                    if step:
                        center = local[h, 3, :3]
                        history = previous.setdefault((h, s), [])
                        if history:
                            record(
                                "travel", np.linalg.norm(center - history[-1]), t, h, s
                            )
                        if len(history) >= 2:
                            record(
                                "jump",
                                np.linalg.norm(
                                    (center + history[-2]) / 2 - history[-1]
                                ),
                                t - interval,
                                h,
                                s,
                            )
                        history.append(center)
                    if sc.w == 29:
                        d = surface(z, h, s, parts[s, k](t))[1]
                        if not np.isfinite(d[:, 0]).all() or np.isfinite(d[:, 1]).any():
                            record("plate", 1, t, h, s)
                    if (
                        sc.w in (10, 13, 20, 32, 33, 37, 38, 40, 52, 56, 57, 59, 77, 90, 91)
                        or (sc.w, h) in ((42, 41), (46, 40), (65, 41))
                        or (sc.w, act, h) == (64, 216, 40)
                    ):
                        points = sc.hand(h, local).reshape(-1, 3)
                        if not surrounds_shaft(points, cross_handle=sc.w == 32) or (
                            sc.w == 13 and not surrounds_shaft(points, cross_handle=True)
                        ):
                            record("wrap", 1, t, h, s)
                    if sc.w == 93:
                        cov = coverage(sc.hand(h, local))
                        if cov[8] != 64 or (cov > 32).sum() < 12:
                            record("wrap", 1, t, h, s)
                    if sc.w in (35, 39, 93):
                        record("arm", -nearest(arm_tri(arms[h], z), p), t, h, s)

    if sc.w == 40 and act == 173:
        rate = max(rate, 3840)
    times = np.linspace(0, end, round(end * rate) + 1)
    interval = times[1]
    for t in times:
        frame(t, True)
    assert set(counts) == set(expected)

    def flags(peaks=peaks):
        return [
            k
            for k in (
                "separation",
                "gap",
                "wrap",
                "plate",
                "jump",
                "clip",
                "arm",
                "other",
                "self",
            )
            if k in peaks
            and peaks[k][0] > (limit if k in ("separation", "gap", "jump") else 0)
        ]

    extra = {
        peaks[k][1] + j / (rate * 8)
        for k in set(flags()).union({"gap"} if expected else set())
        for j in range(-7, 8)
        if j
    }
    if review.fixed_window:
        extra.update(np.linspace(27 / 60, 30 / 60, round(rate * 8 * 3 / 60) + 1))
    extra = {float(t) for t in extra if 0 < t < end} - set(times)
    for t in sorted(extra):
        frame(t, False)
    if "jump" in flags():
        _, t, h, s = peaks["jump"]
        centers = []
        for at in np.linspace(t - interval, t + interval, 17):
            z = pose(np.clip(at, 0, end))
            centers.append((z[h] @ np.linalg.inv(z[s]))[3, :3])
        residual = np.linalg.norm(np.diff(centers, n=2, axis=0), axis=1) / 2
        record(
            "refined_jump",
            max(residual),
            t + (int(residual.argmax()) - 7) * interval / 8,
            h,
            s,
        )
    image = ""
    if flags():
        _, t, h, _ = peaks[flags()[0]]
        image = f"{sc.w}-{sc.t}-{act}.png"
        render(out / image, *meshes(pose(t), t), h)
    focus_flags = flags(review.focus)
    focus_image = ""
    if focus_flags:
        first = focus_flags[0]
        focus_image = image
        if first != flags()[0] or review.focus[first] != peaks[first]:
            _, t, h, _ = review.focus[first]
            focus_image = f"{sc.w}-{sc.t}-{act}-review.png"
            render(out / focus_image, *meshes(pose(t), t), h)
    return dict(
        review_flags=focus_flags,
        review_image=focus_image,
        review_peaks=review.focus,
        image=image,
        action=act,
        clip=clip,
        samples=len(times) + len(extra),
        holds={f"{h}/{s}": v for (h, s), v in counts.items()},
        peaks=peaks,
        flags=flags(),
    )


def scan(task):
    w, t, rate, out = task
    sc = Shot(w, t)
    key = entry(0x7966B8 + 10 * w)
    path = Path(f"work/install/wozmod/entries/{key}.bin")
    bank = path.read_bytes() if path.exists() else sc.m.source[1]
    digest = hashlib.sha256(bank).hexdigest()
    if path.exists():
        manifest = json.loads(
            Path("work/install/wozmod/install.json").read_text(encoding="utf-8")
        )
        assert manifest["files"][f"wozmod/entries/{key}.bin"] == digest
    actions = dict.fromkeys((sc.action, profile(w)["cut"]))
    for act in actions:
        actions[act] = num(bank, num(bank, 16) + 16 + 36 * act + 2, "H")
    fitted = False
    if w in index:
        _, k, act, first, tiers = index[w]
        assert k == key and act == sc.action and path.exists()
        for tier, clip, parts in tiers:
            if tier == t:
                assert list(map(tuple, parts)) == equipped(w, t - 1)
                actions[act] = clip
                recipe = json.loads((RECIPES / f"{w:02}.json").read_text(encoding="utf-8"))
                if follow := recipe.get("follow"):
                    actions[follow["action"]] = clip + len(recipe["fits"])
                fitted = True
    if w == 93 and t in (2, 4):
        part = next(iter(sc.parts))
        prop = club(part[1], t)
        sc.parts[part] = lambda time: prop
    rows = [action_scan(sc, bank, a, c, rate, out) for a, c in actions.items()]
    return dict(
        slot=w,
        name=names[w],
        tier=t,
        fitted=fitted,
        kind=special.get(w, "held"),
        bank=key,
        sha256=digest,
        actions=rows,
    )


def report(rows, out, rate):
    """Export one CSV row per action and a visual review grouped by finding."""
    metrics = "separation gap jump refined_jump clip arm other self plate wrap travel proximity".split()
    cards = []
    windup = []
    total = 0
    with (out / "audit.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "slot",
                "name",
                "tier",
                "source",
                "kind",
                "action",
                "clip_id",
                "samples",
                "contacts",
                "flags",
                "peak_seconds",
                "hand",
                "socket",
                "image",
                *metrics,
                "bank_sha256",
                "review_flags",
                "review_image",
                "review_seconds",
            ]
        )
        for row in rows:
            for i, a in enumerate(row["actions"]):
                source = "follow-up" if i else "fitted" if row["fitted"] else "stock"
                total += a["samples"]
                flags = " ".join(a["flags"])
                peak = a["peaks"]
                first = a["flags"][0] if flags else None
                x, t, h, s = peak.get(first, [""] * 4)
                focus = a["review_flags"]
                shown = a["review_peaks"]
                writer.writerow(
                    [
                        row["slot"],
                        row["name"],
                        row["tier"],
                        source,
                        row["kind"],
                        a["action"],
                        a["clip"],
                        a["samples"],
                        " ".join(a["holds"]),
                        flags,
                        t,
                        h,
                        s,
                        a["image"],
                        *[peak.get(k, [""])[0] for k in metrics],
                        row["sha256"],
                        " ".join(focus),
                        a["review_image"],
                        shown[focus[0]][1] if focus else "",
                    ]
                )
                if flags:
                    image = a["image"]
                    listed = a["flags"]
                    if focus:
                        x, t, h, s = shown[focus[0]]
                        image, listed, peak, first = (
                            a["review_image"],
                            focus,
                            shown,
                            focus[0],
                        )
                    label = f"{escape(row['name'])} · T{row['tier']} · {source} {a['action']}"
                    values = " · ".join(f"{k} {peak[k][0]:.4f}" for k in listed)
                    (cards if focus else windup).append(
                        (
                            metrics.index(first),
                            -x,
                            f"""<article><b>{label}</b><p>{values}</p>
                    <img loading=lazy src="{image}" alt="{label}"><p>{first} peak at {t:.4f} s · hand {h} · socket {s}</p></article>""",
                        )
                    )
    (out / "contact-sheet.html").write_text(
        f"""<!doctype html><meta charset=utf-8><title>True Musou grip audit</title>
    <style>body{{background:#0b1420;color:#f1f6ff;font:16px system-ui;margin:4%}}main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,490px),1fr));gap:16px}}article{{background:#202e40;padding:16px}}img{{width:100%}}a{{color:#85dcff}}</style>
    <h1>True Musou grip audit</h1><p>{len(rows)} combinations · {total:,} samples · {rate} Hz with local refinement · <a href="audit.csv">All actions</a></p>
    <p>For action 199 close-ups on frames 27–30, the main review sets aside free-hand, secondary equipment and finger intersections confined to the windup. These can still appear during gameplay. Required grips and other action types retain full coverage. The CSV keeps full findings alongside review flags.</p>
    <p>Amber shows the hand and blue shows equipment. Each pair of views shows the first listed metric at its peak. Other peaks can occur at different times. Distances use model units.</p>
    <p>Separation measures the nearest surface of the entire hand. Gap measures the worst required contact. Jump measures wrist deviation from the midpoint of adjacent samples in weapon space. These flag above {limit}. Refined jump repeats the peak neighborhood at eight times the rate. Travel is descriptive.</p>
    <p>Clip and arm indicate intersections with held equipment. Other includes the free hand, releases and secondary props. Self indicates intersecting fingers. Plate and wrap check special grips. Blank cells indicate no recorded event or no applicable test. Special equipment without a held interval has no grip verdict.</p>
    <h2>{len(cards)} actions for review</h2><main>"""
        + "".join(card for _, _, card in sorted(cards))
        + f"</main><details><summary>{len(windup)} actions with windup findings only</summary><main>"
        + "".join(card for _, _, card in sorted(windup))
        + "</main></details>",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--rate", type=int, default=240)
    parser.add_argument("--out", type=Path, default=Path("work/handbacks/grip-audit"))
    parser.add_argument("slots", nargs="*", type=int)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.rate < 240 or any(w not in range(96) for w in args.slots):
        parser.error("Need rate >=240 and slots 0..95")
    tasks = [
        (w, t, args.rate, args.out)
        for w in sorted(set(args.slots or range(96)))
        for t in range(1, 5)
    ]
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = []
        for row in pool.map(scan, tasks):
            rows.append(row)
            print(
                row["slot"],
                row["tier"],
                [r["review_flags"] for r in row["actions"]],
                flush=True,
            )
            (args.out / f"{row['slot']}-{row['tier']}.json").write_text(
                json.dumps(row), encoding="utf-8"
            )
    report(rows, args.out, args.rate)
