"""Compile the same officer, animation and model pointers used by the art step."""
import json
from wozmod import resources


def grip_index() -> str:
    path = resources.root() / "data/art/musou/index.json"
    rows = []
    for name, (slot, key, action, first, choices) in json.loads(path.read_text(encoding="utf-8")).items():
        count = max(clip for _, clip, _ in choices) + 1
        follow = json.loads((path.parent / name).read_text(encoding="utf-8")).get("follow")
        next_action = follow["action"] if follow else 0
        stride = count - first if follow else 0
        parts = []
        for tier, clip, attachments in choices:
            if not (1 <= tier <= 4 and first <= clip < first + 4 and 1 <= len(attachments) <= 4):
                raise ValueError(f"Invalid True Musou fit for slot {slot}")
            ids = ", ".join(str(model | socket << 16) for model, socket in attachments)
            parts.append(f"[{tier-1}] = {{{clip}, {len(attachments)}, {{{ids}}}}}")
        rows.append(f"[{slot}] = {{{key}, {action}, {count + stride}, {next_action}, {stride}, {{{', '.join(parts)}}}}}")
    return "#define MUSOU_INDEX " + ", ".join(rows)
