"""The pad button prompts: which entry 4079 icon slots the runtime swaps, and the pad families that have a set.

The one list both sides read: the art build writes these slots into prompts-<family>.bin, and wozmod.runtime
generates the runtime's prompt_slot from it (enrt_data.h), so the slots it loads are the slots the build wrote.

STICK_ITEMS hold the left stick's up, down, left and right icons, then the right stick's. The runtime makes handles for
them too, but swaps only PROMPT_SLOTS into the game's icon table.
"""

PROMPT_ENTRY = 4079

PROMPT_SLOTS = (*range(16), 44, 178, 179)

STICK_ITEMS = tuple(range(240, 248))

PROMPT_FAMILIES = ("xbox", "playstation", "nintendo")
