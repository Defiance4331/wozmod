#!/usr/bin/env python3
"""The frame-tie census: every OROCHI_Z.exe instruction that can change lasting state, so that each place the true
frame rate makes N/60 times as fast (data/true_rate/) can be shown found.

    uv run python tools/frame_tie.py census [--json OUT]    # counts per class; OUT: every candidate with its class
    uv run python tools/frame_tie.py check                  # exit 1 when an open candidate has no verdict, or a
                                                            # row names no open candidate; lists the per-tick
                                                            # rows no reading has judged
    uv run python tools/frame_tie.py oracle ...             # drive a running --test game (see `oracle --help`)

The exe is WOZMOD_GAME's and the Ghidra dump WOZMOD_GHIDRA's census.txt (tools/ghidra/DumpCensus.java), from
`[tests]` in work/harness.toml.

The superset. A candidate is a decoded .text instruction that writes memory not provably on the stack: through esp,
or through ebp in a function whose prologue makes ebp its frame and that never writes ebp otherwise. Writes are all
writes, not only read-modify-writes: a value loaded in one function and stored back by another after a change in a
register (cross-function feedback) has no read-modify-write anywhere. Code is all of .text that can be decoded: Ghidra's
function bodies, its instructions outside every function, and every instruction reached from those by a direct
branch, a resolved switch table or a code pointer in the image, decoded here. What it misses is listed by `census`
under holes: undecoded bytes, pointers into the middle of an instruction, decodes that disagree with Ghidra.

The classes (first that applies):
  covered      inside a catalogue site's stock bytes (data/true_rate/)
  thread-block writes only through fs: the thread's own block (the SEH chain each function links and unlinks)
  no-way-in    code only the linear sweep found, and nothing reachable leads to it: no branch, call, switch table
               or code pointer (a value the image holds that lands on one of its instruction starts makes it
               reachable, and it is classed as any other code)
  no-pass      not reachable from what the main loop runs while the true rate can be on (its scene loop: a battle's
               or an event's passes and the scene changes around them, see Roots), following direct calls and jumps,
               switch tables, from any indirect call every code pointer the image holds, and the exception handlers
               of the functions reached: startup, and handlers whose function never runs there
  gated        reachable only through a call that a gate site runs on a 60 Hz period
  idempotent   or/and/bts/btr with an immediate: running it again changes nothing
  constant     stores a constant (an immediate, or a register or x87 value made constant in the same block)
  open         everything else: the ledger (data/frame_tie/verdicts.tsv) gives each a verdict

The ledger keys a row by an instruction's VA, or by `fn:VA` for every open candidate of that function (Ghidra's
entry, or the region start for code outside functions) that has no row of its own. Its words are ours.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import hashlib
import json
import re
import struct
import sys
from array import array
from dataclasses import dataclass, field
from pathlib import Path

import capstone
from capstone import x86

import checkout
from wozmod.formats import pe
from wozmod.runtime import true_rate

REPO = Path(__file__).resolve().parents[1]
LEDGER = REPO / "data" / "frame_tie" / "verdicts.tsv"
DUMP = "census.txt"
VERDICTS = {
    "per-tick": "the oracle saw it run N/60 times as often a 60 Hz period at N as at 60: to judge",
    "stock-paced": "the oracle saw it run as often a 60 Hz period at 240 as at 60",
    "stack-only": "the oracle saw every write it made land on the stack: no lasting state",
    "unexercised": "it never ran in the oracle's scenarios",
    # The reading pass over the per-tick rows (tools/frame_tie_read.py, recipe data/frame_tie/reading.md): the note
    # carries the reason and, in brackets, the evidence.
    "frame-tied": "read: it steps by an unscaled amount once a tick or a drawn frame, and players can see the result",
    "rate-scaled": "read: its step comes from the game's time step or a catalogue site covers it",
    "recomputed": "read: it stores a value computed afresh from current state; running it more often changes nothing",
    "no-lasting-effect": "read: drawing or bookkeeping that is reset or consumed before anything players see reads it",
    "per-event": "read: it runs once per event (a press, a hit, a motion start), not once a tick",
    "pass-through": "read: a helper that stores what its callers hand it; too many callers to read each",
    "off-rate": "read: it runs only where the game keeps 60 updates a second: scenes other than a battle or an event",
}
READ = ("frame-tied", "rate-scaled", "recomputed", "no-lasting-effect", "per-event", "pass-through", "off-rate")
CLASSES = ("covered", "thread-block", "no-way-in", "no-pass", "gated", "idempotent", "constant", "open")

# What the main loop (0x4014F0) runs while the true rate can be on: its scene loop, from the top of a scene's passes
# (0x401533) to the loop's exit (0x401876), flow followed only inside. The runtime sets the rate at the message pump
# (tr_pump, hooked at 0x5C9FD0), which each pass reaches from its frame end (0x4010B0 -> sync_frame 0x5D9920), after
# the record's step (+12), after-step (+16) and draw (+20); the forced switch to scene 9 (0x4017FA) pumps too. From a
# pump that saw scene 2 or 6 (the battle, an event), the rest of the pass runs at N: when the scene changed, that is
# the old record's end (+8, +28, +32), the switch on the scene number at 0x40153F with its arms, the copy of the new
# record (table 0x6CE0C8, 9 dwords a scene) into 0x7C8524, the new record's start (+4, +24), and its first pass up to
# its own pump. About 25 functions write the scene number 0x7C8518 and the indirect calls reach them, so the switch can
# read any scene: every record's fields can run at N. The loop reaches them by its calls through the copy, which take
# every code pointer, the table's among them.
@dataclass(frozen=True)
class Roots:
    loop: tuple[int, int]                 # the main loop's scene loop (flow followed only inside)
    entries: tuple[int, ...] = ()         # more roots


GAME = Roots(loop=(0x401533, 0x401876))

TEXT_LO = 0x401000


@dataclass
class Dump:
    """census.txt (tools/ghidra/DumpCensus.java)."""
    bodies: dict[int, list[tuple[int, int]]] = field(default_factory=dict)  # entry: [(lo, hi inclusive)]
    calls: list[tuple[int, int]] = field(default_factory=list)              # (site, target)
    jumps: list[tuple[int, int]] = field(default_factory=list)
    taken: dict[int, list[int]] = field(default_factory=lambda: collections.defaultdict(list))
    unowned: list[tuple[int, int]] = field(default_factory=list)


def parse_dump(text: str) -> Dump:
    d, entry = Dump(), None
    for line in text.splitlines():
        p = line.split()
        if not p:
            continue
        kind, *values = p
        v = [int(x, 16) for x in values]
        if kind == "F":
            entry = v[0]
            d.bodies[entry] = []
        elif kind == "B":
            d.bodies[entry].append((v[0], v[1]))
        elif kind == "C":
            d.calls.append((v[0], v[1]))
        elif kind == "J":
            d.jumps.append((v[0], v[1]))
        elif kind == "T":
            d.taken[v[0]].append(v[1])
        elif kind == "U":
            d.unowned.append((v[0], v[1]))
        else:
            raise ValueError(f"census.txt: unknown line {line!r}")
    return d


@dataclass(frozen=True)
class Insn:
    va: int
    size: int
    text: str
    flow: tuple[int, ...]        # direct successors: fallthrough, branch target
    call: int | None             # a direct call's target
    indirect: str | None         # "call" or "jmp" through a register or memory
    table: tuple[int, int, int] | None  # jmp [index*4 + disp]: (disp, index register, scale)
    writes: tuple[tuple[int, int, int, int, int], ...]  # memory written: (base, index, scale, disp, segment),
                                                        # capstone register ids
    reads_dest: bool             # the written operand is also read (a read-modify-write)
    constant: bool               # stores an immediate
    idempotent: bool             # or/and/bts/btr with an immediate
    pointers: tuple[int, ...]    # immediates (and lea's address) that are not branch targets: possible code pointers
    disps: tuple[int, ...]       # displacements of memory operands: addresses of data
    defines: tuple[int, ...]     # registers written (for the constant-in-block test)
    zeroes: int | None           # a register this makes constant: mov r, imm / xor r, r / sub r, r / or r, -1
    fconst: bool                 # fldz, fld1 and the other x87 constant loads
    ebp_frame: bool              # mov ebp, esp
    ebp_write: bool              # writes ebp otherwise (pop ebp and leave excepted)


STRING_WRITES = {"stosb", "stosw", "stosd", "movsb", "movsw", "movsd"}
# Instructions whose first operand, when in memory, is only read. Any other memory first operand counts as written:
# capstone 5 marks the x87 stores (fst, fstp, fistp, fnstcw, ...), cmpxchg and the MMX and SSE stores movq, movd,
# movlps and movhps as reads, so its access flags alone would miss them.
READS_FIRST = {
    "cmp", "test", "bt", "push", "call", "jmp", "mul", "imul", "div", "idiv", "nop", "lea", "bound",
    "fld", "fild", "fbld", "fcom", "fcomp", "fucom", "fucomp", "ficom", "ficomp", "fadd", "fsub", "fsubr", "fmul",
    "fdiv", "fdivr", "fiadd", "fisub", "fisubr", "fimul", "fidiv", "fidivr", "fldcw", "fldenv", "frstor", "fxrstor",
    "ldmxcsr", "prefetch", "prefetchw", "prefetchnta", "prefetcht0", "prefetcht1", "prefetcht2", "clflush",
    "lgdt", "lidt", "lldt", "ltr", "verr", "verw", "invlpg", "comiss", "ucomiss", "comisd", "ucomisd", "ptest",
}
ENDS = {"ret", "retf", "jmp", "ljmp", "int3", "hlt", "ud2", "iret", "iretd"}
IDEMPOTENT = {"or", "and", "bts", "btr"}
RMW = {"add", "sub", "inc", "dec", "adc", "sbb", "neg", "not", "xor", "or", "and", "shl", "sal", "shr", "sar", "rol",
       "ror", "rcl", "rcr", "shld", "shrd", "xadd", "xchg", "cmpxchg", "bts", "btr", "btc"}
FCONST = {"fldz", "fld1", "fldpi", "fldl2e", "fldl2t", "fldlg2", "fldln2"}


def _decoder() -> capstone.Cs:
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    md.detail = True
    return md


def decode_one(md: capstone.Cs, code: bytes, va: int) -> Insn | None:
    try:
        i = next(md.disasm(code, va, 1))
    except StopIteration:
        return None
    mnem = i.mnemonic
    base = mnem.split()[-1]  # "rep stosd" -> "stosd"
    ops = i.operands
    end = va + i.size
    flow: list[int] = []
    call = indirect = table = None
    target = None
    if ops and ops[0].type == x86.X86_OP_IMM and (i.group(capstone.CS_GRP_JUMP) or i.group(capstone.CS_GRP_CALL)):
        target = ops[0].imm & 0xFFFFFFFF
    if i.group(capstone.CS_GRP_CALL):
        if target is not None:
            call = target
        else:
            indirect = "call"
        flow.append(end)
    elif i.group(capstone.CS_GRP_JUMP):
        if target is not None:
            flow.append(target)
        else:
            indirect = "jmp"
            m = ops[0]
            if m.type == x86.X86_OP_MEM and m.mem.base == 0 and m.mem.index != 0 and m.mem.scale == 4:
                table = (m.mem.disp & 0xFFFFFFFF, m.mem.index, 4)
        if mnem != "jmp":
            flow.append(end)
    elif base not in ENDS and mnem not in ENDS:
        flow.append(end)
    writes = []
    reads_dest = False
    for k, o in enumerate(ops):
        if o.type != x86.X86_OP_MEM:
            continue
        if o.access & capstone.CS_AC_WRITE or (k == 0 and base not in READS_FIRST and mnem not in READS_FIRST):
            writes.append((o.mem.base, o.mem.index, o.mem.scale, o.mem.disp & 0xFFFFFFFF, o.mem.segment))
            reads_dest |= base in RMW
    if base in STRING_WRITES and not writes:
        writes.append((x86.X86_REG_EDI, 0, 1, 0, x86.X86_REG_ES))
    imm_src = len(ops) == 2 and ops[1].type == x86.X86_OP_IMM
    constant = bool(writes) and base == "mov" and imm_src
    idempotent = bool(writes) and base in IDEMPOTENT and imm_src
    pointers, disps = [], []
    for o in ops:
        if o.type == x86.X86_OP_IMM and target is None:
            pointers.append(o.imm & 0xFFFFFFFF)
        elif o.type == x86.X86_OP_MEM and o.mem.disp:
            (pointers if base == "lea" else disps).append(o.mem.disp & 0xFFFFFFFF)
    _, regs_written = i.regs_access()
    zeroes = None
    if len(ops) == 2 and ops[0].type == x86.X86_OP_REG:
        r = ops[0].reg
        if base == "mov" and ops[1].type == x86.X86_OP_IMM:
            zeroes = r
        elif base in ("xor", "sub") and ops[1].type == x86.X86_OP_REG and ops[1].reg == r:
            zeroes = r
        elif base == "or" and ops[1].type == x86.X86_OP_IMM and ops[1].imm & 0xFFFFFFFF == 0xFFFFFFFF:
            zeroes = r
    ebp_frame = mnem == "mov" and i.op_str == "ebp, esp"
    ebp_write = (x86.X86_REG_EBP in regs_written or x86.X86_REG_BP in regs_written) and not ebp_frame \
        and mnem not in ("leave",) and i.op_str != "ebp"
    return Insn(va, i.size, f"{mnem} {i.op_str}".strip(), tuple(flow), call, indirect, table, tuple(writes),
                reads_dest, constant, idempotent, tuple(pointers), tuple(disps), tuple(regs_written), zeroes,
                mnem in FCONST, ebp_frame, ebp_write)


@dataclass
class Image:
    exe: bytes
    layout: dict
    text_hi: int
    data_sections: list[tuple[int, bytes]]  # (va, raw bytes) of the other sections

    @classmethod
    def load(cls, exe: bytes) -> "Image":
        lay = pe.layout(exe)
        text_hi, data = TEXT_LO, []
        base = struct.unpack_from("<I", exe, struct.unpack_from("<I", exe, 0x3C)[0] + 0x34)[0]
        for s in pe.sections(exe[:0x1000]):
            va = base + s["rva"]
            raw = exe[s["raw"]:s["raw"] + min(s["raw_size"], s["vsize"])]
            if s["name"].rstrip(b"\0") == b".text":
                text_hi = va + s["vsize"]
            else:
                data.append((va, raw))
        return cls(exe, lay, text_hi, data)

    def read(self, va: int, n: int) -> bytes:
        at = pe.file_offset(self.layout, va)
        return self.exe[at:at + n]

    def in_text(self, va: int) -> bool:
        return TEXT_LO <= va < self.text_hi

    def dword(self, va: int) -> int | None:
        b = self.read(va, 4)
        return struct.unpack("<I", b)[0] if len(b) == 4 else None


@dataclass
class Code:
    """Every decoded instruction, how it was found, and what the decode could not settle."""
    insns: dict[int, Insn] = field(default_factory=dict)
    origin: dict[int, str] = field(default_factory=dict)  # start of a run: ghidra, flow, pointer or sweep
    tables: dict[int, list[int]] = field(default_factory=dict)  # site of a jmp [table]: its targets
    conflicts: set[int] = field(default_factory=set)   # flow targets that fall inside another instruction
    inside: int = 0                # code-pointer values that fall inside an instruction (not followed)
    mismatches: list[tuple[int, int]] = field(default_factory=list)  # Ghidra ranges whose decode ran past the end
    found: collections.Counter = field(default_factory=collections.Counter)  # instructions by how they were found
    sweep: set[int] = field(default_factory=set)  # instructions only the linear sweep found
    text_data: list[tuple[int, int]] = field(default_factory=list)  # .text bytes read as data: tables, by address
    text_pointers: list[int] = field(default_factory=list)  # the .text addresses those tables hold
    implausible: set[int] = field(default_factory=set)  # pointer values into undecoded bytes at no function start


ORIGINS = ("ghidra", "flow", "pointer", "sweep")
PAD = {0xCC, 0x90, 0x00}


def decode(image: Image, dump: Dump) -> Code:
    """Ghidra's instructions (function bodies and code outside them); then, to a fixed point, every branch, call and
    switch-table target, and every code pointer the image holds (aligned dwords of the other sections, immediates
    and displacements) into bytes not yet decoded; then a linear sweep of what is left, past int3, nop and zero
    padding, so that the superset is all of .text that decodes. Sweep code has no known way in."""
    md = _decoder()
    code = Code()
    size = image.text_hi - TEXT_LO
    owner = array("i", [0]) * size  # 1 + offset of the instruction holding each byte
    text = image.read(TEXT_LO, size)

    def put(va: int, how: str) -> Insn | None:
        if va in code.insns:
            return code.insns[va]
        if not image.in_text(va):
            return None
        off = va - TEXT_LO
        if owner[off]:
            if how == "flow":
                code.conflicts.add(va)
            return None
        ins = decode_one(md, text[off:off + 15], va)
        if ins is None or any(owner[k] for k in range(off, min(off + ins.size, size))):
            return None
        for k in range(off, off + ins.size):
            owner[k] = off + 1
        code.insns[va] = ins
        code.found[how] += 1
        if how == "sweep":
            code.sweep.add(va)
        return ins

    def data(va: int, dwords: int) -> None:
        """Mark a table's bytes as data, so nothing decodes over them."""
        if dwords and image.in_text(va):
            code.text_data.append((va, va + 4 * dwords))
            for k in range(va - TEXT_LO, min(va - TEXT_LO + 4 * dwords, size)):
                owner[k] = owner[k] or -1

    def table_at(va: int) -> list[int]:
        """The .text dwords a displacement reads, while each holds a .text address and no instruction is there."""
        out = []
        while image.in_text(va) and not any(owner[va - TEXT_LO + k] > 0 for k in range(4)):
            v = image.dword(va)
            if v is None or not image.in_text(v):
                break
            out.append(v)
            va += 4
        return out

    def starts_function(va: int) -> bool:
        """Where a function can start: after int3 or nop padding, after a ret or jmp, or on 16 bytes. A value that
        points elsewhere is more likely a number than code (0x420041, 0x540054)."""
        off = va - TEXT_LO
        if va % 16 == 0 or text[off - 1] in (0xCC, 0x90):
            return True
        prev = owner[off - 1] - 1
        return prev >= 0 and (p := code.insns.get(TEXT_LO + prev)) is not None and p.va + p.size == va \
            and p.text.startswith(("ret", "jmp"))

    def run(starts: list[int], how: str) -> list[int]:
        """Decode from starts through every flow edge and switch table; returns the instructions added."""
        added, todo = [], list(starts)
        while todo:
            va = todo.pop()
            new = va not in code.insns
            ins = put(va, how)
            if ins is None:
                continue
            if new:
                added.append(va)
            if ins.table and va not in code.tables:
                code.tables[va] = targets = _table(image, code, ins)
                data(ins.table[0], len(targets))
                todo.extend(t for t in targets if t not in code.insns)
            if new:
                todo.extend(t for t in (*ins.flow, *((ins.call,) if ins.call else ())) if t not in code.insns)
        return added

    ranges = sorted([r for body in dump.bodies.values() for r in body] + dump.unowned)
    for lo, hi in ranges:
        va = lo
        while va <= hi:
            ins = put(va, "ghidra")
            if ins is None:
                break
            va += ins.size
        if va != hi + 1:
            code.mismatches.append((lo, hi))
    for lo, _ in ranges:
        code.origin[lo] = "ghidra"
    run([t for ins in list(code.insns.values()) for t in (*ins.flow, *((ins.call,) if ins.call else ()))]
        + [ins.va for ins in code.insns.values() if ins.table], "flow")
    data_values = [struct.unpack_from("<I", raw, k)[0] for _, raw in image.data_sections
                   for k in range(0, len(raw) - 3, 4)]
    fresh = list(code.insns.values())
    values = data_values
    while True:
        values = values + [v for ins in fresh for v in ins.pointers]
        for d in sorted({d for ins in fresh for d in ins.disps if image.in_text(d) and owner[d - TEXT_LO] >= 0}):
            held = table_at(d)
            data(d, len(held))
            code.text_pointers += held
            values += held
        targets = [v for v in set(values) if image.in_text(v) and v not in code.insns and not owner[v - TEXT_LO]]
        if not targets:
            break
        fresh = []
        for v in sorted(targets):
            if not owner[v - TEXT_LO] and not starts_function(v):
                code.implausible.add(v)
            elif not owner[v - TEXT_LO]:
                code.origin[v] = "pointer"
                fresh += [code.insns[a] for a in run([v], "pointer")]
        values = []
    code.inside = sum(1 for v in set(data_values) if image.in_text(v) and v not in code.insns and owner[v - TEXT_LO])
    off = 0
    while off < size:
        if owner[off] or text[off] in PAD:
            off += 1
            continue
        va = TEXT_LO + off
        code.origin[va] = "sweep"
        while off < size and not owner[off]:
            ins = put(TEXT_LO + off, "sweep")
            if ins is None:
                break
            off += ins.size
        else:
            continue
        off += 1
    return code


def _table(image: Image, code: Code, ins: Insn) -> list[int]:
    """A switch table's targets. Its bound comes from the index register's cmp (ja or jae after it) or and-mask a few
    instructions back in the same block; within a bound, an entry that is no .text address is skipped (MSVC's memcpy
    tables leave entry 0, which the index never takes, to the bytes of the instruction before). Without a bound the
    entries run to the first that is no .text address, past one such leading entry."""
    disp, index, _ = ins.table
    bound = None
    va = ins.va
    for _ in range(8):
        prev = _prev(code, va)
        if prev is None:
            break
        m = re.match(r"(cmp|and) (\w+), (0x[0-9a-f]+|\d+)$", code.insns[prev].text)
        if m and capstone_reg(m.group(2)) == index:
            bound = int(m.group(3), 0) + 1
            break
        if index in code.insns[prev].defines:
            break  # the index is computed here: no bound before it applies
        va = prev
    out = []
    for k in range(bound if bound is not None and bound <= 4096 else 4096):
        v = image.dword(disp + 4 * k)
        if v is not None and image.in_text(v):
            out.append(v)
        elif bound is None and (out or k > 0):
            break
    return out


def _prev(code: Code, va: int) -> int | None:
    """The decoded instruction that ends at va."""
    return next((p for p in (va - k for k in range(1, 16)) if p in code.insns and p + code.insns[p].size == va), None)


_REGS: dict[str, int] = {}


def capstone_reg(name: str) -> int:
    if not _REGS:
        md = _decoder()
        for r in range(1, x86.X86_REG_ENDING):
            _REGS[md.reg_name(r)] = r
    return _REGS.get(name, -1)


@dataclass
class Handlers:
    """Exception handlers a function's frame registers, which run only while that function is active: the filters and
    handlers of an SEH scope table (_except_handler4's: the function pushes the table, and the dispatcher reads it
    from the registration on its stack), and the unwind and catch code of a C++ FuncInfo (read by its stub, which
    ends mov eax, FuncInfo; jmp the frame handler, and which the function pushes, or loads into eax for
    __EH_prolog3). Each is a root once the instruction that registers it is
    reached, and no code pointer otherwise. A table counts only when nothing but its registration refers to it, and
    a stub only when nothing but its function's push or mov eax holds it."""
    registered: dict[int, list[int]] = field(default_factory=lambda: collections.defaultdict(list))
    slots: set[int] = field(default_factory=set)                 # the tables' dwords that hold code addresses
    operands: set[tuple[int, int]] = field(default_factory=set)  # (instruction, stub) registrations
    scope_tables: int = 0
    func_infos: int = 0
    stubs: int = 0


FUNC_INFO_MAGIC = {0x19930520, 0x19930521, 0x19930522}


def handlers(image: Image, code: Code) -> Handlers:
    h = Handlers()
    data = {va: struct.unpack_from(f"<{len(raw) // 4}I", raw) for va, raw in image.data_sections}

    def dword(va: int) -> int | None:
        for lo, ws in data.items():
            if lo <= va < lo + 4 * len(ws) and not (va - lo) % 4:
                return ws[(va - lo) // 4]
        return None

    in_data = lambda v: any(lo <= v < lo + 4 * len(ws) for lo, ws in data.items())  # noqa: E731
    by_value: dict[int, list[int]] = collections.defaultdict(list)  # data address: instructions referring to it
    held: dict[int, list[int]] = collections.defaultdict(list)      # code address: instructions holding it
    for ins in code.insns.values():
        for v in (*ins.pointers, *ins.disps):
            if in_data(v):
                by_value[v].append(ins.va)
        for v in ins.pointers:
            if v in code.insns:
                held[v].append(ins.va)
    pointed = {v for ws in data.values() for v in ws}
    labels = sorted(set(by_value) | {v for v in pointed if in_data(v)})

    def only(table: int, form) -> list[int]:
        refs = by_value.get(table, [])
        if table in pointed or not refs or not all(form(code.insns[va]) for va in refs):
            return []
        return refs

    for k, table in enumerate(labels):
        end = labels[k + 1] if k + 1 < len(labels) else table + 4096
        pushed = only(table, lambda i, t=table: i.text == f"push {t:#x}")
        if pushed and (slots := _scope_table(dword, table, end, code)):
            h.scope_tables += 1
            h.slots |= set(slots)
            for va in pushed:
                h.registered[va] += [dword(a) for a in slots]
            continue
        if dword(table) not in FUNC_INFO_MAGIC:
            continue
        refs = only(table, lambda i, t=table: i.text == f"mov eax, {t:#x}" and (n := code.insns.get(i.va + i.size))
                    is not None and n.text.startswith("jmp "))
        if not refs or (slots := _func_info(dword, table, code)) is None:
            continue
        h.func_infos += 1
        h.slots |= set(slots)
        for at in refs:
            h.registered[at] += [dword(a) for a in slots]
            stub = at  # the stub's entry: straight-line code back to what a function registers (a cookie check
            for _ in range(16):  # may come first)
                if stub in held or (p := _prev(code, stub)) is None or code.insns[p].flow != (stub,) \
                        or code.insns[p].indirect:
                    break
                stub = p
            holders = held.get(stub, [])
            if holders and stub not in pointed and stub not in code.text_pointers and all(
                    code.insns[va].text in (f"push {stub:#x}", f"mov eax, {stub:#x}") for va in holders):
                h.stubs += 1
                for va in holders:
                    h.operands.add((va, stub))
                    h.registered[va].append(stub)
    return h


def _s32(v: int) -> int:
    return v - (1 << 32) if v & 0x80000000 else v


def _scope_table(dword, table: int, end: int, code: Code) -> list[int]:
    """The code-address dwords of an _except_handler4 scope table: a header (GS cookie offset, GS cookie xor, EH
    cookie offset, EH cookie xor; the offsets negative) and entries (enclosing level: -2 or an earlier entry; filter:
    0 or code; handler: code) up to the next address anything refers to, after which only zero padding may follow."""
    head = [dword(table + 4 * k) for k in range(4)]
    if None in head or not (-0x10000 <= _s32(head[0]) < 0 and -0x10000 <= _s32(head[2]) < 0):
        return []
    slots, at, n = [], table + 16, 0
    while at + 12 <= end:
        level, flt, hnd = dword(at), dword(at + 4), dword(at + 8)
        if None in (level, flt, hnd) or not (_s32(level) == -2 or 0 <= _s32(level) < n) \
                or not (flt == 0 or flt in code.insns) or hnd not in code.insns:
            break
        slots += ([at + 4] if flt else []) + [at + 8]
        at, n = at + 12, n + 1
    if not n or end - at >= 16 or any(dword(a) != 0 for a in range(at, end, 4)):
        return []
    return slots


def _func_info(dword, table: int, code: Code) -> list[int] | None:
    """The code-address dwords of a C++ FuncInfo: its unwind map's actions ({to state, action}, max state of them)
    and its try blocks' catch handlers ({low, high, catch high, catches, handler array}; a handler is {adjectives,
    type, catch object, address}). None when any field is out of shape."""
    max_state, unwind, tries, try_map = (dword(table + 4 * k) for k in range(1, 5))
    if None in (max_state, unwind, tries, try_map) or max_state > 0x10000 or tries > 0x1000:
        return None
    slots = []
    for k in range(max_state):
        to, action = dword(unwind + 8 * k), dword(unwind + 8 * k + 4)
        if to is None or action is None or not -1 <= _s32(to) < max_state or not (action == 0 or action in code.insns):
            return None
        if action:
            slots.append(unwind + 8 * k + 4)
    for t in range(tries):
        catches, array = dword(try_map + 20 * t + 12), dword(try_map + 20 * t + 16)
        if catches is None or array is None or catches > 0x100:
            return None
        for c in range(catches):
            if (at := dword(array + 16 * c + 12)) is None or at not in code.insns:
                return None
            slots.append(array + 16 * c + 12)
    return slots


# The C runtime's initialiser tables, [lo, hi): _cinit (0x6A2593) calls each entry once at startup, before the main
# loop runs: __initterm_e (0x6A2500) on the C table, and its own loop on the C++ table (the static constructors).
# Nothing else refers to them (startup_tables() checks it), so their entries are no indirect-call target.
CINIT = 0x6A2593
STARTUP_TABLES = ((0x6CDF78, 0x6CDF98), (0x6CC2FC, 0x6CDF74))


def startup_tables(code: Code, dump: Dump) -> tuple[tuple[int, int], ...]:
    """STARTUP_TABLES, once every instruction that refers into one of them is shown to lie in _cinit."""
    body = dump.bodies.get(CINIT, [])
    for ins in code.insns.values():
        for v in (*ins.pointers, *ins.disps):
            if any(lo <= v <= hi for lo, hi in STARTUP_TABLES) and not any(a <= ins.va <= b for a, b in body):
                raise ValueError(f"{ins.va:#x} refers to {v:#x} in an initialiser table outside _cinit")
    return STARTUP_TABLES


def code_pointers(image: Image, code: Code, dump: Dump, h: Handlers) -> dict[int, str]:
    """Code addresses the image holds as values (each a possible indirect-call target), with where one was found:
    aligned dwords in the other sections, immediates and displacements of decoded instructions, and Ghidra's non-flow
    references to function entries. A value counts when it is a decoded instruction's start and no switch table's
    target. Left out: exception tables' dwords and stub registrations (h: roots once registered), the initialiser
    tables' dwords (STARTUP_TABLES: startup calls them, before any scene), and references
    from the PE headers (the loader's entry point and base of code: the loader runs the entry once, before any
    scene, and code reads neither as a pointer)."""
    found: dict[int, str] = {}
    table_targets = {t for ts in code.tables.values() for t in ts}
    starts = code.insns
    startup = startup_tables(code, dump)
    in_startup = lambda a: any(lo <= a < hi for lo, hi in startup)  # noqa: E731

    def take(v: int, where: str) -> None:
        if v in starts and v not in found and v not in table_targets:
            found[v] = where

    for va, raw in image.data_sections:
        for k in range(0, len(raw) - 3, 4):
            v = struct.unpack_from("<I", raw, k)[0]
            if image.in_text(v) and va + k not in h.slots and not in_startup(va + k):
                take(v, "data")
    for ins in list(code.insns.values()):
        for v in ins.pointers:
            if image.in_text(v) and (ins.va, v) not in h.operands:
                take(v, "operand")
    for v in code.text_pointers:
        take(v, "text table")
    for entry, sources in dump.taken.items():
        if any(src >= TEXT_LO and src not in h.slots and not in_startup(src) and (src, entry) not in h.operands
               for src in sources):
            take(entry, "ghidra")
    return found


@dataclass
class Gates:
    """Call edges a gate runs on a 60 Hz period only (from a gate site's stock bytes or code), and the calls a patch
    or a gate's alternative makes every tick."""
    gated: set[tuple[int, int]] = field(default_factory=set)
    every: list[tuple[int, int]] = field(default_factory=list)
    code_calls: list[tuple[int, int]] = field(default_factory=list)  # a gate's own code's calls (gated)
    spans: list[tuple[int, int, int]] = field(default_factory=list)  # (lo, hi exclusive, site va)


def gates(sites: list[true_rate.Site], code: Code) -> Gates:
    g = Gates()
    branch = re.compile(r"\{(?:call|jmp):(0x[0-9a-fA-F]+)\}")
    for s in sites:
        g.spans.append((s.va, s.va + len(s.stock), s.va))
        span_calls = [(va, ins.call) for va, ins in code.insns.items() if s.va <= va < s.va + len(s.stock)
                      and ins.call] if s.kind != "operand" else []
        code_targets = {int(t, 16) for t in branch.findall(s.code)}
        alt_targets = {int(t, 16) for t in branch.findall(s.alt)}
        if s.kind == "gate":
            for site, target in span_calls:
                if target not in alt_targets:
                    g.gated.add((site, target))
            g.code_calls += [(s.va, t) for t in code_targets - alt_targets]
            g.every += [(s.va, t) for t in alt_targets]
        elif s.kind == "patch":
            g.every += [(s.va, t) for t in code_targets]
    g.spans.sort()
    return g


def reach(code: Code, roots: list[int], loop: tuple[int, int], pointers: dict[int, str],
          registered: dict[int, list[int]], g: Gates, cut: bool) -> set[int]:
    """Instructions reachable from roots and the main loop's scene loop (whose flow is followed only inside it); from
    the first indirect call or unresolved jump on, every code pointer is a root too, and the handlers an instruction
    registers (registered) are roots once it is reached. cut leaves out the gated call edges."""
    seen: set[int] = set()
    extra: dict[int, list[int]] = collections.defaultdict(list)
    for site, t in g.every:
        extra[site].append(t)
    for site, t in g.code_calls:
        if not cut:
            extra[site].append(t)
    todo = list(roots) + [va for va in code.insns if loop[0] <= va < loop[1]]
    pointers_in = False
    while todo:
        va = todo.pop()
        if va in seen or va not in code.insns:
            continue
        seen.add(va)
        ins = code.insns[va]
        for t in ins.flow:
            if not (loop[0] <= va < loop[1]) or loop[0] <= t < loop[1]:
                todo.append(t)
        if ins.call and not (cut and (va, ins.call) in g.gated):
            todo.append(ins.call)
        if va in code.tables:
            todo.extend(code.tables[va])
        todo.extend(extra.get(va, ()))
        todo.extend(registered.get(va, ()))
        if ins.indirect and not pointers_in and (ins.indirect == "call" or va not in code.tables):
            pointers_in = True
            todo.extend(pointers)
    return seen


def frames(code: Code, dump: Dump) -> dict[int, bool]:
    """Ghidra function entry: whether ebp is its frame throughout (mov ebp, esp in its first 8 instructions and no
    other write to ebp)."""
    out = {}
    for entry, body in dump.bodies.items():
        insns = [code.insns[va] for lo, hi in body for va in range(lo, hi + 1) if va in code.insns]
        insns.sort(key=lambda i: i.va)
        head = insns[:8]
        out[entry] = any(i.ebp_frame for i in head) and not any(i.ebp_write for i in insns)
    return out


class Owners:
    """The Ghidra function (or, outside functions, the run of code) an address belongs to."""

    def __init__(self, dump: Dump, code: Code):
        rs = sorted((lo, hi, entry) for entry, body in dump.bodies.items() for lo, hi in body)
        self.lo = [r[0] for r in rs]
        self.ranges = rs
        # code outside every function: runs of consecutive decoded instructions, keyed by their first
        outside = sorted(va for va in code.insns if self._ghidra(va) is None)
        self.regions: dict[int, int] = {}
        start = prev_end = None
        for va in outside:
            if va != prev_end:
                start = va
            self.regions[va] = start
            prev_end = va + code.insns[va].size

    def _ghidra(self, va: int) -> int | None:
        k = bisect.bisect_right(self.lo, va) - 1
        if k >= 0 and self.ranges[k][0] <= va <= self.ranges[k][1]:
            return self.ranges[k][2]
        return None

    def of(self, va: int) -> tuple[int, bool]:
        """(function entry or region start, inside a Ghidra function)."""
        f = self._ghidra(va)
        return (f, True) if f is not None else (self.regions.get(va, va), False)


@dataclass(frozen=True)
class Candidate:
    va: int
    fn: int
    in_function: bool
    klass: str
    rmw: bool
    text: str
    write: tuple[int, int, int, int, int]  # the first memory operand written: (base, index, scale, disp, segment)


@dataclass
class Census:
    candidates: list[Candidate]
    holes: dict[str, int]
    reach: dict[str, int]


def _block_constant(code: Code, ins: Insn) -> bool:
    """mov [m], reg or fstp [m] whose value is made constant earlier in the same block."""
    m = re.match(r"(mov|fstp|fst) [a-z]+ ptr (?:\w+:)?\[[^]]+\](?:, (\w+))?$", ins.text)
    if not m:
        return False
    reg = capstone_reg(m.group(2)) if m.group(2) else None
    if m.group(1) == "mov" and reg in (None, -1):
        return False
    va = ins.va
    for _ in range(16):
        prev = _prev(code, va)
        if prev is None:
            return False
        p = code.insns[prev]
        if p.indirect or p.call or len(p.flow) != 1:  # another block, or a call that may change registers
            return False
        if m.group(1) == "mov":
            if p.zeroes == reg:
                return True
            if reg in p.defines:
                return False
        else:
            if p.fconst:
                return True
            if p.text.startswith("f"):
                return False
        va = prev
    return False


def census(image: Image, dump: Dump, sites: list[true_rate.Site], layout: Roots = GAME) -> Census:
    code = decode(image, dump)
    owners = Owners(dump, code)
    h = handlers(image, code)
    pointers = code_pointers(image, code, dump, h)
    g = gates(sites, code)
    roots = list(layout.entries)
    full = reach(code, roots, layout.loop, pointers, h.registered, g, cut=False)
    pruned = reach(code, roots, layout.loop, pointers, h.registered, g, cut=True)
    if CINIT in full:
        raise ValueError(f"_cinit {CINIT:#x} is reachable from the scene loop: its initialiser tables are roots too")
    ebp = frames(code, dump)
    span_lo = [s[0] for s in g.spans]
    stack = {x86.X86_REG_ESP, x86.X86_REG_SP}
    out = []
    for va in sorted(code.insns):
        ins = code.insns[va]
        writes = [w for w in ins.writes if w[0] not in stack]
        fn, in_function = owners.of(va)
        if in_function and ebp.get(fn):
            writes = [w for w in writes if w[0] not in (x86.X86_REG_EBP, x86.X86_REG_BP)]
        if not writes:
            continue
        k = bisect.bisect_right(span_lo, va) - 1
        if k >= 0 and g.spans[k][0] <= va < g.spans[k][1]:
            klass = "covered"
        elif all(w[4] == x86.X86_REG_FS for w in writes):
            klass = "thread-block"
        elif va in code.sweep and va not in full:
            klass = "no-way-in"
        elif va not in full:
            klass = "no-pass"
        elif va not in pruned:
            klass = "gated"
        elif ins.idempotent:
            klass = "idempotent"
        elif ins.constant or _block_constant(code, ins):
            klass = "constant"
        else:
            klass = "open"
        out.append(Candidate(va, fn, in_function, klass, ins.reads_dest, ins.text, writes[0]))
    decoded = sum(i.size for i in code.insns.values())
    text_bytes = image.text_hi - TEXT_LO
    in_bodies = sum(hi - lo + 1 for body in dump.bodies.values() for lo, hi in body)
    holes = {
        ".text bytes": text_bytes,
        ".text bytes in Ghidra function bodies": in_bodies,
        ".text bytes decoded (functions, Ghidra's code outside them, and code reached from both)": decoded,
        ".text bytes read as tables (switch and pointer tables)": sum(b - a for a, b in code.text_data),
        ".text bytes neither decoded nor tables (padding, or data no instruction addresses)": text_bytes - decoded
        - sum(b - a for a, b in code.text_data),
        "instructions": len(code.insns),
        "instructions outside Ghidra's functions": sum(1 for va in code.insns if not owners.of(va)[1]),
        **{f"instructions found by {how}": code.found[how] for how in ORIGINS},
        "branch targets inside another instruction": len(code.conflicts),
        "data dwords pointing inside an instruction (not followed)": code.inside,
        "pointer values into undecoded bytes at no function start (not decoded from; roots when the sweep lands "
        "on them)": len(code.implausible),
        "of those, landing on a sweep instruction": sum(1 for v in code.implausible if v in code.insns),
        "Ghidra ranges whose decode overran the range": len(code.mismatches),
        "jumps Ghidra found leaving a function or landing between its instructions": len(dump.jumps),
        "switch tables resolved": len(code.tables),
        "switch tables with no target found (index below the base, or no bound)": sum(
            1 for ts in code.tables.values() if not ts),
        "indirect jumps not through a table (targets unknown)": sum(
            1 for i in code.insns.values() if i.indirect == "jmp" and i.va not in code.tables),
        "indirect calls": sum(1 for i in code.insns.values() if i.indirect == "call"),
        "code pointers in the image (indirect-call targets)": len(pointers),
        "SEH scope tables (their filters and handlers roots once their function pushes the table)": h.scope_tables,
        "C++ FuncInfo tables (their unwind and catch code roots once their stub runs)": h.func_infos,
        "C++ handler stubs (roots once their function registers them)": h.stubs,
        "code addresses held only by exception tables or stub registrations (no indirect-call target)": len(
            {v for vs in h.registered.values() for v in vs} - set(pointers)),
        "function entries only the PE headers refer to (no indirect-call target)": sum(
            1 for srcs in dump.taken.values() if srcs and all(src < TEXT_LO for src in srcs)),
        "unaligned data dwords equal to a function entry (not taken)": _unaligned_entries(image, dump),
    }
    in_loop = sum(1 for va in code.insns if layout.loop[0] <= va < layout.loop[1])
    return Census(out, holes, {"scene loop instructions": in_loop,
                               "reachable instructions": len(full),
                               "reachable without the gated calls": len(pruned)})


def _unaligned_entries(image: Image, dump: Dump) -> int:
    entries = set(dump.bodies)
    n = 0
    for va, raw in image.data_sections:
        for k in range(len(raw) - 3):
            if k % 4 and struct.unpack_from("<I", raw, k)[0] in entries:
                n += 1
    return n


# ---- the ledger

@dataclass(frozen=True)
class Row:
    key: str
    verdict: str
    evidence: str
    note: str


def read_ledger(path: Path = LEDGER) -> dict[str, Row]:
    rows = {}
    if not path.exists():
        return rows
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#") or line.startswith("key\t"):
            continue
        parts = line.split("\t")
        if len(parts) != 4:
            raise ValueError(f"{path.name}:{n}: a row has 4 tab-separated columns")
        row = Row(*parts)
        if not re.fullmatch(r"(fn:)?0x[0-9a-f]+", row.key):
            raise ValueError(f"{path.name}:{n}: key {row.key!r} is not 0xVA or fn:0xVA")
        if row.verdict not in VERDICTS:
            raise ValueError(f"{path.name}:{n}: verdict {row.verdict!r} is not one of {', '.join(VERDICTS)}")
        if row.key in rows:
            raise ValueError(f"{path.name}:{n}: {row.key} has two rows")
        rows[row.key] = row
    return rows


def verdict(c: Candidate, rows: dict[str, Row]) -> Row | None:
    return rows.get(f"{c.va:#x}") or rows.get(f"fn:{c.fn:#x}")


def missing(candidates: list[Candidate], rows: dict[str, Row]) -> list[Candidate]:
    return [c for c in candidates if c.klass == "open" and verdict(c, rows) is None]


def stale(candidates: list[Candidate], rows: dict[str, Row]) -> list[str]:
    """Rows that name no open candidate. A measured one means the census now calls unreachable, or mechanical, an
    instruction the oracle saw run."""
    opened = [c for c in candidates if c.klass == "open"]
    keys = {f"{c.va:#x}" for c in opened} | {f"fn:{c.fn:#x}" for c in opened}
    return [k for k in rows if k not in keys]


def to_judge(rows: dict[str, Row]) -> list[str]:
    """Per-tick rows no reading has judged: the oracle's new ones (a row left unjudged by a reading says why in its
    note). `check` lists them; tools/frame_tie_read.py packets them for readers."""
    return [k for k, r in rows.items() if r.verdict == "per-tick" and not r.note]


# ---- inputs

def inputs() -> tuple[bytes, str]:
    found = checkout.inputs()
    exe = Path(found["WOZMOD_GAME"]) / "OROCHI_Z.exe"
    dump = Path(found["WOZMOD_GHIDRA"]) / DUMP
    return exe.read_bytes(), dump.read_text(encoding="ascii")


def load_census(cache: Path | None = None) -> Census:
    exe, dump = inputs()
    sites = true_rate.load()
    key = hashlib.sha256(exe + dump.encode() + Path(__file__).read_bytes()
                         + repr([(s.va, s.stock, s.kind, s.code, s.alt) for s in sites]).encode()).hexdigest()
    if cache and cache.exists():
        stored = json.loads(cache.read_text(encoding="utf-8"))
        if stored["key"] == key:
            return Census([Candidate(*c[:6], tuple(c[6])) for c in stored["candidates"]], stored["holes"],
                          stored["reach"])
    result = census(Image.load(exe), parse_dump(dump), sites)
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"key": key, "holes": result.holes, "reach": result.reach, "candidates": [
            [c.va, c.fn, c.in_function, c.klass, c.rmw, c.text, list(c.write)] for c in result.candidates]}), encoding="utf-8")
    return result


CACHE = checkout.work() / "frame-tie" / "census.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("census", help="counts per class and the holes")
    c.add_argument("--json", type=Path, help="write every candidate with its class and verdict")
    sub.add_parser("check", help="exit 1 when an open candidate has no verdict, or a row names no open candidate")
    args = ap.parse_args(argv)
    result = load_census(CACHE)
    rows = read_ledger()
    if args.command == "census":
        counts = collections.Counter(c.klass for c in result.candidates)
        fns = {k: len({c.fn for c in result.candidates if c.klass == k}) for k in CLASSES}
        print(f"candidates {len(result.candidates)}")
        for k in CLASSES:
            print(f"  {k:11} {counts[k]:7} in {fns[k]:5} functions or regions")
        opened = [c for c in result.candidates if c.klass == "open"]
        print(f"  open: read-modify-write {sum(c.rmw for c in opened)}, store {sum(not c.rmw for c in opened)}")
        verdicts = collections.Counter(r.verdict if (r := verdict(c, rows)) else "(none)" for c in opened)
        for v, n in sorted(verdicts.items()):
            print(f"  open, verdict {v}: {n}")
        for k, v in {**result.reach, **result.holes}.items():
            print(f"{k}: {v}")
        if args.json:
            args.json.write_text(json.dumps([
                {"va": c.va, "fn": c.fn, "in_function": c.in_function, "class": c.klass, "rmw": c.rmw,
                 "text": c.text, "write": c.write,
                 "verdict": (r.verdict if (r := verdict(c, rows)) else None)} for c in result.candidates]),
                encoding="utf-8")
        return 0
    if args.command == "check":
        gone, old = missing(result.candidates, rows), stale(result.candidates, rows)
        for c in gone[:40]:
            print(f"no verdict: {c.va:#x} in {c.fn:#x}: {c.text}")
        for k in old[:40]:
            print(f"stale row: {k} ({rows[k].verdict}) names no open candidate")
        print(f"{len(gone)} open candidates without a verdict, {len(old)} rows naming no open candidate")
        judge = to_judge(rows)
        for k in judge[:40]:
            print(f"to judge: {k} per-tick, {rows[k].evidence}")
        print(f"{len(judge)} per-tick rows no reading has judged (tools/frame_tie_read.py)")
        return 1 if gone or old else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
