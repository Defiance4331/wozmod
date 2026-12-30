"""Stable on-disk identifiers and public wording shared by the runtime, setup and release probes."""

import json
import struct

MAGIC = 0x574F5A02
PREVIOUS = 0x574F5A01
ROW = struct.Struct("<16I")
TIMELINE_END = 400
SIZE = (TIMELINE_END + 1) * ROW.size
PHASES = {
    "CHECKING": "Checking the installation",
    "REFUSED": "wozmod could not start. No patches were applied.",
    "APPLYING": "Startup stopped while applying patches. Changes may be incomplete.",
    "RESTORED": "Patching failed. The original game code is intact.",
    "ACTIVE": "wozmod started",
    "UNSAFE": "Patching failed and changes could not be restored. Restart the game.",
}
REASONS = {
    "GUARDS": "The mod's compatibility checks are damaged. Reinstall wozmod.",
    "VERSION": "Unsupported game version. Restore the original version 1.00 executable.",
    "CONFLICT": "Game code differs from the original. Restore the original executable.",
    "MANIFEST": "The install record is missing or damaged. Run setup again.",
    "MISSING": "Installed files are missing or inaccessible. Run setup again.",
    "TABLE": "The text table is missing or damaged. Run setup again.",
    "GLYPHS": "The font data is missing or damaged. Run setup again.",
    "ART": "The menu artwork is missing or damaged. Run setup again.",
    "PROMPTS": "Controller icons are missing or damaged. Run setup again.",
    "VOICE": "Voice data is missing or damaged. Run setup again.",
    "SLOTS": "Voice slots are missing or damaged. Run setup again.",
    "GAINS": "Volume data is missing or damaged. Run setup again.",
    "LIPS": "Lip timing data is missing or damaged. Run setup again.",
    "EFFECTS": "Sound effects data is missing or damaged. Run setup again.",
    "MEMORY": "Memory allocation failed during setup of the game.",
    "TIMING": "Frame rate preparation failed.",
    "PATCH": "The game could not apply all changes.",
}
WARNINGS = {
    "LOG_ON": "Private developer logging is enabled. Keep the raw log private.",
    "LOG_FAILED": "Requested developer logging was unavailable.",
    "GRAPHICS": "The system graphics library could not start.",
    "DEVICE": "Graphics device creation failed.",
    "HOOK": "A graphics feature could not be enabled.",
    "WINDOW": "The borderless window could not be created.",
    "AUDIO": "Audio adjustment was unavailable. The game used its own mix.",
    "STREAM": "A sound stream used the game's original mix.",
    "PAD_LIBRARY": "The controller library was unavailable.",
    "PAD_LIST": "Controller detection failed.",
    "PAD_OPEN": "A controller could not be opened.",
    "RATE": "A frame rate change failed. The previous rate was retained.",
    "ICONS": "Controller icons could not be changed.",
    "GRAPHICS_API": "The system graphics library lacks Direct3DCreate9.",
    "SOLDIERS": "A distant soldier rendering feature failed.",
    "RESTORE": "The game could not safely restore a failed change.",
}
GROUPS = (
    "game patches",
    "memory and audio",
    "game hooks",
    "display and interface",
    "rendering and gameplay",
    "frame rate",
)
OPERATIONS = (
    "allocating memory",
    "accessing memory",
    "checking changes",
    "synchronizing code",
    "restoring permissions",
    "undoing changes",
)
FEATURES = (
    "core",
    "served entries",
    "True Musou grips",
    "English text",
    "English voices",
    "Game Settings rows",
    "field of view",
    "controllers",
    "frame rate",
    "sharp menu art",
    "display sizes",
    "English movies",
    "the version 1.01 fixes",
    "3D sound voices",
    "allied attacks on enemy commanders",
    "path cell lists",
    "memory above 2 GB",
    "the game's heap",
    "ends of shots",
    "shadow map",
    "scene queues",
    "fog colour",
    "motion sampling",
    "older skeleton",
    "ground rings",
    "effect batches",
    "scenery outside the view",
    "sky and bloom drawing",
    "character animation and math",
    "distant soldiers",
    "squads on the field",
    "whom a squad fights",
    "battle visibility",
    "additional soldiers",
    "weapon texture slots",
    "sound headroom",
    "volume options",
    "moving camera fix",
    "test harness",
)


def header() -> str:
    """Generate the runtime's identifiers in the same order as the reader. Append new names only."""
    lines = [f"#define INCIDENT_MAGIC {MAGIC}u"]
    for name, mapping in (
        ("phase", PHASES),
        ("reason", REASONS),
        ("warning", WARNINGS),
    ):
        if name != "phase" and len(mapping) > 32:
            raise ValueError(f"too many {name} flags")
        for i, key in enumerate(mapping):
            value = i + 1 if name == "phase" else 1 << i
            lines.append(f"#define {name.upper()}_{key} {value}u")
        lines.append(
            f"static const char *const {name}_names[] = {{"
            + ", ".join(map(json.dumps, mapping.values()))
            + "};"
        )
    for name, labels in (("group", GROUPS), ("operation", OPERATIONS)):
        lines.append(
            f"static const char *const {name}_names[] = {{"
            + ", ".join(map(json.dumps, labels))
            + "};"
        )
    if len(FEATURES) > 64 or len(set(FEATURES)) != len(FEATURES):
        raise ValueError("feature identifiers must be unique and fit in two masks")
    lines.append(
        "static const char *const feature_names[] = {"
        + ", ".join(map(json.dumps, FEATURES))
        + "};"
    )
    return "\n".join(lines) + "\n"


def describe(startup, warnings):
    """Describe validated numeric status rows, independently of the process exit."""
    lines = []
    if startup:
        phase, reasons, low, high, missing, operation, error, group = startup[:8]
        if 1 <= phase <= len(PHASES):
            lines.append(list(PHASES.values())[phase - 1])
        lines.extend(
            text for i, text in enumerate(REASONS.values()) if reasons & (1 << i)
        )
        lines.extend(
            f"Affected feature: {name}"
            for i, name in enumerate(FEATURES)
            if (low | high << 32) & (1 << i)
        )
        if missing:
            lines.append(f"Missing files: {missing}")
        if 1 <= operation <= len(OPERATIONS) and 1 <= group <= len(GROUPS):
            lines.append(
                f"Patch failed: {GROUPS[group - 1]}, {OPERATIONS[operation - 1]} (error {error})"
            )
    if warnings and not warnings[0] >> len(WARNINGS):
        lines.extend(
            text for i, text in enumerate(WARNINGS.values()) if warnings[0] & (1 << i)
        )
        if warnings[1]:
            lines.append(f"Graphics error {warnings[1]}")
    return lines


def release_problems(data: bytes, report: str, *, probe=False) -> list[str]:
    """Require a fresh caller-supplied snapshot of a clean English launch or a safe probe refusal."""
    if len(data) != SIZE:
        return ["missing or incomplete recording"]
    rows = list(ROW.iter_unpack(data))

    def valid(index, kind):
        row = rows[index]
        return row[0] and row[0] == row[-1] and row[2] == kind

    if (
        not valid(0, 1)
        or rows[0][0] != 1
        or rows[0][3] != MAGIC
        or not valid(14, 31)
        or not valid(400, 32)
    ):
        return ["invalid startup record"]
    if not valid(9, 10) or valid(8, 9) or valid(15, 22):
        return ["game did not close normally"]
    if not valid(3, 4) or rows[3][3] or rows[3][8] != int(not probe):
        return ["unexpected language or patch state"]
    phase = "REFUSED" if probe else "ACTIVE"
    conflict = 1 << list(REASONS).index("CONFLICT")
    reasons = rows[14][4]
    expected = bool(reasons & conflict) if probe else not reasons
    if not expected or rows[14][3] != list(PHASES).index(phase) + 1:
        return ["unexpected startup result"]
    failures = ("LOG_ON", "LOG_FAILED", "GRAPHICS", "GRAPHICS_API", "RESTORE")
    if rows[400][3] >> len(WARNINGS) or rows[400][3] & sum(
        1 << list(WARNINGS).index(key) for key in failures
    ):
        return ["unexpected logging or system graphics failure"]
    year, month, day, hour, minute, second, ms = rows[0][8:15]
    stamp = f"Started {year:04}-{month:02}-{day:02} {hour:02}:{minute:02}:{second:02}.{ms:03} UTC"
    if not all(
        line in report.splitlines()
        for line in (stamp, PHASES[phase], "Game closed normally")
    ):
        return ["missing or mismatched player report"]
    return []
