"""Behavioral checks for fixed runtime edit assembly."""

from __future__ import annotations

import os
import re
import shutil
import struct
from pathlib import Path

import pytest

from wozmod.formats import pe
from wozmod.runtime import runtime_edits


def test_assembled_calls_use_each_instruction_end_for_rel32() -> None:
    assert runtime_edits.assembled(0x1000, b"\x90\x90", 0x2000, b"\x90", 0x0800) == bytes.fromhex(
        "9090 e8f90f0000 90 e8f3f7ffff"
    )


def test_detour_does_not_pad_past_the_overwritten_stock_span() -> None:
    assert runtime_edits.detour(0x1000, b"\x90" * 7, 0x2000, 0x1007, b"\x50", 0x3000) == [
        (0x1000, b"\x90" * 7, bytes.fromhex("e9fb0f0000 9090")),
        (0x2000, b"\xcc" * 11, bytes.fromhex("50 e8fa0f0000 e9fcefffff")),
    ]


@pytest.mark.parametrize(("rows", "moving_fix", "count", "value_stop", "default"),
                         [(1, False, 7, 5, 6), (2, False, 8, 6, 7), (1, True, 8, 6, 7), (2, True, 9, 7, 8)])
def test_settings_rows_does_not_leave_default_at_the_old_index(
    rows: int, moving_fix: bool, count: int, value_stop: int, default: int,
) -> None:
    """Bug: a release build keeps a cursor slot for a compiled-out row (moving camera fix): an empty row."""
    edits = runtime_edits.settings_rows(rows, moving_fix)
    assert [(va, len(stock), len(patched)) for va, stock, patched in edits] == [
        (0x475B20, 7, 7), (0x56B91C, 2, 2), (0x56B2ED, 17, 17), (0x56B60B, 3, 3), (0x56B750, 3, 3),
        (0x56B7E4, 3, 3), (0x56B806, 3, 3), (0x56B86A, 19, 19), (0x56B8AB, 19, 19),
    ]
    assert [edits[index][2][position] for index, position in [(2, 1), (3, 2), (4, 2), (5, 2), (6, 2)]] == [
        count, value_stop, value_stop, default, default,
    ]


@pytest.mark.skipif(os.environ.get("WOZMOD_AUDIO") != "1" or not shutil.which("ffmpeg")
                    or not os.environ.get("WOZMOD_DONORS") or not os.environ.get("WOZMOD_GAME"),
                    reason="set WOZMOD_AUDIO=1, WOZMOD_DONORS and WOZMOD_GAME, with ffmpeg")
def test_sound_pool_holds_every_english_effect_bank_on_top_of_the_stock_ones(tmp_path, built) -> None:
    """Bug: SE.bin's pool size is too small for the banks a real stage loads, so its officers fight without a shout;
    or it counts banks no battle holds together, which fills the memory the game needs. A stage places officers by
    their number in the cast table, whose byte +5 is the type that picks the bank (0x5132D2)."""
    from wozmod.formats.linkdata import moz_entries
    from wozmod.formats.shouts import OFFICER_BANKS, SE_BANKS, TEAM_OFFICERS, moz_se_banks

    game = Path(os.environ["WOZMOD_GAME"])
    cast, seidx, se = moz_entries(game / "LINKDATA1.BIN", game / "LINKDATA1.IDX", [65, 4056, 4057]).values()
    stages = moz_entries(game / "LINKDATA2.BIN", game / "LINKDATA2.IDX", list(range(144)))
    bank = (built("voices", tmp_path) / "out/wozmod/voice/SE.bin").read_bytes()
    pool, = struct.unpack_from("<I", bank, 4 + 16 * SE_BANKS)
    block = lambda size: (size + 16 + 15) // 16 * 16 if size else 0
    growth = {}
    for b, (header, data) in enumerate(moz_se_banks(seidx, se)):
        _, header_size, _, data_size = struct.unpack_from("<4I", bank, 4 + 16 * b)
        english = block(header_size) + block(data_size) if data_size else 0
        growth[b] = max(0, english - block(len(header)) - block(len(data)))
    people = struct.unpack_from("<I", cast)[0]
    resident = sum(size for b, size in growth.items() if b not in OFFICER_BANKS)

    needs = {}
    for number, stage in stages.items():
        squads = struct.unpack_from("<I", stage, 4)[0]
        count, = struct.unpack_from("<I", stage, squads)
        placed = {struct.unpack_from("<H", stage, squads + 16 + 32 * k + field)[0]
                  for k in range(count - 2) for field in (0, 0x14)}
        banks = {cast[4 + 36 * who + 5] + 9 for who in placed if who < people} & set(OFFICER_BANKS)
        team = sorted((growth[b] for b in OFFICER_BANKS if b not in banks), reverse=True)[:TEAM_OFFICERS]
        needs[number] = resident + sum(growth[b] for b in banks) + sum(team)
    assert SE_BANKS == len(growth)
    assert max(needs.values()) <= pool < sum(growth.values()), (hex(pool), max(needs, key=needs.get))


def _options_byte_after(code: bytes, value: int) -> int:
    """The options byte after a patched sequence's leading byte operations: and/or al, imm8 (24, 0C) on the byte in
    al, or and/or r/m8, imm8 (80 /4, 80 /1 with a SIB and disp32) on the byte in memory. Stops at anything else."""
    at = 0
    while at < len(code):
        if code[at] in (0x24, 0x0C):
            value = value & code[at + 1] if code[at] == 0x24 else value | code[at + 1]
            at += 2
        elif code[at] == 0x80 and code[at + 1] in (0xA4, 0x8C):
            value = value & code[at + 7] if code[at + 1] == 0xA4 else value | code[at + 7]
            at += 8
        else:
            break
    return value


def test_new_saves_and_controller_default_start_the_horizontal_camera_at_standard() -> None:
    """Bug: a new save or the Controller page's DEFAULT leaves CAMERA - HORIZONTAL at the stock INVERSE (bit 0x1
    clear), sets the vertical bit (0x2) instead, misses player 2, or DEFAULT also changes the other options."""
    edits = {va: after for va, _, after in runtime_edits.STANDARD_CAMERA}
    caves = {site: edits[site + 5 + struct.unpack_from("<i", edits[site], 1)[0]] for site in (0x47544C, 0x475468)}
    wrong = []
    for value in range(256):
        for site, cave in caves.items():
            if _options_byte_after(cave, value) != (value & 0xF8) | 0x01:
                wrong.append((hex(site), value))
        if _options_byte_after(edits[0x570C98], value) != value | 0x01:
            wrong.append(("default", value))
    assert not wrong[:4]


def test_sync_frame_polls_input_after_present_and_limiter_return() -> None:
    """Bug: frame sync leaves the early 0x5ADE90 call live (polling twice or still before Present/limiter), shifts
    the tail jump or cave rel32 base so 0x5CB040 or 0x5ADE90 is skipped or jumped into mid-instruction, or clobbers
    true_rate's branch at 0x5D999E."""
    edits = {va: (before, after) for va, before, after in runtime_edits.SYNC_INPUT_AFTER_PRESENT}
    nop_before, nop_after = edits[0x5D992A]
    assert nop_before[0] == 0xE8 and 0x5D992A + 5 + struct.unpack_from("<i", nop_before, 1)[0] == 0x5ADE90
    assert nop_after == b"\x90" * 5
    tail_before, tail_after = edits[0x5D99B1]
    assert tail_before[:5] == bytes.fromhex("b968457a00")
    assert tail_before[5] == 0xE9 and 0x5D99B6 + 5 + struct.unpack_from("<i", tail_before, 6)[0] == 0x5CB040
    cave = 0x5D99B1 + 5 + struct.unpack_from("<i", tail_after, 1)[0]
    assert tail_after[0] == 0xE9 and tail_after[5:] == b"\x90" * 5
    cave_before, cave_after = edits[cave]
    assert cave_before == b"\xcc" * 15
    assert cave_after[:5] == bytes.fromhex("b968457a00")
    assert cave_after[5] == 0xE8 and cave + 10 + struct.unpack_from("<i", cave_after, 6)[0] == 0x5CB040
    assert cave_after[10] == 0xE9 and cave + 15 + struct.unpack_from("<i", cave_after, 11)[0] == 0x5ADE90


def test_xbox_defaults_bind_each_camera_action_to_its_right_stick_half() -> None:
    """Bug: an edit lands on a neighbouring push (the flag's, a shifted offset) that holds the same stock byte, or
    swaps a direction, so a camera action stays unbound or turns the wrong way; read back by setter call target.
    Actions 17-20 are Camera Up, Down, Left and Right. Direction 1 keeps the negative half; axis 4 is the right stick's
    Y, axis 3 its X (lRx copied into lRz)."""
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    stock = exe.read_bytes()
    layout = pe.layout(stock)
    start, end = 0x5E378D, 0x5E3891
    code = bytearray(stock[pe.file_offset(layout, start):pe.file_offset(layout, end)])
    for va, before, after in runtime_edits.PAD_CAMERA:
        assert code[va - start:va - start + len(before)] == before
        code[va - start:va - start + len(after)] = after
    setter = {0x5E3D10: "action", 0x5E3E50: "axis", 0x5E3E00: "direction", 0x5E3E20: "index"}
    bindings: dict[int, dict[str, int]] = {}
    for at in range(len(code) - 4):
        target = start + at + 5 + struct.unpack_from("<i", code, at + 1)[0]
        if code[at] != 0xE8 or target not in setter:
            continue
        if setter[target] == "action":
            action = code[at - 3]
            bindings[action] = {}
        else:
            bindings[action][setter[target]] = struct.unpack("b", code[at - 3:at - 2])[0]
    assert bindings == {
        17: {"axis": 1, "direction": 1, "index": 4},
        18: {"axis": 1, "direction": 0, "index": 4},
        19: {"axis": 1, "direction": 1, "index": 3},
        20: {"axis": 1, "direction": 0, "index": 3},
    }



def _run(code: bytes, at: int):
    """Walk straight-line code: its instructions other than push imm and add esp, imm, each [esp+n] in them made
    relative to esp at the start; each call's target and the value it finds at [esp]; and where it jumps, with esp's
    offset there (None when it runs off the end, and the offset at the end)."""
    import capstone

    x86, depth, stack, ops, calls = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32), 0, {}, [], []
    for i in x86.disasm(code, at):
        text = f"{i.mnemonic} {i.op_str}"
        if i.mnemonic == "push" and re.fullmatch(r"(0x)?[0-9a-f]+", i.op_str):
            depth -= 4
            stack[depth] = int(i.op_str, 0)
        elif i.mnemonic == "add" and i.op_str.startswith("esp, "):
            depth += int(i.op_str[5:], 0)
        elif i.mnemonic == "jmp":
            return ops, calls, (int(i.op_str, 0), depth)
        else:
            if i.mnemonic == "call":
                calls.append((int(i.op_str, 0), stack.get(depth)))
            ops.append(re.sub(r"\[esp(?: \+ ((?:0x)?[0-9a-f]+))?\]",
                              lambda m: f"[esp{int(m[1] or '0', 0) + depth:+}]", text))
    return ops, calls, (None, depth)


@pytest.mark.parametrize("site", [0x536868, 0x582F24], ids=hex)
def test_each_draw_state_reset_runs_the_moved_code_at_its_stack_depth_and_returns_past_it(site) -> None:
    """Bug: the reset's argument left on the stack (or one too many taken off), so the moved [esp+n] reads and the
    function's own cleanup are off by 4; a moved instruction or call dropped; the reset called with another argument;
    or the return lands inside the overwritten span. 1.01 queues 0x58E4D0(0) (1.00's 0x58E370) at both places."""
    edits = {va: (before, after) for va, before, after in runtime_edits.V101_FIXES}
    stock, jump = edits[site]
    cave = site + 5 + struct.unpack_from("<i", jump, 1)[0]
    ops, calls, back = _run(edits[cave][1], cave)
    stock_ops, stock_calls, (_, stock_depth) = _run(stock, site)
    reset = f"call {runtime_edits.DRAW_STATE:#x}"
    assert calls == [*stock_calls, (runtime_edits.DRAW_STATE, 0)]
    assert [op for op in ops if op != reset] == stock_ops
    assert back == (site + len(stock), stock_depth)


def _shape(code: bytes, start: int) -> list[str]:
    """The function's instructions with what moves between versions taken out: a branch inside it as its offset from
    the start, any other address as ADDR."""
    import capstone

    def number(m):
        value = int(m[0], 16)
        return f"+{value - start:#x}" if start <= value < start + len(code) else "ADDR" if value >= 0x400000 else m[0]

    x86 = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    return [re.sub(r"0x[0-9a-f]+", number, f"{i.mnemonic} {i.op_str}") for i in x86.disasm(code, start)]


def test_the_icon_nudge_makes_both_upgrade_skills_panels_as_version_101_draws_them() -> None:
    """Bug: a nudge value other than 1.01's (x +52, first row y 173 and +7), a nudge site missed, or an edit on the
    wrong instruction. Differential: each 1.00 panel function with the nudge applied against the same function in
    the 1.01 exe (0x140 later), instruction by instruction, with moved addresses taken out."""
    pytest.importorskip("capstone")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    update = Path(os.environ.get("WOZMOD_V101_EXE") or "")
    if not exe.is_file() or not update.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder and WOZMOD_V101_EXE to the 1.01 OROCHI_Z.exe")
    images = {name: (image := path.read_bytes(), pe.layout(image)) for name, path in (("1.00", exe), ("1.01", update))}

    def code(name, start, end):
        image, layout = images[name]
        return bytearray(image[pe.file_offset(layout, start):pe.file_offset(layout, end)])

    differ = {}
    for start, end in ((0x527690, 0x5279C0), (0x5279C0, 0x527F60)):
        nudged = code("1.00", start, end)
        for va, before, after in runtime_edits.V101_FIXES:
            if start <= va < end:
                assert nudged[va - start:va - start + len(before)] == before
                nudged[va - start:va - start + len(after)] = after
        ours, theirs = _shape(bytes(nudged), start), _shape(bytes(code("1.01", start + 0x140, end + 0x140)), start + 0x140)
        differ[hex(start)] = [(a, b) for a, b in zip(ours, theirs, strict=True) if a != b]
    assert differ == {"0x527690": [], "0x5279c0": []}


def test_3d_effects_start_at_full_volume_and_lose_only_the_mute_at_max_distance() -> None:
    """Bugs: the issue 11 edit drops DSBCAPS_CTRL3D with the mute (every enemy-side effect then fails its 3D interface
    and goes silent), or leaves DSBCAPS_MUTE3DATMAXDISTANCE set (a unit's hit past 2250 units stays silent on Vista
    and later); the start gain is written as anything but the float 1.0 (an integer 1 reads as a denormal: silence).
    Flag values from dsound.h: CTRL3D 0x10, MUTE3DATMAXDISTANCE 0x20000."""
    capstone = pytest.importorskip("capstone")
    disassembler = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    edits = dict((va, (stock, patched)) for va, stock, patched in runtime_edits.SOUND_3D)
    assert sorted(edits) == [0x67ACF4, 0x72D6A0]
    flags = []
    for code in edits[0x67ACF4]:
        [ins] = disassembler.disasm(code, 0x67ACF4)
        assert (ins.mnemonic, ins.op_str.rsplit(", ", 1)[0]) == ("or", "dword ptr [esp + 0x1c]")
        flags.append(int(ins.op_str.rsplit(", ", 1)[1], 16))
    assert flags == [0x10 | 0x20000, 0x10]
    assert [round(struct.unpack("<f", gain)[0], 6) for gain in edits[0x72D6A0]] == [0.52, 1.0]


def _step_x86(code: bytes, start: int, memory: dict[int, int], regs: dict[str, int]) -> None:
    from synthetic import X86Machine

    machine = X86Machine(code_bytes=code, code_start=start, memory=memory, regs=regs)
    machine.run(start)
    regs.update(machine.regs)


LINK_LIST_BUILD = (0x4A9560, 0x4A963D)  # 0x4A9560 takes ebx = the list wrapper {cell, head, built}


def test_a_path_cell_list_with_no_cell_ends_empty_like_a_cell_with_no_links() -> None:
    """Bugs: the crash at 0x4A96B9, a null cell (a point off the path grid or on an empty slot) that leaves the list
    head as stack garbage; an edit that writes only built, or the head at a wrong offset; a moved push without its pop
    (the function returns to a wrong address). Differential: the patched build on a null cell against the stock build
    on a real cell whose link count is 0, the state the search already handles as an empty list. The stock build on a
    null cell is run too, so the stepper is shown to see the bug."""
    pytest.importorskip("capstone")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    image = exe.read_bytes()
    start, end = LINK_LIST_BUILD
    offset = pe.file_offset(pe.layout(image), start)
    stock = bytes(image[offset:offset + end - start])
    patched = bytearray(stock)
    for va, before, after in runtime_edits.PATH_CELLS:
        assert patched[va - start:va - start + len(before)] == before
        patched[va - start:va - start + len(after)] = after

    wrapper, cell, cell_data, garbage = 0x20000, 0x30000, 0x40000, 0x3F800000

    def build(code: bytes, cell_pointer: int, built: int = 0) -> tuple[int, int, bool]:
        memory: dict[int, int] = {}
        for addr, value in ((wrapper, cell_pointer), (wrapper + 4, garbage), (wrapper + 8, built),
                            (cell, cell_data), (0xFFF00, 0xDEAD0000), (0xFFF04, 0x50000)):
            memory.update(zip(range(addr, addr + 4), value.to_bytes(4, "little"), strict=True))
        memory[cell_data + 0x1D] = 0
        saved = {"ebx": wrapper, "ebp": 0x11111111, "edi": 0x22222222, "esi": 0x33333333}
        regs = {"eax": 0, "ecx": 0, "edx": 0, "esp": 0xFFF00, **saved}
        _step_x86(code, start, memory, regs)
        head, flag = (int.from_bytes(bytes(memory[wrapper + k + i] for i in range(4)), "little") for k in (4, 8))
        kept = {name: regs[name] for name in saved} == saved and regs["esp"] == 0xFFF04 and regs["eip"] == 0xDEAD0000
        return head, flag, kept

    assert build(stock, 0)[:2] == (garbage, 0)
    no_links = build(stock, cell)
    assert no_links == (0, 1, True)
    assert build(bytes(patched), 0) == no_links
    assert build(bytes(patched), cell) == no_links
    assert build(bytes(patched), 0, built=1) == (garbage, 1, True)


def _stock_machine(edits: list):
    from synthetic import X86Machine

    pytest.importorskip("capstone")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    image = exe.read_bytes()
    return X86Machine(image, pe.layout(image), edits)


CONSTANT_BY_INDEX, CONSTANT_BY_NAME, CONSTANT_ELEMENT = 0x6BA0C2, 0x6BA112, 0x6BA172
READ_HANDLE = 0x6B9DF8
CONSTANT_TABLE_METHODS = (0x6B9DF8, 0x6BA62A)


def test_a_shader_constant_handle_leads_back_to_its_constant_at_any_address() -> None:
    """Bugs: the crash at 0x6B9E1C, a constant above 2 GB whose handle reads as a name; a handle that loses a bit of the
    address; a missing constant that gets a handle, or crashes, instead of 0. Every way a handle is made goes through the
    game's own code: a constant by its index, a handle passed as a name, and a constant's element."""
    table, constants, details, out, stack, one_element = 0x20000, 0x21000, 0x22000, 0x23000, 0xFFF00, 1

    def call(function: int, *arguments: int, this: int = 0) -> int:
        machine.regs.update(ecx=this, esp=stack - 4 * len(arguments) - 4)
        for i, value in enumerate((0xDEAD0000, *arguments)):
            machine.write(machine.regs["esp"] + 4 * i, 4, value)
        machine.run(function)
        assert (machine.regs["eip"], machine.regs["esp"]) == (0xDEAD0000, stack)
        return machine.regs["eax"]

    for address in (0x00C01230, 0x7FFFFFFC, 0x80000000, 0x95449034, 0xFFFEFFF0):
        machine = _stock_machine(runtime_edits.SHADER_HANDLES)
        machine.write(table + 0x14, 4, constants)
        machine.write(table + 0x18, 4, 1)
        machine.write(constants, 4, address)
        machine.write(address + 0x18, 4, details)
        machine.write(details + 8, 2, one_element)

        handle = call(CONSTANT_BY_INDEX, table, 0, 0)
        assert call(READ_HANDLE, handle, out, this=table) == 0
        assert machine.read(out, 4) == address
        assert call(CONSTANT_BY_NAME, table, 0, handle) == handle
        assert call(CONSTANT_ELEMENT, table, handle, 0) == handle
        assert (call(CONSTANT_BY_INDEX, table, 0, 1), call(CONSTANT_ELEMENT, table, handle, 1)) == (0, 0)


def test_every_shader_constant_method_reads_the_new_handles() -> None:
    """Bug: one of the constant table's methods still negates a handle (a setter left out of the list), so it writes
    through a wrong address."""
    machine = _stock_machine(runtime_edits.SHADER_HANDLES)
    start, end = CONSTANT_TABLE_METHODS
    assert [hex(i.address) for i in machine.md.disasm(machine.code(start, end - start), start) if i.mnemonic == "neg"] == []


def test_a_new_line_list_above_2_gb_holds_no_lines() -> None:
    """Bug: the crash at 0x5B34B3 in the title's demo battle, a new line list above 2 GB that its reader counts as about
    50 million lines. The game's own code makes the list and counts it."""
    machine = _stock_machine(runtime_edits.LINE_LIST)
    scene, room, first_line = 0x20000, 0x4000, 0x95449000
    machine.regs.update(eax=first_line, esi=scene + 0x5630, edi=room)
    machine.run(0x5B9DF1, stop=0x5B9E0A)
    assert machine.read(scene + 0x5634, 4) == first_line + room
    machine.regs["ecx"] = scene
    machine.run(0x5B348B, stop=0x5B34A5)
    assert machine.regs["eax"] == 0


SHOTS, SHOT_BYTES, NEXT_SLOT = 0x9D12D8, 0x128, 0x9D1274
END_SHOTS_OF_ESI, ALL_ENDED = 0x46759B, 0x4675C9
START_SHOT, PLAY_SHOT_SOUND = 0x42B290, 0x42A3A0
STORE_ATTACK_SHOOTER_AND_LIVE_BIT = bytes.fromhex("8b442404 8b4c2408 898890000000 8b4c2414 8988a8000000 8088bc00000001 c3")
OUTSIDE_THE_MACHINE = [(START_SHOT, b"", STORE_ATTACK_SHOOTER_AND_LIVE_BIT), (PLAY_SHOT_SOUND, b"", b"\xc3"),
                       (0x42A1B7, b"", b"\x90" * 2), (0x42A20C, b"", b"\x90" * 6)]


class _Shots:
    """The game's 64 shot slots, and one shooter whose attack 1 starts attack 2 as it ends."""

    def __init__(self, edits: list, cursor: int, live: list[int]):
        self.machine = _stock_machine([*edits, *OUTSIDE_THE_MACHINE])
        self.shooter, table, body = 0x20000, 0x30000, 0x40000
        self.first, self.second = (table + 0x10 + 0x58 * attack for attack in (1, 2))
        put = self.machine.write
        put(0x7C8E50, 4, table)
        put(self.shooter + 0x18CC, 4, body)
        put(body + 0x18, 4, 1)
        put(self.first + 0x38, 4, 2)
        put(self.first + 0x4E, 2, 2)
        for attack in (self.first, self.second):
            put(attack + 0x54, 2, 0xFFFF)
        for slot in live:
            put(SHOTS + slot * SHOT_BYTES + 0x90, 4, self.first)
            put(SHOTS + slot * SHOT_BYTES + 0xA8, 4, self.shooter)
            put(SHOTS + slot * SHOT_BYTES + 0xBC, 4, 1)
        put(NEXT_SLOT, 4, cursor)
        self.machine.regs.update(esp=0xFFF00, esi=self.shooter)

    def flying(self) -> dict[int, tuple[int, int]]:
        """The attack and the flags of each slot in use."""
        slots = [(slot, SHOTS + slot * SHOT_BYTES) for slot in range(64)]
        read = self.machine.read
        return {slot: (read(at + 0x90, 4), read(at + 0xBC, 4)) for slot, at in slots if read(at + 0xBC, 4)}


@pytest.mark.parametrize("next_slot", [3, 12, 63])
def test_a_character_who_leaves_leaves_no_shot_behind(next_slot: int) -> None:
    """Bug: the crash at 0x41A73A, a shot whose shooter is gone: his first shot, in slot 12, starts the next one in a
    slot the pass has left behind."""
    shots = _Shots(runtime_edits.SHOTS_END, next_slot, live=[12, 40])
    stack = shots.machine.regs["esp"]
    shots.machine.run(END_SHOTS_OF_ESI, stop=ALL_ENDED)
    assert shots.flying() == {}
    assert (shots.machine.regs["esi"], shots.machine.regs["esp"]) == (shots.shooter, stack)


def test_a_shot_that_ends_starts_the_next_in_another_slot() -> None:
    """Bugs: the stack overflow at 0x42BA00, a shot in the slot the game hands out next, which ends itself for its own
    next shot, and so on; an ended slot that stays reserved, so the game runs out of them."""
    shots = _Shots(runtime_edits.SHOTS_END, cursor=12, live=[12])
    shots.machine.push(SHOTS + 12 * SHOT_BYTES)
    shots.machine.push(0xDEAD0000)
    shots.machine.run(0x42BA00)
    assert shots.flying() == {13: (shots.second, 1)}
    assert (shots.machine.regs["eip"], shots.machine.regs["esi"]) == (0xDEAD0000, shots.shooter)


def test_every_draw_that_sets_no_fog_colour_gets_zeros_after_its_shader() -> None:
    """Bugs: the yellow sky, a draw that keeps the constant the last shader left (a redirect to a wrong address, zeros
    sent to another register, or sent before the bind flushes the draws still queued); a wrapper that loses the
    renderer or leaves the stack uneven for the draw it returns to."""
    renderer, device, methods, shader, stack = 0x20000, 0x21000, 0x22000, 0x23000, 0xFFF00
    log, set_constants = 0x24000, 0x5F6000
    record_bind = b"\x89\x0d" + struct.pack("<I", log) + bytes.fromhex("8b442404 a3") + struct.pack("<I", log + 4) \
        + bytes.fromhex("31c0 31c9 31d2 c20400")
    record_constants = b"".join(
        bytes([0x8B, 0x44, 0x24, 4 + 4 * i, 0xA3]) + struct.pack("<I", log + 8 + 4 * i) for i in range(4)) \
        + b"\xa1" + struct.pack("<I", log + 4) + b"\xa3" + struct.pack("<I", log + 24) + bytes.fromhex("c21000")
    seen = {}
    for site in runtime_edits.BINDS_WITHOUT_FOG_COLOUR:
        machine = _stock_machine([*runtime_edits.FOG_COLOUR, (runtime_edits.BIND_PIXEL_SHADER, b"", record_bind),
                                  (set_constants, b"", record_constants)])
        machine.write(renderer + 0xC8, 4, device)
        machine.write(device, 4, methods)
        machine.write(methods + 0x1B4, 4, set_constants)
        machine.regs.update(ecx=renderer, esi=0x1234, esp=stack - 4)
        machine.write(stack - 4, 4, shader)
        machine.run(site, stop=site + 5)
        seen[hex(site)] = ([machine.read(log + 4 * i, 4) for i in range(7)], machine.regs["esi"], machine.regs["esp"])
    wanted = ([renderer, shader, device, 0, runtime_edits.NO_FOG_COLOUR, 1, shader], 0x1234, stack)
    assert {site: result for site, result in seen.items() if result != wanted} == {}
