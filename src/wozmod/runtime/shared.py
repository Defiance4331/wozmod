"""The defines the installer's build steps read from the runtime: runtime/shared.h only.

The DLL includes the same file, so the steps and the runtime agree on these values. Nothing else of the runtime's C is
read here: a change to it keeps every install step's key (wozmod.install.step_keys)."""

from __future__ import annotations

import re

from wozmod import resources

SHARED_H = resources.packaged("runtime/shared.h")
_COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_INTEGER = re.compile(r"(-?(?:0x[0-9A-Fa-f]+|\d+))[uU]?")


def without_comments(source: str) -> str:
    """C source with its comments removed."""
    return _COMMENTS.sub("", source)


def c_integer(token: str) -> int | None:
    """The value of a C integer literal (decimal or hex, an optional u suffix), or None for any other token."""
    return int(found[1], 0) if (found := _INTEGER.fullmatch(token)) else None


def _enumerators(source: str) -> dict[str, int]:
    """Every enum constant whose value is an integer literal or counts on from one. The rest are left out."""
    found = {}
    for body in re.findall(r"\benum\s*\w*\s*\{([^{}]*)\}", without_comments(source)):
        value = -1
        for constant in filter(None, map(str.strip, body.split(","))):
            name, _, literal = map(str.strip, constant.partition("="))
            value = c_integer(literal) if literal else None if value is None else value + 1
            if value is not None:
                found[name] = value
    return found


def defines(source: str) -> dict[str, int]:
    """Read every enum constant and every #define whose value is one integer: bare, in parentheses or behind casts
    (``0x1F``, ``(-3)``, ``((void (*)(u32))0x4F4230)``). Those of anything else (an expression, a float, a macro) are
    left out."""
    found = _enumerators(source)
    for name, value in re.findall(r"^[ \t]*#define[ \t]+(\w+)[ \t]+(.*?)[ \t]*$", without_comments(source), re.M):
        literal = re.search(rf"{_INTEGER.pattern}(\)*)$", value)
        if literal is None:
            continue
        head = value[:literal.start()].rstrip()
        if head and (head[-1] not in "()" or head.count("(") != head.count(")") + len(literal[2])):
            continue
        found[name] = int(literal[1], 0)
    return found


DEFINES = defines(SHARED_H.read_text(encoding="utf-8"))
