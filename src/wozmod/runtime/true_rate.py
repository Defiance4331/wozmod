"""The true frame rate catalogue: data/true_rate/ checked against the stock executable and packed for the runtime.

Each site names an instruction in OROCHI_Z.exe by VA and its stock bytes, says why it steps once per tick, and how
the runtime makes it step by real time (runtime/true_rate.h): an operand pointed at a transformed copy of its
constant, a patch run in a thunk, or a gate that runs the stock bytes only on ticks that complete a 60 Hz period.
Replacement code is written as Intel-syntax assembly with symbols: {step} (f32 60/N), {step_d} (f64 60/N), {tick60}
(u32, 1 on a 60 Hz tick), {n}, {once} (u32) and {nf} (f32) for the call's window, [{character}] (call:
tr_character(float lod), which sets that window for a character's update), {rate} (u32 N), {frame60} (u32, 1 on a
pass whose real time completes a 60 Hz period, or a stand-in that takes one of its further periods), {lod} (f32, the
character call's far factor 1 or 6), [{frame}] (call: tr_frame_step(), a frame the catch-up skipped), {limit} (u32,
the present limiter's passes a second), {frame_dt} (f32, the seconds the ticks since the last present cover: what a
step taken once a drawn frame advances by), [{touch}] (call: tr_touch_at(slot, object index), the stage-object
contact window's test and record), [{touch_reset}] (call: its clear), {touch_clock} (u32, its clock), [{press_keep}]
(call: tr_press_keep_at(), a pass that ran no tick keeps its press edges), {press_due} (u32 a player, the press edges
the running tick takes besides its refresh's), {slot:NAME} (a transformed constant) and {call:VA} / {jmp:VA} (a branch
out)."""

from __future__ import annotations

import re
import shutil
import struct
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from wozmod import resources
from wozmod.formats import pe

CATALOGUE = "data/true_rate"
ASSEMBLER = "i686-w64-mingw32-as"
KINDS = ("operand", "patch", "gate")
CLASSES = ("a", "b", "c", "d", "e")
TRANSFORMS = {"scale": 1, "pow": 2, "ease": 3, "inverse": 4, "decay_sum": 5}
SYMBOLS = {"step": 0, "tick60": 1, "step_d": 2, "n": 3, "once": 4, "nf": 5, "character": 6, "rate": 7,
           "frame60": 8, "lod": 9, "frame": 10, "limit": 11, "frame_dt": 12, "touch": 13, "touch_reset": 14,
           "touch_clock": 15, "press_keep": 16, "press_due": 17}
FIRST_SLOT = 18
TR_END, TR_BYTES, TR_ABS, TR_REL = 0, 1, 2, 3
SENTINEL = 0x7E5A0000


class CatalogueError(ValueError):
    """A catalogue entry that does not match the stock executable or the format."""


@dataclass(frozen=True)
class Site:
    """``operand`` (the offset of the constant's address in the instruction), ``type``, ``transform`` and ``slot`` (a
    [[slot]] by name, instead of its own) are for operands. ``code`` replaces the stock bytes of a patch or gate (a
    gate's default: the stock bytes); ``alt`` runs on a gate's other ticks. ``when`` a gate runs: tick60, a tick's
    step; once, a step inside a character's update; frame60, a stock frame's step (1/60 s of real time). ``every_rate``:
    in place at 60 too, for a step the stock game takes wrong at 60 as well."""
    va: int
    stock: bytes
    kind: str
    klass: str
    what: str
    operand: int = 0
    type: str = "f32"
    transform: str = "scale"
    slot: str = ""
    code: str = ""
    alt: str = ""
    when: str = "tick60"
    every_rate: bool = False


@dataclass
class Packed:
    """``slots``: (stock constant's VA, whether it is f64, transform)."""
    sites: list[tuple] = field(default_factory=list)
    slots: list[tuple[int, int, int]] = field(default_factory=list)
    pool: bytearray = field(default_factory=bytearray)


@dataclass(frozen=True)
class Slot:
    """A stock constant transformed for the rate, named for code: {slot:NAME}."""
    name: str
    source: int
    type: str = "f32"
    transform: str = "scale"
    what: str = ""


def _tables(path: Path) -> list[dict]:
    files = sorted(path.glob("*.toml")) if path.is_dir() else [path]
    return [tomllib.loads(f.read_text(encoding="utf-8")) for f in files]


def load_slots(path: Path | None = None) -> list[Slot]:
    slots = [Slot(**entry) for raw in _tables(path or resources.root() / CATALOGUE) for entry in raw.get("slot", [])]
    if len({s.name for s in slots}) != len(slots):
        raise CatalogueError("two slots share a name")
    for s in slots:
        if s.type not in ("f32", "f64") or s.transform not in TRANSFORMS:
            raise CatalogueError(f"slot {s.name}: type or transform unknown")
    return slots


def load(path: Path | None = None) -> list[Site]:
    sites = []
    for entry in (entry for raw in _tables(path or resources.root() / CATALOGUE) for entry in raw.get("site", [])):
        entry = dict(entry)
        stock = bytes.fromhex(entry.pop("stock").replace(" ", ""))
        klass = entry.pop("class")
        site = Site(stock=stock, klass=klass, **entry)
        if site.kind not in KINDS or site.klass not in CLASSES:
            raise CatalogueError(f"{site.va:#x}: kind {site.kind!r} or class {site.klass!r} unknown")
        if site.kind == "operand" and (site.type not in ("f32", "f64") or site.transform not in TRANSFORMS):
            raise CatalogueError(f"{site.va:#x}: operand type or transform unknown")
        if len(stock) > 1024:
            raise CatalogueError(f"{site.va:#x}: a span is at most 1024 bytes")
        if site.kind != "operand" and len(stock) < 5:
            raise CatalogueError(f"{site.va:#x}: a patch or gate needs at least 5 stock bytes for its jump")
        if site.when not in ("tick60", "once", "frame60"):
            raise CatalogueError(f"{site.va:#x}: a gate runs on tick60, once or frame60")
        if site.kind == "patch" and not site.code:
            raise CatalogueError(f"{site.va:#x}: a patch needs code")
        sites.append(site)
    return sorted(sites, key=lambda s: s.va)


def check(exe: bytes, sites: list[Site]) -> None:
    layout = pe.layout(exe)
    end = 0
    for s in sites:
        at = pe.file_offset(layout, s.va)
        if exe[at:at + len(s.stock)] != s.stock:
            raise CatalogueError(f"stock executable lacks the bytes at {s.va:#x}")
        if s.va < end:
            raise CatalogueError(f"sites overlap at {s.va:#x}")
        end = s.va + len(s.stock)
        if s.kind == "operand" and s.operand + 4 > len(s.stock):
            raise CatalogueError(f"{s.va:#x}: operand offset past the instruction")


_LOCAL_LABEL = re.compile(r"(?m)^\s*([A-Za-z_.$][A-Za-z0-9_.$]*):")


def _scope_labels(text: str, index: int) -> str:
    body = text.replace(";", "\n")
    for label in dict.fromkeys(_LOCAL_LABEL.findall(body)):
        body = re.sub(rf"(?<![A-Za-z0-9_.$]){re.escape(label)}(?![A-Za-z0-9_.$])", f"_s{index}_{label}", body)
    return body


def assemble_many(snippets: list[str]) -> list[bytes]:
    """Assemble multiple Intel-syntax snippets in one GNU as invocation, returning exact bytes per snippet."""
    if not snippets:
        return []
    if shutil.which(ASSEMBLER) is None:
        raise FileNotFoundError(f"{ASSEMBLER} is missing: install 32-bit MinGW-w64 binutils")
    lines = [".intel_syntax noprefix"]
    for i, text in enumerate(snippets):
        lines.extend([f'.section .s{i:x},"x"', f"_b{i:x}:", _scope_labels(text, i), f"_e{i:x}:"])
    lines.append('.section .lens,"r"')
    lines.extend(f".long _e{i:x} - _b{i:x}" for i in range(len(snippets)))
    lines.append("")
    with tempfile.TemporaryDirectory() as tmp:
        source, obj = Path(tmp, "a.s"), Path(tmp, "a.o")
        source.write_text("\n".join(lines), encoding="ascii")
        subprocess.run([ASSEMBLER, "-o", str(obj), str(source)], check=True, capture_output=True)
        image = obj.read_bytes()
    sections = struct.unpack_from("<H", image, 2)[0]
    optional = struct.unpack_from("<H", image, 16)[0]
    header = 20 + optional
    found: dict[bytes, tuple[int, int, int]] = {}
    for i in range(sections):
        name, _, _, size, pointer, _, _, relocations = struct.unpack_from("<8sIIIIIIH", image, header + 40 * i)
        found[name.rstrip(b"\0")] = (size, pointer, relocations)
    if b".lens" not in found:
        raise CatalogueError("assembler wrote no .lens")
    lens_size, lens_ptr, _ = found[b".lens"]
    if lens_size < 4 * len(snippets):
        raise CatalogueError("assembler wrote truncated .lens")
    lengths = struct.unpack_from(f"<{len(snippets)}I", image, lens_ptr)
    results: list[bytes] = []
    for i, length in enumerate(lengths):
        key = f".s{i:x}".encode("ascii")
        if key not in found:
            raise CatalogueError(f"assembler wrote no {key.decode()}")
        size, pointer, relocations = found[key]
        if relocations:
            raise CatalogueError(f"code refers to a label it does not define: {snippets[i].strip()[:80]!r}")
        if length > size:
            raise CatalogueError(f"snippet {i} length past section size")
        code = image[pointer:pointer + length]
        results.append(code + b"\x90" * (-len(code) % 4))
    return results


def assemble(text: str) -> bytes:
    """Bytes of Intel-syntax lines (GNU as of the MinGW toolchain that also builds the DLL)."""
    return assemble_many([text])[0]


def _prepare_records(text: str, slots: dict[str, int]) -> tuple[list, list[str]]:
    """Split assembly with symbols into (plan entries, snippets to assemble)."""
    parts = re.split(r"\{(call|jmp):(0x[0-9a-fA-F]+)\}", text)
    symbols = dict(SYMBOLS)
    symbols.update({f"slot:{name}": FIRST_SLOT + i for name, i in slots.items()})
    plan, snippets = [], []
    for i, part in enumerate(parts):
        if i % 3 == 0:
            if not part.strip():
                continue
            used = {}

            def sentinel(m: re.Match, used=used) -> str:
                name = m.group(1)
                if name not in symbols:
                    raise CatalogueError(f"unknown symbol {{{name}}}")
                used[SENTINEL + 0x100 * symbols[name]] = symbols[name]
                return hex(SENTINEL + 0x100 * symbols[name])

            snippets.append(re.sub(r"\{([a-z0-9_:]+)\}", sentinel, part))
            plan.append(("code", used))
        elif i % 3 == 1:
            plan.append(("branch", part, int(parts[i + 1], 16)))
    return plan, snippets


def _encode_records(plan: list, assembled: list[bytes], cursor: list[int]) -> bytes:
    out = bytearray()

    def literal(code: bytes):
        for i in range(0, len(code), 255):
            chunk = code[i:i + 255]
            out.extend([TR_BYTES, len(chunk)])
            out.extend(chunk)

    for item in plan:
        if item[0] == "code":
            used = item[1]
            code = assembled[cursor[0]]
            cursor[0] += 1
            at = 0
            for k in range(len(code) - 3):
                value = struct.unpack_from("<I", code, k)[0]
                if k >= at and value in used:
                    literal(code[at:k])
                    out.extend([TR_ABS, used[value]])
                    at = k + 4
            literal(code[at:])
        else:
            _, op, target = item
            out.append(TR_BYTES), out.append(1), out.append(0xE8 if op == "call" else 0xE9)
            out.append(TR_REL), out.extend(struct.pack("<I", target))
    out.append(TR_END)
    return bytes(out)


def records(text: str, slots: dict[str, int]) -> bytes:
    """Code records (true_rate.h) for assembly with symbols."""
    plan, snippets = _prepare_records(text, slots)
    return _encode_records(plan, assemble_many(snippets), [0])


def require_in_image(layout: dict, va: int) -> None:
    """Raise pe.PEError unless the program file holds the byte at va."""
    pe.file_offset(layout, va)


def pack(exe: bytes, sites: list[Site], slots: list[Slot] = ()) -> Packed:
    check(exe, sites)
    layout = pe.layout(exe)
    p = Packed()
    slot_of: dict[str, int] = {}
    for named in slots:
        require_in_image(layout, named.source)
        p.slots.append((named.source, named.type == "f64", TRANSFORMS[named.transform]))
        slot_of[named.name] = len(p.slots) - 1
    pending: list[tuple] = []
    snippets: list[str] = []
    for s in sites:
        if s.kind == "operand" and s.slot:
            if s.slot not in slot_of:
                raise CatalogueError(f"{s.va:#x}: no slot {s.slot}")
            pending.append((s, slot_of[s.slot], None, None))
        elif s.kind == "operand":
            source = struct.unpack_from("<I", s.stock, s.operand)[0]
            require_in_image(layout, source)
            p.slots.append((source, s.type == "f64", TRANSFORMS[s.transform]))
            slot = len(p.slots) - 1
            slot_of[f"{s.va:x}"] = slot
            pending.append((s, slot, None, None))
        else:
            code = s.code or " ".join(f".byte {b:#x};" for b in s.stock)
            code_plan, code_snips = _prepare_records(code, slot_of)
            snippets.extend(code_snips)
            alt_plan, alt_snips = _prepare_records(s.alt, slot_of)
            snippets.extend(alt_snips)
            pending.append((s, 0, code_plan, alt_plan))
    assembled = assemble_many(snippets)
    cursor = [0]
    for s, slot, code_plan, alt_plan in pending:
        code_at, alt_at = 0, 0
        if code_plan is not None:
            code_at = len(p.pool)
            p.pool += _encode_records(code_plan, assembled, cursor)
            alt_at = len(p.pool)
            p.pool += _encode_records(alt_plan, assembled, cursor)
        p.sites.append((s.va, len(s.stock), KINDS.index(s.kind), s.operand, SYMBOLS[s.when], int(s.every_rate), slot,
                        code_at, alt_at, s.stock))
    return p


def header(exe: bytes | None, sites: list[Site] | None = None) -> str:
    """C declarations of the packed catalogue for the runtime (exe None with no sites: an empty catalogue)."""
    p = pack(exe, load() if sites is None else sites, load_slots() if sites is None else ()) if exe else Packed()
    hexs = lambda data: ",".join(f"0x{b:02x}" for b in data) or "0"
    stocks, rows = bytearray(), []
    for va, n, kind, operand, when, every_rate, slot, code, alt, stock in p.sites:
        rows.append(f"    {{{va:#x}, {n}, TR_{KINDS[kind].upper()}, {operand}, {when}, {every_rate}, "
                    f"{slot}, {code}, {alt}, {len(stocks)}}},")
        stocks += stock
    slots = [f"    {{{va:#x}, {int(f64)}, {transform}}}," for va, f64, transform in p.slots]
    return "\n".join([
        "/* Generated by wozmod.runtime.true_rate from data/true_rate/; do not edit. */",
        f"#define TR_SITES {len(p.sites)}",
        f"#define TR_SLOTS {len(p.slots)}",
        "static const struct tr_site tr_sites[TR_SITES + 1] = {", *rows, "    {0}};",
        "static const struct tr_slot tr_slots[TR_SLOTS + 1] = {", *slots, "    {0}};",
        f"static const tr_u8 tr_pool[{len(p.pool) or 1}] = {{{hexs(p.pool)}}};",
        f"static const tr_u8 tr_stock[{len(stocks) or 1}] = {{{hexs(stocks)}}};",
        "",
    ])
