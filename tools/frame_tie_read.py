#!/usr/bin/env python3
"""The reading pass over the frame-tie census: packets for readers, and their verdicts into the ledger.

The oracle (tools/frame_tie_oracle.py) marks an instruction `per-tick` when it ran more often a 60 Hz period at 240
than at 60. Whether that is a bug takes reading: this tool hands readers one packet per batch of functions and
merges what they write. The recipe readers follow is data/frame_tie/reading.md.

    uv run python tools/frame_tie_read.py rows OUT.json... [--current OUT.json...] --out ROWS.tsv  # rows to judge
    uv run python tools/frame_tie_read.py rows --unexercised --out ROWS.tsv     # or the candidates that never ran
    uv run python tools/frame_tie_read.py packets --rows ROWS.tsv [--only FILE] [--chars N] [--prefix b]
    uv run python tools/frame_tie_read.py sites 0x467A60 ...   # the catalogue sites in or around a function
    uv run python tools/frame_tie_read.py callers 0x45F3B0     # who calls it, and which calls a site covers
    uv run python tools/frame_tie_read.py merge OUT.tsv ...    # check readers' rows; --write puts them in the ledger
    uv run python tools/frame_tie_read.py ledger TABLE.tsv     # a settled table (VA, verdict, note) into the ledger

A catalogue site listed in work/frame-tie-reading/hidden.txt (one VA a line) is left out of `packets`, `sites` and
`callers`: a known fix hidden this way is a canary, a bug readers must find again without being told.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checkout  # noqa: E402
import frame_tie  # noqa: E402
import frame_tie_oracle  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
WORK = REPO / "work" / "frame-tie-reading"
HIDDEN = WORK / "hidden.txt"
READ = frame_tie.READ
TOUCHES = ("gameplay", "ui", "none")
RMW = {"add", "sub", "adc", "sbb", "inc", "dec", "xor", "or", "and", "neg", "not", "shl", "shr", "sar", "xadd",
       "fadd", "fsub", "imul"}


def main_checkout() -> Path:
    return Path(checkout.inputs()["WOZMOD_GHIDRA"]).parents[1]


# ---- the catalogue, as text: each site with the comment block above its group

@dataclass
class Entry:
    va: int
    size: int
    kind: str
    when: str
    what: str
    code: str
    comment: str
    file: str
    group: int


def catalogue(hidden: set[int]) -> list[Entry]:
    entries, group = [], 0
    for path in sorted((REPO / "data" / "true_rate").glob("*.toml")):
        text = path.read_text(encoding="utf-8")
        comment: list[str] = []
        above, in_comment = [], False
        for line in text.splitlines():
            if line.startswith("#"):
                if not in_comment:
                    comment, in_comment = [], True
                    group += 1
                comment.append(line)
                continue
            in_comment = False
            if line.startswith("[[site]]"):
                above.append((group, "\n".join(comment)))
        tables = tomllib.loads(text).get("site", [])
        assert len(tables) == len(above), path
        for t, (grp, note) in zip(tables, above, strict=True):
            entries.append(Entry(t["va"], len(bytes.fromhex(t["stock"].replace(" ", ""))), t["kind"],
                                 t.get("when", "tick60") if t["kind"] == "gate" else "", " ".join(t["what"].split()),
                                 t.get("code", ""), note, path.name, grp))
    spoiled = {e.group for e in entries if e.va in hidden}
    return [Entry(e.va, e.size, e.kind, e.when, e.what, e.code, "" if e.group in spoiled else e.comment, e.file,
                  e.group) for e in entries if e.va not in hidden]


def hidden_sites() -> set[int]:
    if not HIDDEN.exists():
        return set()
    return {int(x.split()[0], 16) for x in HIDDEN.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")}


# ---- Ghidra's graph and decompile

@dataclass
class Graph:
    starts: list[int] = field(default_factory=list)
    ends: dict[int, int] = field(default_factory=dict)
    calls: dict[int, list[tuple[int, int]]] = field(default_factory=lambda: collections.defaultdict(list))
    callers: dict[int, list[tuple[int, int]]] = field(default_factory=lambda: collections.defaultdict(list))

    def owner(self, va: int) -> int | None:
        import bisect
        i = bisect.bisect_right(self.starts, va) - 1
        if i >= 0 and va <= self.ends[self.starts[i]]:
            return self.starts[i]
        return None


def graph() -> Graph:
    g = Graph()
    fn = None
    for line in (main_checkout() / "work/ghidra/graph.txt").read_text(encoding="ascii").splitlines():
        p = line.split()
        if p[0] == "F":
            fn = int(p[1], 16)
            g.starts.append(fn)
            g.ends[fn] = int(p[2], 16)
        elif p[0] in ("C", "J") and fn is not None:
            site, target = int(p[1], 16), int(p[2], 16)
            g.calls[fn].append((site, target))
            g.callers[target].append((fn, site))
    g.starts.sort()
    return g


def decomp() -> dict[int, str]:
    out: dict[int, list[str]] = {}
    cur = None
    with open(main_checkout() / "work/ghidra/decomp.c", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("//==== "):
                cur = out.setdefault(int(line.split()[1], 16), [])
            if cur is not None:
                cur.append(line)
    return {k: "".join(v) for k, v in out.items()}


def names() -> dict[int, tuple[str, str]]:
    """The function index (start -> name, purpose): the names.tsv that WOZMOD_FUNCTION_INDEX names, if any."""
    found = checkout.inputs().get("WOZMOD_FUNCTION_INDEX")
    out = {}
    if found and Path(found).is_file():
        for r in csv.DictReader(Path(found).open(encoding="utf-8"), delimiter="\t"):
            if r["name"]:
                out[int(r["start"], 16)] = (r["name"], r["purpose"])
    return out


def label(fn: int, nm: dict[int, tuple[str, str]]) -> str:
    return f"{fn:#x}" + (f" {nm[fn][0]}" if fn in nm else "")


# ---- what the catalogue says about a function

# The main loop's scene records (frame_tie.Roots): 9 dwords a scene, its number and then the record's entries. The
# true rate is on only in the passes of scenes 2 and 6; the main loop (0x4014F0) itself runs in every scene.
SCENE_TABLE, SCENES, MAIN_LOOP = 0x6CE0C8, 10, 0x4014F0
RATE_SCENES = {2: "battle", 6: "event"}


def scene_reach(g: Graph) -> dict[int, set[str]]:
    """Function -> the scenes whose record reaches it by direct calls and jumps ('loop' for the main loop's own)."""
    image = frame_tie.Image.load(frame_tie.inputs()[0])
    roots = {str(k): [w for i in range(1, 9) if (w := image.dword(SCENE_TABLE + 4 * (9 * k + i)))]
             for k in range(SCENES)}
    roots["loop"] = [t for _, t in g.calls.get(MAIN_LOOP, [])]
    out: dict[int, set[str]] = collections.defaultdict(set)
    for scene, todo in roots.items():
        seen: set[int] = set()
        while todo:
            f = todo.pop()
            if f not in seen:
                seen.add(f)
                todo += [t for _, t in g.calls.get(f, [])]
        for f in seen:
            out[f].add(scene)
    return out


def scene_line(fn: int, reach: dict[int, set[str]]) -> str:
    got = reach.get(fn, set())
    if not got:
        return ("scenes whose record reaches it by direct calls alone: none (its way in passes an indirect call: a "
                "vtable or function pointer; `disasm.py refs` finds what holds an address)")
    names = [f"{k} ({RATE_SCENES[int(k)]}, true rate on)" if k.isdigit() and int(k) in RATE_SCENES
             else "the main loop (every scene)" if k == "loop" else k for k in sorted(got, key=lambda k: (len(k), k))]
    return "scenes whose record reaches it by direct calls alone: " + ", ".join(names)


def site_lines(fn: int, g: Graph, cat: list[Entry], nm, comments: bool = True) -> list[str]:
    lines = []
    import bisect
    nxt = bisect.bisect_right(g.starts, fn)
    lo, hi = fn, g.ends.get(fn, (g.starts[nxt] - 1) if nxt < len(g.starts) else fn + 0x1000)
    seen = set()
    for e in cat:
        if lo <= e.va <= hi:
            if comments and e.comment and e.group not in seen:
                seen.add(e.group)
                lines.append(e.comment)
            lines.append(f"  site {e.va:#x} {e.kind}{' when=' + e.when if e.when else ''} ({e.file}): {e.what}")
    for e in cat:
        if not (lo <= e.va <= hi) and re.search(rf"\{{(call|jmp):{fn:x}\}}", e.code, re.I):
            lines.append(f"  site {e.va:#x} {e.kind}{' when=' + e.when if e.when else ''} in {label(g.owner(e.va) or 0, nm)} "
                         f"calls this function from its replacement code: {e.what}")
    return lines


def caller_lines(fn: int, g: Graph, cat: list[Entry], nm, limit: int = 10) -> list[str]:
    cs = sorted(set(g.callers.get(fn, [])), key=lambda c: c[1])
    lines = [f"  {len(cs)} direct call sites (indirect calls through tables are not in the graph)"]
    for caller, site in cs[:limit]:
        cover = [e for e in cat if e.va <= site < e.va + e.size]
        note = f" [inside site {cover[0].va:#x} {cover[0].kind}{' when=' + cover[0].when if cover[0].when else ''}]" if cover else ""
        lines.append(f"  from {label(caller, nm)} at {site:#x}{note}")
    if len(cs) > limit:
        lines.append(f"  ... and {len(cs) - limit} more: `callers {fn:#x}` lists all")
    return lines


# ---- packets

ROW_COLUMNS = ("va", "function", "name", "instruction", "runs_60", "runs_240", "ratio", "band", "writes_stack",
               "writes_other", "last_address", "scenarios")


NEVER = "never ran"


def band(t: dict) -> str:
    """How far the oracle's counts go: the packet orders functions by it (strong ratios first)."""
    r60 = t["h60"] / t["p60"] if t["p60"] else 0.0
    rhi = t["h_hi"] / t["p_hi"] if t["p_hi"] else 0.0
    if not t["h_hi"]:
        return "ran at 60 only"
    if not t["h60"]:
        return "ran at 240 only"
    ratio = rhi / r60
    return "ratio >= 3" if ratio >= 3 else "ratio 2-3" if ratio >= 2 else "ratio < 2, too few runs to settle"


def row_table(keys: list[str], cands: dict[int, frame_tie.Candidate], total: dict[int, dict],
              nm: dict[int, tuple[str, str]]) -> list[dict]:
    """The packets' input rows for ledger keys still to judge (frame_tie.to_judge), from the records' counts."""
    out = []
    for key in keys:
        va = int(key, 16)
        c, t = cands[va], total[va]
        r60 = t["h60"] / t["p60"] if t["p60"] else 0.0
        rhi = t["h_hi"] / t["p_hi"] if t["p_hi"] else 0.0
        out.append({"va": f"{va:#x}", "function": f"{c.fn:#x}", "name": nm.get(c.fn, ("", ""))[0],
                    "instruction": c.text, "runs_60": f"{r60:.2f}", "runs_240": f"{rhi:.2f}",
                    "ratio": f"{rhi / r60:.2f}" if r60 else "0.00", "band": band(t), "writes_stack": str(t["stack"]),
                    "writes_other": str(t["heap"]), "last_address": f"{t.get('last', 0):#x}",
                    "scenarios": ",".join(sorted(t["labels"]))})
    return out


def rows(args) -> int:
    cands = {c.va: c for c in frame_tie.load_census(frame_tie.CACHE).candidates}
    ledger_rows = frame_tie.read_ledger()
    if args.unexercised:
        # candidates no record ran, a reading's next work: no counts to show, so the reader reads how the code is reached
        nm = names()
        table = [{"va": f"{c.va:#x}", "function": f"{c.fn:#x}", "name": nm.get(c.fn, ("", ""))[0],
                  "instruction": c.text, "band": NEVER, **dict.fromkeys(ROW_COLUMNS[4:7] + ROW_COLUMNS[8:], "")}
                 for c in cands.values() if c.klass == "open"
                 and (r := frame_tie.verdict(c, ledger_rows)) and r.verdict == "unexercised"]
    else:
        keys = [k for k in frame_tie.to_judge(ledger_rows) if not k.startswith("fn:")]
        table = row_table(keys, cands, frame_tie_oracle.totals(args.records, args.current), names())
    with args.out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ROW_COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(table)
    print(f"{len(table)} rows to judge in {len({r['function'] for r in table})} functions: "
          f"{dict(collections.Counter(r['band'] for r in table))}")
    return 0


def load_rows(path: Path) -> dict[int, list[dict]]:
    fns = collections.defaultdict(list)
    for r in csv.DictReader(path.open(encoding="utf-8"), delimiter="\t"):
        fns[int(r["function"], 16)].append(r)
    return fns


def tier(rows: list[dict]) -> int:
    best = 3
    for r in rows:
        strong = r["band"] == "ratio >= 3"
        if strong and r["instruction"].split()[0] in RMW and r["writes_other"] != "0":
            return 0
        best = min(best, 1 if strong else 2 if r["band"] == "ratio 2-3" else 3)
    return best


def function_packet(fn: int, rows: list[dict], g: Graph, dc: dict[int, str], cat: list[Entry], nm, bare: bool,
                    reach: dict[int, set[str]] | None = None) -> str:
    out = [f"\n######## FUNCTION {fn:#x}" + (f"  {nm[fn][0]}" if fn in nm else "")]
    if fn in nm and not bare:
        out.append(f"index: {nm[fn][1]}")
    if all(r["band"] == NEVER for r in rows):
        out.append("candidates (va | instruction), none of which ran in any recorded battle:")
        out += [f"  {r['va']} | {r['instruction']}" for r in rows]
    else:
        out.append("candidates (va | instruction | runs a period at 60 | at 240 | ratio | last address written | "
                   "scenarios it ran in):")
        for r in rows:
            out.append(f"  {r['va']} | {r['instruction']} | {r['runs_60']} | {r['runs_240']} | {r['ratio']} | "
                       f"{r['last_address']} | {r['scenarios'].count(',') + 1}")
    sl = site_lines(fn, g, cat, nm)
    out.append("catalogue sites in this function:" if sl else "catalogue sites in this function: none")
    out += sl
    out.append("callers:")
    out += caller_lines(fn, g, cat, nm)
    if reach is not None:
        out.append(scene_line(fn, reach))
    if fn in dc:
        out.append("decompile:")
        out.append(dc[fn].rstrip())
    else:
        hi = max(int(r["va"], 16) for r in rows) + 0x40
        nxt = [s for s in g.starts if s > fn]
        if nxt:
            hi = min(hi, nxt[0])
        text = subprocess.run([sys.executable, str(REPO / "tools/disasm.py"), "range", f"{fn:#x}", f"{hi:#x}"],
                              capture_output=True, encoding="utf-8", check=True).stdout
        out.append("no decompile (code outside Ghidra's functions); disassembly:")
        out.append(text.rstrip())
    return "\n".join(out) + "\n"


def packets(args) -> int:
    fns = load_rows(args.rows)
    if args.only:
        keep = {int(x.split()[0], 16) for x in args.only.read_text(encoding="utf-8").split("\n") if x.strip()}
        fns = {f: r for f, r in fns.items() if f in keep}
    for f in args.skip:
        fns.pop(f, None)
    extra = load_rows(args.plant) if args.plant else {}
    g, dc, nm = graph(), decomp(), names()
    cat = catalogue(hidden_sites())
    reach = scene_reach(g)
    if args.append_to:
        # planted functions only, added to packets that exist: FUNCTION=PACKET pairs
        where = dict(x.split("=") for x in args.append_to)
        with (WORK / "manifest.tsv").open("a", encoding="utf-8") as m:
            for f, rows in extra.items():
                name = where[f"{f:#x}"]
                with (WORK / "packets" / f"{name}.txt").open("a", encoding="utf-8") as out:
                    out.write(function_packet(f, rows, g, dc, cat, nm, True, reach))
                m.write("".join(f"{name}\t{f:#x}\t{r['va']}\theld\n" for r in rows))
                print(f"planted {f:#x} in {name}")
        return 0
    order = sorted(fns, key=lambda f: (tier(fns[f]), f)) if not args.by_address else sorted(fns)
    texts = {f: function_packet(f, fns[f], g, dc, cat, nm, False, reach) for f in order}
    planted = {f: function_packet(f, extra[f], g, dc, cat, nm, True, reach) for f in extra}
    batches: list[list[int]] = [[]]
    size = 0
    for f in order:
        n = len(texts[f])
        if batches[-1] and (size + n > args.chars or len(batches[-1]) >= args.count):
            batches.append([])
            size = 0
        batches[-1].append(f)
        size += n
    plant = sorted(planted)
    if plant:
        # spread the planted functions over the first batches, in address order with the rest
        for i, f in enumerate(plant):
            batches[i % len(batches)].append(f)
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "packets").mkdir(exist_ok=True)
    manifest = []
    for i, batch in enumerate(batches, args.start):
        name = f"{args.prefix}{i:03d}"
        batch = sorted(batch)
        body = "".join(planted.get(f) or texts[f] for f in batch)
        (WORK / "packets" / f"{name}.txt").write_text(
            f"PACKET {name}: {len(batch)} functions, {sum(len((extra if f in planted else fns)[f]) for f in batch)} candidates\n" + body,
            encoding="utf-8")
        for f in batch:
            for r in (extra if f in planted else fns)[f]:
                manifest.append(f"{name}\t{f:#x}\t{r['va']}\t{'held' if f in planted else 'real'}")
        print(f"{name}: {len(batch)} functions, {len(body)} chars" + (f", planted {[hex(f) for f in batch if f in planted]}" if any(f in planted for f in batch) else ""))
    with (WORK / "manifest.tsv").open("a", encoding="utf-8") as f:
        f.write("\n".join(manifest) + "\n")
    return 0


def sites(args) -> int:
    g, nm = graph(), names()
    cat = catalogue(hidden_sites())
    for a in args.fn:
        fn = g.owner(a) or a
        print(f"== {label(fn, nm)}")
        print("\n".join(site_lines(fn, g, cat, nm)) or "  no catalogue site in it or calling it")
    return 0


def callers(args) -> int:
    g, nm = graph(), names()
    cat = catalogue(hidden_sites())
    fn = g.owner(args.fn) or args.fn
    print(f"== {label(fn, nm)}")
    print("\n".join(caller_lines(fn, g, cat, nm, limit=10 ** 6)))
    return 0


# ---- merge: readers' rows (key, verdict, touches, reason, evidence) into the ledger

def read_out(path: Path) -> list[list[str]]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line.startswith("key\t"):
            continue
        p = [x.strip() for x in line.split("\t")]
        if len(p) != 5:
            raise ValueError(f"{path}:{n}: a row has 5 tab-separated columns, this has {len(p)}")
        if not re.fullmatch(r"(fn:)?0x[0-9a-f]+", p[0]):
            raise ValueError(f"{path}:{n}: key {p[0]!r}")
        if p[1] not in READ + ("unsure",):
            raise ValueError(f"{path}:{n}: verdict {p[1]!r}")
        if p[2] not in TOUCHES:
            raise ValueError(f"{path}:{n}: touches {p[2]!r}")
        if not p[3] or not p[4]:
            raise ValueError(f"{path}:{n}: a row needs a reason and evidence")
        rows.append(p)
    return rows


def resolve(batch: str, rows: list[list[str]], manifest: list[list[str]]) -> tuple[dict[str, list[str]], list[str]]:
    """Each candidate VA of the batch -> its row (a VA row wins over its function's fn: row), and the complaints."""
    mine = [m for m in manifest if m[0] == batch]
    by_fn = collections.defaultdict(list)
    for _, fn, va, _ in mine:
        by_fn[fn].append(va)
    out, bad = {}, []
    vas = {m[2] for m in mine}
    for p in rows:
        if p[0].startswith("fn:"):
            if p[0][3:] not in by_fn:
                bad.append(f"{batch}: {p[0]} is not a function of this packet")
            for va in by_fn.get(p[0][3:], []):
                out.setdefault(va, p)
    for p in rows:
        if not p[0].startswith("fn:"):
            if p[0] not in vas:
                bad.append(f"{batch}: {p[0]} is not a candidate of this packet")
            else:
                out[p[0]] = p
    bad += [f"{batch}: no verdict for {va}" for va in sorted(vas - set(out))]
    return out, bad


def write_ledger(final: dict[str, tuple[str, str]], candidates: list[frame_tie.Candidate]) -> None:
    """Put reading verdicts (VA -> verdict, note) on the ledger's per-tick and unexercised rows; the oracle's evidence
    stays. The candidates a fn: row covers keep that one row when the reading gave them all the same verdict and
    note, and otherwise take rows of their own (the fn: row then covers those the reading left out)."""
    rows = frame_tie.read_ledger()
    covers: dict[str, list[str]] = collections.defaultdict(list)
    for c in candidates:
        if c.klass == "open" and f"{c.va:#x}" not in rows:
            covers[f"fn:{c.fn:#x}"].append(f"{c.va:#x}")
    lines = frame_tie.LEDGER.read_text(encoding="utf-8").splitlines()
    done = 0

    def checked(key: str, now: str) -> tuple[str, str]:
        if now not in READ + ("per-tick", "unexercised"):
            raise ValueError(f"{key} is {now} in the ledger, not a per-tick or unexercised row")
        verdict, note = final[key]
        if verdict not in READ + ("per-tick",) or "\t" in note:
            raise ValueError(f"{key}: verdict {verdict!r} or a tab in its note")
        return verdict, note

    out = []
    for line in lines:
        p = line.split("\t")
        if len(p) != 4 or p[0].startswith("#") or p[0] == "key":
            out.append(line)
        elif p[0] in final:
            verdict, note = checked(p[0], p[1])
            out.append("\t".join([p[0], verdict, p[2], note]))
            done += 1
        elif p[0].startswith("fn:") and (vas := [va for va in covers[p[0]] if va in final]):
            got = {va: checked(va, p[1]) for va in vas}
            if len(vas) == len(covers[p[0]]) and len(set(got.values())) == 1:
                verdict, note = next(iter(got.values()))
                out.append("\t".join([p[0], verdict, p[2], note]))
            else:
                out += [f"{va}\t{v}\t{NEVER if p[1] == 'unexercised' else p[2]}\t{n}" for va, (v, n) in got.items()]
                left = len(covers[p[0]]) - len(vas)
                if left:
                    out.append("\t".join([p[0], p[1], f"{left} candidates never ran" if p[1] == "unexercised"
                                           else p[2], p[3]]))
            done += len(vas)
        else:
            out.append(line)
    frame_tie.LEDGER.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {done} of {len(final)} rows to {frame_tie.LEDGER}")


def ledger(args) -> int:
    """A settled table (key, verdict, note; VA keys) into the ledger."""
    final = {}
    for n, line in enumerate(args.table.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip() and not line.startswith("#"):
            p = line.split("\t")
            if len(p) != 3:
                raise ValueError(f"{args.table}:{n}: a row has 3 tab-separated columns")
            final[p[0]] = (p[1], p[2])
    write_ledger(final, frame_tie.load_census(frame_tie.CACHE).candidates)
    return 0


def merge(args) -> int:
    manifest = [line.split("\t") for line in (WORK / "manifest.tsv").read_text(encoding="utf-8").splitlines() if line]
    kind = {(m[0], m[2]): m[3] for m in manifest}
    final: dict[str, list[str]] = {}
    bad_all = []
    for path in args.out:
        batch = path.stem
        got, bad = resolve(batch, read_out(path), manifest)
        bad_all += bad
        for va, p in got.items():
            if kind[(batch, va)] == "held" and args.write:
                continue
            if va in final and final[va][1] != p[1]:
                bad_all.append(f"{va}: {final[va][1]} and {p[1]} ({batch})")
            final[va] = p
    for b in bad_all:
        print(b)
    counts = collections.Counter(p[1] for p in final.values())
    for v, n in sorted(counts.items()):
        print(f"{v:18} {n}")
    if bad_all:
        return 1
    if args.write:
        write_ledger({va: (p[1], f"{p[3]} [{p[4]}]") for va, p in final.items() if p[1] != "unsure"},
                     frame_tie.load_census(frame_tie.CACHE).candidates)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    hexa = lambda v: int(v, 16)  # noqa: E731
    p = sub.add_parser("packets")
    p.add_argument("--rows", type=Path, default=None, help="the per-tick table (default: the census hand-back's)")
    p.add_argument("--only", type=Path, help="a file of function addresses: packets for these only")
    p.add_argument("--plant", type=Path, help="a table like --rows of planted candidates (canaries)")
    p.add_argument("--skip", type=hexa, nargs="*", default=[], help="functions to leave out")
    p.add_argument("--append-to", nargs="*", help="with --plant: FUNCTION=PACKET, add each planted function to a packet")
    p.add_argument("--chars", type=int, default=60000)
    p.add_argument("--count", type=int, default=30)
    p.add_argument("--prefix", default="b")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--by-address", action="store_true")
    r = sub.add_parser("rows")
    r.add_argument("records", nargs="*")
    r.add_argument("--current", nargs="*", default=[], help="records played on the runtime as it stands")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--unexercised", action="store_true", help="the candidates no record ran, in place of per-tick rows")
    s = sub.add_parser("sites")
    s.add_argument("fn", type=hexa, nargs="+")
    c = sub.add_parser("callers")
    c.add_argument("fn", type=hexa)
    m = sub.add_parser("merge")
    m.add_argument("out", type=Path, nargs="+")
    m.add_argument("--write", action="store_true")
    led = sub.add_parser("ledger")
    led.add_argument("table", type=Path)
    args = ap.parse_args(argv)
    if args.command == "ledger":
        return ledger(args)
    if args.command == "packets":
        if args.rows is None:
            args.rows = main_checkout() / "work/handbacks/frame-tie-census-per-tick.tsv"
        return packets(args)
    return {"sites": sites, "callers": callers, "merge": merge, "rows": rows}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
