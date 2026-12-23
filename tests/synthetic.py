"""Game-format bytes built from the format description, for tests: string tables, scripts, MESC blocks, archives, PE images."""

from __future__ import annotations

import os
import struct
import subprocess
from pathlib import Path

SECTOR = 2048


def strings(*lines: bytes, order: str = "<") -> bytes:
    """A counted table of offsets, then each line NUL-terminated."""
    offsets, body = [], b""
    for line in lines:
        offsets.append(4 + 4 * len(lines) + len(body))
        body += line + b"\0"
    return struct.pack(f"{order}{len(lines) + 1}I", len(lines), *offsets) + body


def spans(parts, head: bytes = b"", order: str = "<") -> bytes:
    """`head`, an (offset, size) pair per part, then the parts."""
    at, table = len(head) + 8 * len(parts), b""
    for part in parts:
        table += struct.pack(f"{order}II", at, len(part))
        at += len(part)
    return head + table + b"".join(parts)


def script(notices: bytes, dialog: bytes, order: str = "<", events: tuple = (), conditions: tuple = (),
           casts: tuple = ()) -> bytes:
    """A stage script: four section offsets, the placements (u32 count, three u32, then 32 bytes per placement
    starting with its u16 cast), the event section (u32 count and two u32, an offset per event, then each event: four
    bytes, a condition count, a command count, its conditions of a type byte, a pad byte and eight u16, and its
    commands of eight u16), the notice table padded to 4, the dialog table. conditions holds each event's conditions
    as (type, eight words); an event past its end has none."""
    head, body = 12 + 4 * len(events), b""
    offsets = []
    for k, event in enumerate(events):
        tests = conditions[k] if k < len(conditions) else ()
        offsets.append(head + len(body))
        body += bytes([0, 0, 0, 0, len(tests), len(event)])
        body += b"".join(bytes([kind, 0]) + struct.pack(f"{order}8H", *words) for kind, words in tests)
        body += b"".join(struct.pack(f"{order}8H", *c) for c in event)
    section = struct.pack(f"{order}{3 + len(events)}I", len(events), 0, 0, *offsets) + body
    placements = struct.pack(f"{order}4I", len(casts), 0, 0, 0) + b"".join(
        struct.pack(f"{order}H", cast) + bytes(30) for cast in casts)
    sections = [placements, section + bytes(-len(section) % 4), notices + bytes(-len(notices) % 4), dialog]
    offsets = [20 + sum(map(len, sections[:i])) for i in range(4)]
    return struct.pack(f"{order}5I", 4, *offsets) + b"".join(sections)


def mesc(*lines: bytes) -> bytes:
    """A MESC block: count, total size, an offset per line, then each line NUL-terminated."""
    offsets, body = [], b""
    for line in lines:
        offsets.append(12 + 4 * len(lines) + len(body))
        body += line + b"\0"
    return b"MESC" + struct.pack(f"<II{len(lines)}I", len(lines), 12 + 4 * len(lines) + len(body), *offsets) + body


def container(*entries: bytes, align: int = 0) -> bytes:
    """A LINKDATA1 container / texture package: magic, count, align word, 0, (offset, size) pairs in 16-byte units."""
    head = 16 + 8 * len(entries)
    at, pairs, body = -(-head // 16), [], b""
    for entry in entries:
        pairs += [at + len(body) // 16, len(entry)]
        body += entry + bytes(-len(entry) % 16)
    return (struct.pack(f"<4I{2 * len(entries)}I", 0x33B59, len(entries), align, 0, *pairs) + bytes(at * 16 - head)
            + body)


def g1t(*textures: tuple[int, int, int, bytes], mipmaps: int = 1) -> bytes:
    """A GT1G container of (pixel_format, width_pow2, height_pow2, payload) entries."""
    spans_ = [struct.pack("<BBHI", mipmaps << 4, fmt, wp | hp << 4, 0x11111) + payload
              for fmt, wp, hp, payload in textures]
    position, offsets = 4 * len(spans_), []
    for span in spans_:
        offsets.append(position)
        position += len(span)
    return (struct.pack("<4s4s6I", b"GT1G", b"test", 32 + position, 32, len(spans_), 0, 0, 0)
            + struct.pack(f"<{len(offsets)}I", *offsets) + b"".join(spans_))


def event_records(*lines: tuple[int, bytes], order: str = "<", size: int = 32) -> bytes:
    """16-byte aligned 0xFFFFFFFF event-line records for script/event tests."""
    data = b"\0" * 12
    for index, text in lines:
        data += b"\xff" * 4 + struct.pack(f"{order}HH", index, size) + text + b"\0"
        data += b"\0" * ((12 - len(data)) % 16)
    return data


def xdvdfs_image(path: Path, name: bytes, content: bytes) -> Path:
    """Write a minimal one-file XDVDFS disc image at path."""
    image = bytearray(34 * SECTOR + len(content) + SECTOR)
    descriptor = memoryview(image)[32 * SECTOR:33 * SECTOR]
    descriptor[:20] = descriptor[-20:] = b"MICROSOFT*XBOX*MEDIA"
    struct.pack_into("<II", descriptor, 20, 33, SECTOR)
    record = struct.pack("<HHIIBB", 0, 0, 34, len(content), 0x20, len(name)) + name
    image[33 * SECTOR:33 * SECTOR + len(record)] = record
    image[34 * SECTOR:34 * SECTOR + len(content)] = content
    path.write_bytes(image)
    return path


def iso9660_image(path: Path, name: bytes, content: bytes) -> Path:
    """Write a minimal one-file ISO 9660 disc image at path."""
    both = lambda value, width: value.to_bytes(width, "little") + value.to_bytes(width, "big")

    def record(raw_name: bytes, sector: int, size: int, flags: int = 0) -> bytearray:
        out = bytearray(33 + len(raw_name) + (len(raw_name) % 2 == 0))
        out[0] = len(out)
        out[2:10], out[10:18], out[25], out[28:32] = both(sector, 4), both(size, 4), flags, both(1, 2)
        out[32], out[33:33 + len(raw_name)] = len(raw_name), raw_name
        return out

    sectors = 21 + max(1, -(-len(content) // SECTOR))
    image = bytearray(sectors * SECTOR)
    descriptor = memoryview(image)[16 * SECTOR:17 * SECTOR]
    descriptor[:7] = b"\x01CD001\x01"
    descriptor[80:88], descriptor[120:124], descriptor[128:132] = both(sectors, 4), both(1, 2), both(SECTOR, 2)
    root = record(b"\0", 20, SECTOR, 2)
    descriptor[156:156 + len(root)] = root
    image[17 * SECTOR:17 * SECTOR + 7] = b"\xffCD001\x01"
    entry = record(name, 21, len(content))
    image[20 * SECTOR:20 * SECTOR + len(entry)] = entry
    image[21 * SECTOR:21 * SECTOR + len(content)] = content
    path.write_bytes(image)
    return path


def tree_snapshot(root: Path) -> dict[str, bytes | None]:
    """Every path under root as {relative_posix_path: bytes or None for folders}."""
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def git_run(repo: Path, *arguments: str, check: bool = True, clean_env: bool = True) -> subprocess.CompletedProcess:
    env = ({k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "WOZMOD_"))}
           | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
              "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
              "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}) if clean_env else None
    return subprocess.run(["git", *arguments], cwd=repo, env=env, check=check, capture_output=True, encoding="utf-8")


def git_commit(repo: Path, message: str, files: dict[str, str] | None = None) -> str:
    if files:
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        git_run(repo, "add", "-A")
        git_run(repo, "commit", "-q", "-m", message)
    else:
        git_run(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git_run(repo, "rev-parse", "HEAD").stdout.strip()


def git_repo(root: Path, files: dict[str, str] | None = None, *, message: str = "base",
             gitignore: str | None = "work/\n") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git_run(root, "init", "-q", "-b", "main")
    git_run(root, "config", "user.email", "test@example.invalid")
    git_run(root, "config", "user.name", "test")
    initial = {}
    if gitignore is not None:
        initial[".gitignore"] = gitignore
    if files:
        initial.update(files)
    if initial and message is not None:
        git_commit(root, message, initial)
    elif initial:
        for name, text in initial.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
    return root


def ppc_immediate(program: bytes, va: int, opcode: int | None = None, *, base: int = 0x82000000) -> int:
    """Decode a big-endian PowerPC 16-bit immediate at va (checking primary opcode when given)."""
    word = struct.unpack_from(">I", program, va - base)[0]
    found, value = word >> 26, word & 0xFFFF
    if opcode is not None:
        assert found == opcode, f"{va:#x} holds {word:#010x}, expected opcode {opcode}"
        return value - 0x10000 * (value >= 0x8000 and opcode != 10)
    if found in (7, 8, 11, 14):
        return value - 0x10000 * (value >= 0x8000)
    return value if found == 10 else word


_X86_REGS = ("eax", "ebx", "ecx", "edx", "esi", "edi", "ebp", "esp")
_X86_PARTS = {
    **{r: (r, 0, 32) for r in _X86_REGS},
    **{f"{c}x": (f"e{c}x", 0, 16) for c in "abcd"},
    **{f"{c}l": (f"e{c}x", 0, 8) for c in "abcd"},
    **{f"{c}h": (f"e{c}x", 8, 8) for c in "abcd"},
    "si": ("esi", 0, 16), "di": ("edi", 0, 16), "bp": ("ebp", 0, 16), "sp": ("esp", 0, 16),
}


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value >> (bits - 1) else value


class X86Machine:
    """Straight-line 32-bit x86 stepper over either an edited PE image or raw code bytes; fails on unknown ops."""

    def __init__(self, image: bytes = b"", layout: dict | None = None, edits: list = (),
                 *, code_bytes: bytes | None = None, code_start: int = 0,
                 memory: dict[int, int] | None = None, regs: dict[str, int] | None = None):
        import capstone
        from capstone import x86

        self.image, self.layout, self.x86 = image, layout, x86
        self.code_bytes, self.code_start = code_bytes, code_start
        self.edited = {va + i: byte for va, _, after in edits for i, byte in enumerate(after)}
        self.md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        self.md.detail = True
        self.regs = {r: 0 for r in _X86_REGS}
        if regs:
            self.regs.update(regs)
        self.memory = {} if memory is None else memory
        self.flags = {"zf": False, "cf": False, "less": False, "sign": False}

    def code(self, va: int, size: int = 16) -> bytes:
        if self.code_bytes is not None:
            off = va - self.code_start
            return self.code_bytes[off:off + size]
        from wozmod.formats import pe

        at = pe.file_offset(self.layout, va)
        return bytes(self.edited.get(va + i, self.image[at + i]) for i in range(size))

    def read(self, addr: int, size: int) -> int:
        return int.from_bytes(bytes(self.memory.get(addr + i, 0) for i in range(size)), "little")

    def write(self, addr: int, size: int, value: int) -> None:
        data = (value & (1 << 8 * size) - 1).to_bytes(size, "little")
        self.memory.update(zip(range(addr, addr + size), data, strict=True))

    def reg(self, name: str) -> int:
        parent, shift, bits = _X86_PARTS[name]
        return self.regs[parent] >> shift & (1 << bits) - 1

    def set_reg(self, name: str, value: int) -> None:
        parent, shift, bits = _X86_PARTS[name]
        mask = (1 << bits) - 1 << shift
        self.regs[parent] = self.regs[parent] & ~mask | (value << shift & mask)

    def address(self, op) -> int:
        mem = op.mem
        base = self.reg(self.md.reg_name(mem.base)) if mem.base else 0
        index = self.reg(self.md.reg_name(mem.index)) * mem.scale if mem.index else 0
        return base + index + mem.disp & 0xFFFFFFFF

    def get(self, op) -> int:
        if op.type == self.x86.X86_OP_REG:
            return self.reg(self.md.reg_name(op.reg))
        if op.type == self.x86.X86_OP_IMM:
            return op.imm & (1 << 8 * op.size) - 1
        return self.read(self.address(op), op.size)

    def put(self, op, value: int) -> None:
        if op.type == self.x86.X86_OP_REG:
            self.set_reg(self.md.reg_name(op.reg), value)
        else:
            self.write(self.address(op), op.size, value)

    def push(self, value: int) -> None:
        self.regs["esp"] -= 4
        self.write(self.regs["esp"], 4, value)

    def run(self, start: int, stop: int | None = None) -> None:
        """Run from start until eip == stop (or until ret when stop is None)."""
        eip = start
        while stop is None or eip != stop:
            [ins] = self.md.disasm(self.code(eip), eip, count=1)
            eip, ops, name = ins.address + ins.size, ins.operands, ins.mnemonic
            if name in ("mov", "movzx"):
                self.put(ops[0], self.get(ops[1]))
            elif name == "movsx":
                self.put(ops[0], _signed(self.get(ops[1]), 8 * ops[1].size))
            elif name == "lea":
                self.put(ops[0], self.address(ops[1]))
            elif name in ("cmp", "sub", "add"):
                a, b = self.get(ops[0]), self.get(ops[1])
                result = a + b if name == "add" else a - b
                signed_a, signed_b = _signed(a, 8 * ops[0].size), _signed(b, 8 * ops[0].size)
                self.flags.update(zf=result & 0xFFFFFFFF == 0, cf=result > 0xFFFFFFFF if name == "add" else b > a,
                                  less=signed_a + signed_b < 0 if name == "add" else signed_a < signed_b,
                                  sign=_signed(result & (1 << 8 * ops[0].size) - 1, 8 * ops[0].size) < 0)
                if name != "cmp":
                    self.put(ops[0], result)
            elif name == "and":
                self.put(ops[0], self.get(ops[0]) & self.get(ops[1]))
            elif name == "or":
                self.put(ops[0], self.get(ops[0]) | self.get(ops[1]))
            elif name == "imul" and len(ops) == 3:
                self.put(ops[0], self.get(ops[1]) * self.get(ops[2]) & 0xFFFFFFFF)
            elif name == "test":
                result = self.get(ops[0]) & self.get(ops[1])
                negative = _signed(result, 8 * ops[0].size) < 0
                self.flags.update(zf=result == 0, cf=False, less=negative, sign=negative)
            elif name == "xor":
                self.put(ops[0], self.get(ops[0]) ^ self.get(ops[1]))
            elif name == "neg":
                self.put(ops[0], -self.get(ops[0]) & 0xFFFFFFFF)
            elif name == "shl":
                self.put(ops[0], self.get(ops[0]) << (self.get(ops[1]) if len(ops) > 1 else 1) & 0xFFFFFFFF)
            elif name == "stc":
                self.flags["cf"] = True
            elif name == "rcr" and (len(ops) == 1 or self.get(ops[1]) == 1):
                value = self.get(ops[0]) | self.flags["cf"] << 8 * ops[0].size
                self.put(ops[0], value >> 1)
                self.flags["cf"] = bool(value & 1)
            elif name in ("shr", "sar"):
                bits = ops[0].size * 8
                value = self.get(ops[0]) if name == "shr" else _signed(self.get(ops[0]), bits)
                self.put(ops[0], value >> (self.get(ops[1]) if len(ops) > 1 else 1))
            elif name == "imul" and len(ops) == 3:
                self.put(ops[0], _signed(self.get(ops[1]), 32) * _signed(self.get(ops[2]), 32))
            elif name == "imul":
                product = _signed(self.regs["eax"], 32) * _signed(self.get(ops[0]), 32)
                self.regs["eax"], self.regs["edx"] = product & 0xFFFFFFFF, product >> 32 & 0xFFFFFFFF
            elif name == "cdq":
                self.regs["edx"] = 0xFFFFFFFF if self.regs["eax"] >> 31 else 0
            elif name == "push":
                self.push(self.get(ops[0]))
            elif name == "pop":
                self.put(ops[0], self.read(self.regs["esp"], 4))
                self.regs["esp"] += 4
            elif name == "leave":
                self.regs["ebp"], self.regs["esp"] = self.read(self.regs["ebp"], 4), self.regs["ebp"] + 4
            elif name == "jmp":
                eip = ops[0].imm
            elif name == "call" and ops[0].type == self.x86.X86_OP_IMM:
                self.push(eip)
                self.run(ops[0].imm)
                eip = self.regs["eip"]
            elif name in ("je", "jne", "jbe", "jb", "jae", "jl", "jge", "jns"):
                zero, carry, less = self.flags["zf"], self.flags["cf"], self.flags["less"]
                taken = {"je": zero, "jne": not zero, "jbe": zero or carry, "jb": carry, "jae": not carry, "jl": less,
                         "jge": not less, "jns": not self.flags["sign"]}[name]
                eip = self.get(ops[0]) if taken else eip
            elif name == "ret" and stop is None:
                self.regs["eip"] = self.read(self.regs["esp"], 4)
                self.regs["esp"] += 4 + (self.get(ops[0]) if ops else 0)
                return
            elif name != "nop":
                raise AssertionError(f"{ins.address:#x}: {name} {ins.op_str} is outside this machine")


def event_file(*scenes: list[tuple[int, int, bytes]], order: str = "<", gap: int = 0) -> tuple[bytes, list[int]]:
    """An event file of sub-scenes, each a chain of (type, kind, text) records with one u32 field, the offset of a
    0xFFFFFFFF mask and the text, from the sub-scene start; gap zero bytes sit before each sub-scene. Returns the
    file and the file offset of each text, in order."""
    head = 4 + 4 * len(scenes)
    body, bases, texts = b"", [], []
    for records in scenes:
        body += bytes(gap)
        base, chain, tail = head + len(body), b"", b""
        start = 16 * len(records) + 8
        for i, (kind, sub, text) in enumerate(records):
            chain += struct.pack(f"{order}I4B2BxxI", 16 * (i + 1), kind, sub, 1, 7, 5, 4, start + len(tail))
            texts.append(base + start + len(tail) + 4)
            tail += b"\xff" * 4 + text + b"\0"
        bases.append(base)
        body += chain + struct.pack(f"{order}I4B", 0, 0xFF, 0, 0, 0) + tail
    return struct.pack(f"{order}{len(scenes) + 1}I", len(scenes), *bases) + body, texts


def timed_event(lines: list[tuple[float, float, int, bytes]], length: float, order: str = "<",
               captions: tuple[tuple[float, bytes], ...] = ()) -> bytes:
    """One sub-scene: for each (speak tick, clear tick, line index, text) a gate, a speak, a gate and a clear, and for
    each (tick, text) a gate and a place caption, in tick order; then its length and the end record. The line records
    follow the chain, each at an offset 12 past a 16 boundary as the stock files have them."""
    f32, u16, u32 = (lambda v: struct.pack(f"{order}f", v)), (lambda v: struct.pack(f"{order}H", v)), \
        (lambda v: struct.pack(f"{order}I", v))
    events = sorted([(t, 1, i, text) for t, _, i, text in lines] + [(t, 2, 0, b"") for _, t, _, _ in lines]
                    + [(t, 0, 0, text) for t, text in captions])
    base, chain, tail, _texts = 16, [], bytearray(), []
    for tick, what, index, text in events:
        chain.append(("gate", tick))
        chain.append(("speak" if what == 1 else "clear" if what == 2 else "caption", (index, text)))
    chain += [("length", length), ("end", None)]
    sizes = {"gate": 16, "speak": 20, "clear": 8, "caption": 16, "length": 16, "end": 8}
    at = [0]
    for kind, _ in chain:
        at.append(at[-1] + sizes[kind])
    strings = at[-1] + (12 - (base + at[-1]) % 16) % 16
    out = bytearray()
    for n, (kind, value) in enumerate(chain):
        following = at[n + 1] if kind != "end" else 0
        if kind in ("gate", "length"):
            body = bytes([0, 0 if kind == "gate" else 1, 1, 6, 5, 4, 0, 0]) + f32(value)
        elif kind == "clear":
            body = bytes([5, 1, 0, 0])
        elif kind == "end":
            body = bytes([0xFF, 0, 0, 0])
        else:
            index, text = value
            offset = strings + len(tail)
            record = (b"\xff" * 4 + (u16(index) + u16(0) if kind == "speak" else b"") + text + b"\0")
            tail += record + bytes((12 - (base + strings + len(tail) + len(record)) % 16) % 16)
            if kind == "speak":
                body = bytes([5, 5, 2, 4, 8, 5, 4, 0]) + u16(0) + bytes(2) + u32(offset)
            else:
                body = bytes([5, 0, 1, 7, 5, 4, 0, 0]) + u32(offset)
        out += u32(following) + body
        assert len(u32(0) + body) == sizes[kind], kind
    out += bytes(strings - len(out)) + tail
    return u32(1) + u32(base) + bytes(base - 8) + bytes(out)


def ogg_crc(page: bytes) -> int:
    """The Ogg page CRC-32 (polynomial 0x04C11DB7, no reflection)."""
    crc = 0
    for value in page:
        crc ^= value << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc


def kovs(size: int, *, serial: int = 0x53594E54, samples: int = 0, rate: int = 48_000) -> bytes:
    """A KOVS voice record of `size` bytes (90 to 346): one Ogg page holding the Vorbis identification packet and
    zero filler."""
    identification = b"\x01vorbis" + struct.pack("<I", 0) + b"\x01" + struct.pack("<Iiii", rate, 0, 0, 0) + b"\xb8\x01"
    filler = size - 91
    lacing = bytes((30, filler)) if filler >= 0 else bytes((30,))
    page = bytearray(b"OggS\x00\x06" + struct.pack("<QII", samples, serial, 0) + bytes(4) + bytes((len(lacing),)) + lacing + identification + bytes(max(0, filler)))
    struct.pack_into("<I", page, 22, ogg_crc(page))
    for at in range(min(256, len(page))):
        page[at] ^= at
    return b"KOVS" + struct.pack("<Ii", len(page), 0) + bytes(20) + page


def write_stock_archive(folder: Path, stem: str, entries: dict, count: int | None = None) -> None:
    """Write `stem`.BIN and .IDX: an entry is bytes, or a tuple of parts that share one record."""
    records, trailer, body = [], b"", b""
    for ordinal in range(max(entries) + 1 if count is None else count):
        parts = entries.get(ordinal, b"")
        parts = parts if isinstance(parts, tuple) else (parts,)
        if len(parts) == 1:
            records.append((len(parts[0]), 0, 0))
        else:
            records.append((1, sum(len(p) + -len(p) % SECTOR for p in parts), len(trailer)))
            trailer += struct.pack(f"<{len(parts) + 1}I", *map(len, parts), 0)
        body += b"".join(p + bytes(-len(p) % SECTOR) for p in parts)
    (folder / f"{stem}.BIN").write_bytes(body)
    (folder / f"{stem}.IDX").write_bytes(b"".join(struct.pack("<3I", *r) for r in records) + trailer)


def write_ens(folder: Path, entries: dict[int, bytes], count: int | None = None) -> Path:
    """Write a donor linkdata_ens.idx and .lnk (big-endian SM4L index) and return their shared stem."""
    records, body, sector = b"", b"", 0
    for ordinal in range(max(entries) + 1 if count is None else count):
        value = entries.get(ordinal, b"")
        allocation = -(-len(value) // SECTOR)
        records += struct.pack(">4I", sector, allocation, len(value), 0)
        body += value + bytes(-len(value) % SECTOR)
        sector += allocation
    stem = folder / "linkdata_ens"
    stem.with_suffix(".idx").write_bytes(struct.pack(">4sIII", b"SM4L", len(records) // 16, sector, 0) + records)
    stem.with_suffix(".lnk").write_bytes(body)
    return stem


def write_ps2_archive(path: Path, entries: dict[int, bytes], count: int | None = None) -> Path:
    """Write a PSP/PS2-layout archive: header, a (sector, size) pair per member, each member at its own sector."""
    count = max(entries) + 1 if count is None else count
    table = 16 + 8 * count
    sector, index, body = -(-table // SECTOR), b"", b""
    for ordinal in range(count):
        data = entries.get(ordinal, b"")
        index += struct.pack("<II", sector, len(data))
        body += data + bytes(-len(data) % SECTOR)
        sector += -(-len(data) // SECTOR)
    head = struct.pack("<4I", 0x33B59, count, SECTOR, 0) + index
    path.write_bytes(head + bytes(-len(head) % SECTOR) + body)
    return path


def pe_image(size: int, *sections: tuple[bytes, int, int, int, int], image_base: int = 0x400000,
             pe_at: int = 0x80, optional_size: int = 0xE0) -> bytearray:
    """An i386 PE: its header at pe_at, an optional header of optional_size, then (name, vsize, rva, raw_size, raw)."""
    image = bytearray(size)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, pe_at)
    struct.pack_into("<4sHH12xH", image, pe_at, b"PE\0\0", 0x14C, len(sections), optional_size)
    struct.pack_into("<I", image, pe_at + 24 + 28, image_base)
    for i, section in enumerate(sections):
        struct.pack_into("<8sIIII", image, pe_at + 24 + optional_size + 40 * i, *section)
    return image


def stock_game(folder: Path, exe: dict | None = None, linkdata1: dict | None = None, linkdata2: dict | None = None,
               clips: dict | None = None, voice_tail: bytes = b"", clip_order: tuple = ()):
    """Write a small game folder laid out as the stock one, and return the pieces record (install.stock.Recorded) of
    the unchanged folder. Each argument replaces stock pieces in what is written: exe {offset: bytes},
    linkdata1/linkdata2 {entry: bytes or parts}, clips {clip: bytes}; voice_tail is appended to Voice.bin, and
    clip_order lays the clips out in Voice.bin in another order.

    The record: exe spans 0x200 (text) and 0x300 (text, art); LINKDATA1 2 read stored by art, 3 (LZP2) read unpacked
    by text, 1 unread; LINKDATA2 0 read unpacked by voices, 2 only served; Voice.bin clips 0 and 3 read by voices, 1,
    2 and 4 only served. LINKDATA1 4058 is the voice index."""
    import hashlib

    from wozmod.formats.linkdata import encode_lzp2
    from wozmod.install.stock import EXE, VOICE, VOICE_INDEX, Piece, Recorded

    sha = lambda data: hashlib.sha256(data).hexdigest()
    stamp = (0x4AF69DF7, 0x101A000)
    image = bytearray(bytes(range(256)) * 4)
    image[:0x200] = bytes(0x200)
    image[:2], image[0x3C:0x40] = b"MZ", (0x80).to_bytes(4, "little")
    image[0x80:0x86] = b"PE\0\0" + (0x14C).to_bytes(2, "little")
    image[0x88:0x8C] = stamp[0].to_bytes(4, "little")
    image[0x80 + 24 + 56:0x80 + 24 + 60] = stamp[1].to_bytes(4, "little")
    stock_clips = {0: b"clip zero " * 30, 1: b"clip one " * 20, 2: b"clip two " * 10, 3: b"clip three " * 5,
                   4: b"clip four " * 7}
    ld1 = {1: b"unread entry", 2: b"art entry " * 300, 3: encode_lzp2(b"text entry " * 40)}
    ld2 = {0: b"stage script " * 50, 1: b"another unread entry", 2: b"caption schedule"}
    record = Recorded(stamp, (
        Piece(EXE, 0x200, sha(bytes(image[0x200:0x220])), frozenset({"text"}), length=0x20),
        Piece(EXE, 0x300, sha(bytes(image[0x300:0x310])), frozenset({"text", "art"}), length=0x10),
        Piece("LINKDATA1", 2, sha(ld1[2]), frozenset({"art"})),
        Piece("LINKDATA1", 3, sha(ld1[3]), frozenset({"text"}), decoded_sha256=sha(b"text entry " * 40)),
        Piece("LINKDATA2", 0, sha(ld2[0]), frozenset({"voices"}), decoded_sha256=sha(ld2[0])),
        Piece("LINKDATA2", 2, sha(ld2[2]), frozenset(), served=True),
        Piece(VOICE, 0, sha(stock_clips[0]), frozenset({"voices"})),
        Piece(VOICE, 1, sha(stock_clips[1]), frozenset(), served=True),
        Piece(VOICE, 2, sha(stock_clips[2]), frozenset(), served=True),
        Piece(VOICE, 3, sha(stock_clips[3]), frozenset({"voices"})),
        Piece(VOICE, 4, sha(stock_clips[4]), frozenset(), served=True),
    ))
    for offset, value in (exe or {}).items():
        image[offset:offset + len(value)] = value
    folder.mkdir(parents=True, exist_ok=True)
    (folder / EXE).write_bytes(image)
    every, body, where = {**stock_clips, **(clips or {})}, b"", {}
    for clip in clip_order or sorted(every):
        where[clip] = (len(body), len(every[clip]))
        body += every[clip] + bytes(-len(every[clip]) % 16)
    table = b"".join(struct.pack(">II", *where[clip]) for clip in sorted(every))
    write_stock_archive(folder, "LINKDATA1", {**ld1, **(linkdata1 or {}),
                                              VOICE_INDEX: struct.pack(">II", len(every), 0) + table}, count=VOICE_INDEX + 1)
    write_stock_archive(folder, "LINKDATA2", {**ld2, **(linkdata2 or {})})
    (folder / VOICE).parent.mkdir(parents=True, exist_ok=True)
    (folder / VOICE).write_bytes(body + voice_tail)
    return record


def speech_model(folder: Path, monkeypatch) -> Path:
    """A stand-in speech model folder (voices.phones.MODEL) that passes the installer's check."""
    import hashlib

    from wozmod.voices import phones

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model").write_bytes(b"model")
    monkeypatch.setattr(phones, "MODEL", {"model": (5, hashlib.sha256(b"model").hexdigest())})
    return folder


def separator_model(folder: Path, monkeypatch) -> Path:
    """A stand-in Dream voice model folder (voices.separation.MODEL) that passes the installer's check."""
    import hashlib

    from wozmod.voices import separation

    library = separation.runtime(folder)
    library.parent.mkdir(parents=True, exist_ok=True)
    library.write_bytes(b"library")
    (folder / "model").write_bytes(b"model")
    monkeypatch.setattr(separation, "MODEL", {"model": (5, hashlib.sha256(b"model").hexdigest())})
    return folder


def fake_step_keys(monkeypatch, keys: dict | None = None) -> dict:
    """Give the installer fixed step keys (and no movies), so a synthetic install neither parses the source for them
    nor reads data/movies.json; change the returned dict's keys to make a step look changed."""
    from wozmod.install import step_keys, steps

    keys = keys if keys is not None else {step: {"key": f"{step} key", "parts": {"mod": step}} for step in steps.STEPS}
    monkeypatch.setattr(step_keys, "keys", lambda root=None, toolchain=None, lettering=None: {s: dict(k) for s, k in keys.items()})
    monkeypatch.setattr(step_keys, "movie_keys", lambda: {})
    return keys
