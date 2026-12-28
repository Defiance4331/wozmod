"""Runtime wire formats and compiler boundary checks."""

from __future__ import annotations

import hashlib
import os
import re
import struct
import subprocess
from pathlib import Path

import pytest

from synthetic import pe_image
from wozmod.formats import pe
from wozmod.install.stock import EXE, recorded
from wozmod.runtime import build, guards, layout, text_boxes, text_lanes, true_rate
from wozmod.runtime import english_runtime as runtime
from wozmod.runtime import text_table
from wozmod.runtime.latin_font import LATIN_GLYPH
from wozmod.runtime.musou import grip_index
from wozmod.runtime.prompts import PROMPT_SLOTS, STICK_ITEMS
from wozmod.runtime.draw_distance import DRAW_DISTANCE
from wozmod.runtime.runtime_edits import (
    ALLY_ATTACKS, CODE_EDITS, DEPTH_KEY, FOG_COLOUR, FONT_ROUTE, LINE_LIST, LIP_SAMPLE, PAD_CAMERA, PATH_CELLS,
    SAVED_PAD, SCENE_QUEUES, SE_PRECISION, SHADER_HANDLES, SHADOWS_ONCE, SHOTS_END, SOUND_3D, SQUARE_ROOT, STAGE_DUCK,
    STANDARD_CAMERA, SYNC_INPUT_AFTER_PRESENT, UNUSED_MEMORY, V101_FIXES, camp_plate_edits, settings_rows,
)
from wozmod.runtime import camp_plate

REPO = Path(__file__).resolve().parents[1]


def test_missing_latin_glyphs_use_their_distinct_two_byte_surrogates() -> None:
    assert text_table.encode_english("AŌōŪūïZ") == b"A\x84\x40\x84\x41\x84\x42\x84\x43\x84\x44Z"


def test_data_header_keeps_group_lengths_terminator_and_hook_return_flags() -> None:
    """Bugs: an edit record or hook row loses its text-mode group, so the runtime installs it in the wrong mode; the
    guard list exported is not the build's; a headroom hook trims a frame word other than the one holding its volume; a
    volume hook takes the curve of an option byte other than its site's. The return addresses of the widened writes and
    draws are as read in the stock code."""
    image = pe_image(0x1200, (b".fixture", 0x1000, 0x9B000, 0x1000, 0x200), image_base=0x700000)
    edits = [(0, "CODE_EDITS", [(0x79B010, b"abc", b"xyz")]), (1, "settings rows", [(0x79B020, b"de", b"fg")]),
             (2, "settings rows", [(0x79B020, b"de", b"hi")])]
    hooks = [runtime.Hook(0x79B030, b"hello", 7, None, english=True), runtime.Hook(0x79B040, b"later", 8, 4),
             runtime.Hook(0x79B050, b"after", 9, 0, english=True), runtime.Hook(0x79B060, b"world", 10, None)]
    features = [guards.Feature("text", "text", hooks=(7, 9), edits=("CODE_EDITS",)),
                guards.Feature("rows", "rows", hooks=(8, 10), edits=("settings rows",))]
    for va, before, _ in [entry for _, _, group in edits for entry in group]:
        at = 0x200 + va - 0x79B000
        image[at:at + len(before)] = before
    for va, before, *_ in hooks:
        at = 0x200 + va - 0x79B000
        image[at:at + len(before)] = before
    header = runtime.data_header(bytes(image), edits, hooks, b"\x05\x07", (), features)
    assert bytes(layout.c_array("enrt_edits", header)) == (
        b"\0" + struct.pack("<IH", 0x79B010, 3) + b"abcxyz"
        + b"\x01" + struct.pack("<IH", 0x79B020, 2) + b"defg"
        + b"\x02" + struct.pack("<IH", 0x79B020, 2) + b"dehi" + b"\xff"
    )
    assert bytes(layout.c_array("wozmod_guards", header)) == guards.blob(*guards.guard_list(
        bytes(image), edits, hooks, (), features))
    assert bytes(layout.c_array("enrt_widths", header)) == b"\x05\x07"
    assert layout.defines(header) == {"WIDTH_POINTER": 0x79BAC0, "GLYPH_LATIN": LATIN_GLYPH, "WIDE_TEXT": 1024,
                                      **layout.defines("\n".join(text_lanes.c_header())),
                                      "PROMPT_SLOTS": len(PROMPT_SLOTS), "PROMPT_ITEMS": len(PROMPT_SLOTS) + len(STICK_ITEMS),
                                      **{f"HOOK_{h.name}": h.id for h in runtime.HOOKS},
                                      "HEADROOM_FIRST": runtime.HEADROOM[0][0].id, "VOLUME_FIRST": runtime.VOLUME[0][0].id}
    assert [runtime.FRAME_WORDS[i] for i in layout.c_array("headroom_word", header)] == [
        word for _, word in runtime.HEADROOM]
    assert list(layout.c_array("volume_option", header)) == [option for _, option in runtime.VOLUME]
    wide = dict(re.findall(r"enrt_wide_(\w+)\[\] = \{([^}]*)\}", header))
    assert {name: sorted(int(v, 16) for v in values.split(",")) for name, values in wide.items()} == {
        "writes": [0x5851E3, 0x593B55, 0x593B7A, 0x598171, 0x5A1A6A], "reads": [0x593B98, 0x593B98, 0x59818B, 0x5A1AC2]}
    assert re.findall(r"^    \{([^{}]+), \{", header, re.MULTILINE) == [
        "0x79b030, 0, 7, 1, 5", "0x79b040, 4, 8, 2, 5",
        "0x79b050, 0, 9, 3, 5", "0x79b060, 0, 10, 0, 5",
    ]


def test_compiler_gets_every_header_and_the_requested_defines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/usr/bin/" + name)

    def fake_run(command, **kwargs):
        calls.append(command)
        build = Path(kwargs["cwd"])
        assert (build / "enrt_data.h").read_text(encoding="utf-8") == "synthetic header\n"
        assert (build / "english_runtime.c").is_file()
        included = set(re.findall(r'#include "(\w+\.h)"', "".join(
            p.read_text(encoding="utf-8") for p in (REPO / "runtime").iterdir() if p.suffix in (".c", ".h")))) - {"enrt_data.h"}
        assert included and sorted(name for name in included if not (build / name).is_file()) == []
        _fake_compile(command, build, "")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    output = tmp_path / "d3d9.dll"
    runtime.compile_dll(output, "synthetic header\n", ("ENRT_TEST",), cache=False)
    assert output.read_bytes() == b"MZsynthetic-dll"
    assert [(command[0], "-DENRT_TEST" in command) for command in calls] == [("i686-w64-mingw32-gcc", True)]


def _fake_compile(command: list[str], build: Path, ipa_report: str) -> None:
    """What the compiler leaves in its folder: the DLL, and the IPA optimisation report it was asked to write."""
    (report,) = [arg.split("=", 1)[1] for arg in command if arg.startswith("-fopt-info-ipa-optimized=")]
    (build / report).write_text(ipa_report, encoding="utf-8")
    (build / "d3d9.dll").write_bytes(b"MZsynthetic-dll")


def test_a_call_the_compiler_drops_as_unreachable_refuses_the_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Bug: the build misses gcc's report that it made a call unreachable (wrong report file or text), and ships a
    DLL with the call gone, as issue 27's bank reload was: the line is the one gcc 16 wrote for it."""
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/usr/bin/" + name)
    dropped = ("se_resident.h:51:72: optimized: discovered direct call to non-function in "
               "se_reload_other_language.constprop/1165, making it __builtin_unreachable\n")

    def fake_run(command, **kwargs):
        _fake_compile(command, Path(kwargs["cwd"]), "x.c:1:1: optimized: Inlined f into g\n" + dropped)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    with pytest.raises(runtime.RuntimeBuildError, match="non-function in se_reload_other_language"):
        runtime.compile_dll(tmp_path / "d3d9.dll", "synthetic header\n", cache=False)
    assert not (tmp_path / "d3d9.dll").exists()


OPTIONS = {
    "release": ({}, ()),
    "test": ({"log": True, "bootlog": True, "test": True}, ("ENRT_LOG", "ENRT_BOOTLOG", "ENRT_TEST")),
    "moving fix": ({"moving_fix": True}, ("ENRT_MOVING_FIX",)),
}


@pytest.fixture(scope="module")
def stock_builds(tmp_path_factory: pytest.TempPathFactory) -> tuple[bytes, dict[str, tuple[str, tuple[str, ...]]]]:
    """The stock exe, and the header and defines each OPTIONS build of it hands the compiler."""
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    stock = exe.read_bytes()
    assert (len(stock), hashlib.sha256(stock).hexdigest()) == recorded().recorded_from[EXE]
    handed = {}
    with pytest.MonkeyPatch.context() as patch:
        for name, (options, _) in OPTIONS.items():
            patch.setattr(build, "compile_dll", lambda path, header, defines, name=name: handed.update(
                {name: (header, defines)}))
            build.build_dll(exe, tmp_path_factory.mktemp("build") / "d3d9.dll", **options)
    return stock, handed


MINGW = pytest.mark.linux_only("the DLL is assembled with the MinGW cross tools, on the Linux machine that builds a release")


def edit_groups(header: str) -> dict[int, list[tuple[int, bytes, bytes]]]:
    """The header's edits by group, read as the runtime reads them: group, VA, u16 length, stock, patched."""
    data, at, groups = bytes(layout.c_array("enrt_edits", header)), 0, {}
    while data[at] != 0xFF:
        va, size = struct.unpack_from("<IH", data, at + 1)
        groups.setdefault(data[at], []).append((va, data[at + 7:at + 7 + size], data[at + 7 + size:at + 7 + 2 * size]))
        at += 7 + 2 * size
    return groups


def test_every_ground_pass_can_submit_a_full_visibility_grid() -> None:
    """Bug: a list too small for the grid; the ground pass stops at the first failed allocation (stage 53 needed 3,739
    quads in one view)."""
    edits = {va: after for va, _, after in DRAW_DISTANCE}
    for commands in (0x5B7231, 0x5B7250, 0x5B726B):
        count = int.from_bytes(edits[commands], "little")
        assert count >= 96 * 96
        assert layout.DEFINES["GROUND_RING_ROOM"] > count * 4 * 36  # 0x5B8D72 rejects an exact fit
        assert count * 4 <= 65536  # 0x5B8DB2 stores the first vertex in 16 bits


def test_allies_take_the_ordinary_action_branch_against_the_enemy_commander() -> None:
    """Bug: a jump into the middle of the diversion still makes allies sidestep instead of attacking."""
    (site, before, after), = ALLY_ATTACKS
    assert site == 0x447D14
    assert before[0] == 0x75
    assert after == b"\xeb" + before[1:]
    assert site + 2 + struct.unpack("b", after[1:])[0] == 0x447D7A


@MINGW
@pytest.mark.parametrize("variant", OPTIONS)
def test_build_puts_each_edit_list_in_its_text_mode_group(stock_builds, variant: str) -> None:
    """Bugs: a release build keeps the cursor slot of a compiled-out row (MOVING CAMERA FIX); the Japanese text mode (no
    English group) leaves the Xbox defaults without the camera, version 1.01's menu fixes, enemy sounds that mute past
    their max distance, the path search's empty cell lists, the ends of shots, the sky's fog colour, the slower square
    root and lip sample, the second copy of the shadows, or the crashes above 2 GB; an edit outside these lists
    reaches a build; a requested define or its hooks do not reach the compiler. The build also checks each edit and
    hook against the stock bytes it replaces, so a shifted address fails the fixture."""
    options, expected_defines = OPTIONS[variant]
    header, defines = stock_builds[1][variant]
    assert defines == expected_defines
    assert [int(row.split(",")[0], 16) for row in re.findall(r"^    \{([^{}]+), \{", header, re.MULTILINE)] == [
        va for va, *_ in runtime.hook_sites(expected_defines)]
    rows = (options.get("moving_fix", False),)
    lists = {"FONT_ROUTE": (FONT_ROUTE, {0}), "CODE_EDITS": (CODE_EDITS, {0}),
             "one-row settings": (settings_rows(1, *rows), {1}), "two-row settings": (settings_rows(2, *rows), {2}),
             "PAD_CAMERA": (PAD_CAMERA, {1, 2}), "SAVED_PAD": (SAVED_PAD, {1, 2}),
             "STANDARD_CAMERA": (STANDARD_CAMERA, {1, 2}), "SYNC_INPUT_AFTER_PRESENT": (SYNC_INPUT_AFTER_PRESENT, {1, 2}),
             "V101_FIXES": (V101_FIXES, {1, 2}), "SOUND_3D": (SOUND_3D, {1, 2}),
             "PATH_CELLS": (PATH_CELLS, {1, 2}), "SE_PRECISION": (SE_PRECISION, {1, 2}),
             "STAGE_DUCK": (STAGE_DUCK, {1, 2}), "ALLY_ATTACKS": (ALLY_ATTACKS, {1, 2}),
             "SHADER_HANDLES": (SHADER_HANDLES, {1, 2}), "LINE_LIST": (LINE_LIST, {1, 2}), "SHOTS_END": (SHOTS_END, {1, 2}),
             "FOG_COLOUR": (FOG_COLOUR, {1, 2}),
             "SQUARE_ROOT": (SQUARE_ROOT, {1, 2}), "LIP_SAMPLE": (LIP_SAMPLE, {1, 2}),
             "DEPTH_KEY": (DEPTH_KEY, {1, 2}),
             "DRAW_DISTANCE": (DRAW_DISTANCE, {1, 2}), "UNUSED_MEMORY": (UNUSED_MEMORY, {1, 2}),
             "SHADOWS_ONCE": (SHADOWS_ONCE, {1, 2}), "SCENE_QUEUES": (SCENE_QUEUES, {1, 2}),
             "camp plate": (camp_plate_edits(camp_plate.width(camp_plate.stock_plate(Path(os.environ["WOZMOD_GAME"])))),
                            {0})}
    groups = {group: set(edits) for group, edits in edit_groups(header).items()}
    assert {name: {group for group, edits in groups.items() if set(edit_list) <= edits}
            for name, (edit_list, _) in lists.items()} == {name: where for name, (_, where) in lists.items()}
    unlisted = {group: edits - set().union(*(edit_list for edit_list, _ in lists.values()))
                for group, edits in groups.items()}
    assert {group: {(before, after) for _, before, after in edits} for group, edits in unlisted.items()} == {
        0: set(), 1: set(), 2: set()}


_EVERY_FEATURE = guards.features(("ENRT_MOVING_FIX", "ENRT_TEST"))
SYNTHETIC_HEADER = "\n".join([
    f"__declspec(dllexport) const u8 wozmod_guards[] = {{{','.join(map(str, guards.blob(_EVERY_FEATURE, [])))}}};",
    "static const u8 enrt_edits[] = {0xff};",
    *runtime.hook_header(),
    "static const struct site enrt_hooks[] = {{0x5c9fd0, 0, 24, 0, 5, {0x83,0xec,0x1c,0x53,0x55}}};",
    "static const u8 enrt_widths[1] = {24};",
    "#define WIDTH_POINTER 0x79bac0", f"#define GLYPH_LATIN {LATIN_GLYPH}",
    "#define WIDE_TEXT 1024",
    "static const u32 enrt_wide_writes[] = {0};", "static const u32 enrt_wide_reads[] = {0};",
    "#define HEADROOM_FIRST 140", "static const u8 headroom_word[] = {7};",
    "#define VOLUME_FIRST 150", "static const u32 volume_option[] = {0x80151b};",
    "#define PROMPT_SLOTS 1", "#define PROMPT_ITEMS 9", "#define PROMPT_SLOT_LIST 0, 1, 2, 3, 4, 5, 6, 7, 8",
    grip_index(),
    *text_boxes.c_header(), *text_lanes.c_header(), "",
]) + true_rate.header(None, [])


RELEASE, TEST = (), ("ENRT_LOG", "ENRT_TEST")


def compiles(test):
    """Gate a test that runs the MinGW compiler."""
    return pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")(test)


@pytest.fixture(scope="module")
def compiled(tmp_path_factory: pytest.TempPathFactory):
    """compiled(defines): the DLL SYNTHETIC_HEADER compiles to with these defines, compiled once per module."""
    from concurrent.futures import ThreadPoolExecutor

    directory, built = tmp_path_factory.mktemp("runtime-compile"), {}
    variants = (RELEASE, TEST, ("ENRT_MOVING_FIX",))

    def _make(item: tuple[int, tuple[str, ...]]) -> tuple[tuple[str, ...], bytes]:
        idx, defines = item
        output = directory / f"{idx}.dll"
        runtime.compile_dll(output, SYNTHETIC_HEADER, defines)
        return defines, output.read_bytes()

    def dll(defines: tuple[str, ...]) -> bytes:
        if not built and defines in variants:
            with ThreadPoolExecutor(max_workers=len(variants)) as pool:
                built.update(pool.map(_make, enumerate(variants)))
        if defines not in built:
            output = directory / f"{len(built)}.dll"
            runtime.compile_dll(output, SYNTHETIC_HEADER, defines)
            built[defines] = output.read_bytes()
        return built[defines]

    return dll


@compiles
def test_shipped_builds_have_no_compiled_out_settings_row_or_key(compiled) -> None:
    """Bug: a shipped build (release, and test) still draws the MOVING CAMERA FIX settings row, compiled out of
    release 1, or reads or writes its settings.ini key. The ENRT_MOVING_FIX build is the control that the probes see
    them."""
    probes = [b"MOVING CAMERA FIX", "moving_fix".encode("utf-16-le")]
    seen = [[probe in compiled(defines) for probe in probes] for defines in (RELEASE, TEST, ("ENRT_MOVING_FIX",))]
    assert seen == [[False, False], [False, False], [True, True]]


def test_shipped_builds_never_install_the_moving_camera_fix_hook() -> None:
    """Bug: release 1 still installs hook 72 (0x427F61), so the moving camera fix engages although its row is gone
    in release 1. The ENRT_MOVING_FIX build is the control that the probe sees it."""
    shipped = [("ENRT_LOG",), ("ENRT_TEST",), ("ENRT_LOG", "ENRT_TEST"), ()]
    assert [any(va == 0x427F61 for va, *_ in runtime.hook_sites(d)) for d in shipped] == [False] * 4
    assert any(va == 0x427F61 for va, *_ in runtime.hook_sites(("ENRT_MOVING_FIX",)))


@compiles
def test_test_build_keeps_the_harness_mailbox_version_and_size(compiled) -> None:
    """Bug: the runtime's mailbox gains, loses or resizes a field the harness does not mirror, so the harness
    refuses the build or reads every text and quad at the wrong offset."""
    import game_harness
    dll = compiled(TEST)
    at = dll.index(game_harness.TEST_MAGIC)
    assert struct.unpack_from("<2I", dll, at + 16) == (game_harness.TEST_VERSION, game_harness.TEST_SIZE)


@compiles
def test_repeated_dll_builds_do_not_add_wall_clock_timestamps(compiled, tmp_path: Path) -> None:
    runtime.compile_dll(tmp_path / "again.dll", SYNTHETIC_HEADER, TEST, cache=False)
    assert (tmp_path / "again.dll").read_bytes() == compiled(TEST)


@compiles
def test_compiled_dll_strips_compiler_ident_and_debug_sections(compiled) -> None:
    """Bug: the linked DLL keeps .rdata$zzz compiler banners or DWARF debug sections from static runtime libraries,
    making the binary larger and dependent on host toolchain packaging."""
    dll = compiled(RELEASE)
    assert b"GCC:" not in dll and b".debug_" not in dll


def test_dll_cache_reuses_identical_inputs_and_invalidates_on_header_or_define_change(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bug: the DLL cache ignores header or define changes and serves a stale DLL, or never hits on identical inputs."""
    calls = []
    compiler = tmp_path / "fake-gcc"
    compiler.write_bytes(b"gcc")
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(compiler))
    monkeypatch.setenv("WOZMOD_DLL_CACHE", str(tmp_path / "cache"))

    def fake_run(command, **kwargs):
        calls.append(command)
        _fake_compile(command, Path(kwargs["cwd"]), "")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    runtime.compile_dll(tmp_path / "a.dll", "hdr1\n", ("ENRT_TEST",))
    runtime.compile_dll(tmp_path / "b.dll", "hdr1\n", ("ENRT_TEST",))
    assert len(calls) == 1 and (tmp_path / "b.dll").read_bytes() == b"MZsynthetic-dll"
    runtime.compile_dll(tmp_path / "c.dll", "hdr2\n", ("ENRT_TEST",))
    runtime.compile_dll(tmp_path / "d.dll", "hdr1\n", ())
    assert len(calls) == 3


HOOK_IDS = {h.name: h.id for h in runtime.HOOKS}


def _dispatched(function: str) -> set[int]:
    """The case labels of the hook switch in C function ``function``."""
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", layout.SOURCE, flags=re.S)
    body = re.search(rf"^static \w+ {function}\(u32 id,[^)]*\)\n\{{\n(.*?)^\}}", code, re.M | re.S)[1]
    return {HOOK_IDS[label] for label in re.findall(r"\bcase HOOK_(\w+):", body)}


def test_every_hook_a_build_installs_has_a_case_in_the_dispatch_of_its_mode() -> None:
    """Bug: a hook the build installs has no case in the runtime's dispatch for its mode (a new hook whose case was
    never written, a case in the English-only switch for a hook that runs in both modes, or a display case outside
    the ids always() hands to display_hook, or an always() case inside them, which display_hook gets first), so the
    game jumps into the hook and nothing happens."""
    low, high = (HOOK_IDS[name] for name in re.search(
        r"if \(id >= HOOK_(\w+) && id <= HOOK_(\w+)\)\s*return display_hook\(", layout.SOURCE).groups())
    both = {i for i in _dispatched("always") if not low <= i <= high} \
        | {i for i in _dispatched("display_hook") if low <= i <= high}
    english = both | _dispatched("english_hook")
    installed = {(hook.id, hook.english) for defines in (RELEASE, TEST, ("ENRT_MOVING_FIX",))
                 for hook in runtime.hook_sites(defines)}
    assert sorted(hook for hook, english_only in installed if hook not in (english if english_only else both)) == []


def test_scene_command_calls_the_scene_starter_the_games_own_scene_command_calls() -> None:
    """Bug: PLAY_SCENE names a shifted address, so the test-build `scene` command jumps into the middle of a function
    and crashes the game instead of playing the scene."""
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    stock = exe.read_bytes()
    image = pe.layout(stock)
    play_scene = layout.DEFINES["PLAY_SCENE"]
    start, end = 0x4F3020, 0x4F30C1
    code = stock[pe.file_offset(image, start):pe.file_offset(image, end)]
    targets = {start + at + 5 + struct.unpack_from("<i", code, at + 1)[0]
               for at in range(len(code) - 4) if code[at] == 0xE8}
    assert play_scene in targets


INSTRUCTIONS = {"CODE3_WIDE_DRAW": b"\x74\x14", "CODE3_WIDE_MEASURE": b"\x74\x14",
                "WIDE_LAST_DRAW": b"\x83\xf8\x14", "WIDE_LAST_MEASURE": b"\x83\xf8\x14",
                "CODE3_TEXELS": b"\x6a\x3c", "WIDE_TEXELS": b"\x6a\x3c"}


@MINGW
def test_stock_code_the_runtime_writes_is_stock_and_clear_of_every_build_edit(stock_builds) -> None:
    """Bugs: a build edit or hook lands on a site the runtime rewrites itself (a new edit over the ftol call at
    0x5CD69D), so the runtime refuses its display sizes or edge HUD in game; a runtime site's address is shifted off
    the stock bytes it expects, which only the game's log would show; an icon width write lands in another
    instruction."""
    stock, handed = stock_builds
    image = pe.layout(stock)
    writes = layout.runtime_writes()
    wrong = []
    for name, va, expected, _ in writes:
        if expected is None and name in INSTRUCTIONS:
            va, expected = va + 1 - len(INSTRUCTIONS[name]), INSTRUCTIONS[name]
        at = pe.file_offset(image, va)
        if expected is not None and stock[at:at + len(expected)] != expected:
            wrong.append(("not stock", name, hex(va), stock[at:at + len(expected)].hex()))
    for variant, (header, defines) in handed.items():
        spans = [(va, va + len(before)) for edits in edit_groups(header).values() for va, before, _ in edits]
        spans += [(va, va + len(prologue)) for va, prologue, *_ in runtime.hook_sites(defines)]
        spans.append((runtime.WIDTH_POINTER, runtime.WIDTH_POINTER + 4))
        wrong += [(variant, name, hex(va)) for name, va, _, size in writes
                  if any(va < end and start < va + size for start, end in spans)]
    assert wrong == []
