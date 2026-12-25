"""Runs the game's own scene queues, whose sizes and packet allocator the build changes."""

import os

import pytest

from stock_image import LOAD_IMAGE, c_edits, run_in_stock_image
from wozmod.runtime.runtime_edits import (
    CHARACTER_PACKETS, SCENE_MODELS, SCENE_PACKET, SCENE_QUEUES, SHADOW_CASTERS, STAGE_OBJECTS, WATER_OBJECTS,
)

pytestmark = pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")

# Each queue's packets, and the addresses in 0x5B6C30 of the sizes it gets: places, parts and state records.
QUEUES = {
    "models": (SCENE_MODELS, 0x5B6E6A, 0x5B6E65, 0x5B6E60),
    "shadow_casters": (SHADOW_CASTERS, 0x5B6E8D, 0x5B6E88, 0x5B6E83),
    "shadow_casters_again": (SHADOW_CASTERS, 0x5B6EAC, 0x5B6EA7, 0x5B6EA2),
    "stage_0": (STAGE_OBJECTS, 0x5B7036, 0x5B7031, 0x5B7019),
    "stage_1": (STAGE_OBJECTS, 0x5B7036, 0x5B7031, 0x5B7026),
    "stage_2": (STAGE_OBJECTS, 0x5B6EFF, 0x5B6EFA, 0x5B6EF5),
    "stage_3": (STAGE_OBJECTS, 0x5B6F80, 0x5B6F7B, 0x5B6F76),
    "stage_4_and_7": (STAGE_OBJECTS, 0x5B6FF3, 0x5B6FEB, 0x5B6FE6),
    "stage_5": (STAGE_OBJECTS, 0x5B6F37, 0x5B6F32, 0x5B6F2D),
    "stage_6": (STAGE_OBJECTS, 0x5B6FB8, 0x5B6FB3, 0x5B6FAE),
    "water": (WATER_OBJECTS, 0x5B70C0, 0x5B70BB, 0x5B70B6),
    "characters": (CHARACTER_PACKETS, 0x5B70E3, 0x5B70DE, 0x5B70D9),
    "faded_characters": (CHARACTER_PACKETS, 0x5B7131, 0x5B712C, 0x5B7127),
}

PROGRAM = LOAD_IMAGE + r'''
#define PACKETS 2100
#define MARGIN 0x60000
struct part { u32 unknown; short slot; };
struct group { u32 unknown[2], opaque, clear, more[5]; struct part *part[7]; };
struct object { u8 kind[12]; void *model; u32 rest[12]; };
static struct part part;
static struct group group[2] = {{.opaque = 1, .part = {&part}},
                                {.opaque = 4, .clear = 3, .part = {&part, &part, &part, &part, &part, &part, &part}}};
static struct group *group_of[2] = {group, group + 1};
static struct { u32 unknown[3]; struct group **groups[2]; } kinds = {.groups = {group_of, group_of}};
static struct { u32 unknown[12]; void *kinds; } model = {.kinds = &kinds};
static struct object object[PACKETS];
static u8 *room;
static u32 room_size, queue[0x25c / 4], packets[PACKETS * 12 + 12], *cursor[2];
static void *__thiscall allocate(void *heap, u32 size, void *how)
{
    room = malloc(size + MARGIN), room_size = size;
    return memset(room, 0xcc, size + MARGIN);
}
static void *methods[] = {0, 0, 0, 0, allocate};
static void open_queue(u32 places, u32 parts, u32 records)
{
    memset(queue, 0, sizeof queue), packets[0] = 0, cursor[0] = packets, cursor[1] = 0;
    ((int(__thiscall *)(void *, void *, u32, u32, u32))0x5b89d0)(queue, (void *[]){methods}, places, parts, records);
    ((int(__thiscall *)(void *, void *))0x5b7970)(queue, cursor);
}
static void put(int n, u32 kind, u32 casts, u32 slot, u32 colour)
{
    ((void(__thiscall *)(void *, void *, u32, u32, u32, u32, u32, u32))0x5bbbe0)(
        queue, object + n, queue[4], 0, kind, casts, slot, colour);
}
/** Fills and empties a queue with models of one part or of seven. Returns whether each packet in it is drawn. */
static int fill(const u32 *at, int parts, int *taken, int *outside)
{
    open_queue(*(u32 *)(at[0] + 1), *(u32 *)(at[1] + 1), *(u32 *)(at[2] + 1));
    for (int n = 0; n < PACKETS; n++)
        object[n].kind[4] = parts, put(n, 0, 1, 0, 0);
    *taken = queue[4], *outside = 0;
    ((void(__thiscall *)(void *, u32, u32, u32, u32))0x5b9e20)(queue, 0, 0, 0, 0);
    struct { struct part *part; u32 *record; } *list = (void *)queue[0x220 / 4];
    int right = 1, total = *taken * (group[parts].opaque + group[parts].clear);
    for (int n = 0; n < total; n++) {
        int solid = *taken * group[parts].opaque;
        int owner = n < solid ? n / group[parts].opaque : (total - 1 - n) / group[parts].clear;
        right &= (u32)(list + n + 1) <= queue[0x224 / 4] && list[n].part == &part
                 && (u32)list[n].record - (u32)room < room_size && list[n].record[8] == (u32)&object[owner];
    }
    for (u32 b = room_size; b < room_size + MARGIN; b++)
        *outside += room[b] != 0xcc;
    free(room);
    return right;
}
int main(void)
{
    static const u32 sizes[][3] = {SIZES};
    static u32 stock[3][16];
    setvbuf(stdout, 0, _IONBF, 0);
    if (!load_image())
        return 1;
    for (int n = 0; n < PACKETS; n++)
        object[n] = (struct object){.model = &model, .rest = {n, 0, 2, 3, 0, 5, 6, 7, 8, 9, 10, 11}};
    for (int edited = 0; edited < 2; edited++) {
        if (edited) {
            EDITS
        }
        open_queue(8, 64, 8);
        int alike = 1;
        for (int n = 0; n < 3; n++) {
            object[n].kind[4] = n & 1, put(n, n & 1, 0x1234 + n, n + 1, 0x89abcdef + n);
            u32 got[16];
            memcpy(got, packets + 12 * n, 52), got[13] = cursor[0] - packets, got[14] = (u32)cursor[1];
            got[15] = ((u32 *)queue[2])[n] - (u32)packets;
            if (!edited)
                memcpy(stock[n], got, 64);
            alike &= !memcmp(stock[n], got, 64);
        }
        free(room);
        printf("alike_%d %d\n", edited, alike);
    }
    for (u32 k = 0; k < sizeof sizes / sizeof *sizes; k++)
        for (int parts = 0; parts < 2; parts++) {
            int taken, outside, right = fill(sizes[k], parts, &taken, &outside);
            printf("taken_%d_%u %d\nright_%d_%u %d\n", parts, k, taken, parts, k, right);
            printf("outside_%d_%u %d\n", parts, k, outside);
        }
    return 0;
}
'''


@pytest.fixture(scope="module")
def got(tmp_path_factory, wine_prefix) -> dict[str, int]:
    sizes = ", ".join("{" + ", ".join(map(hex, at)) + "}" for _, *at in QUEUES.values())
    program = PROGRAM.replace("SIZES", sizes).replace("EDITS", c_edits(SCENE_QUEUES))
    return run_in_stock_image(tmp_path_factory.mktemp("queues"), program, wine_prefix)


def test_a_packet_is_made_as_the_stock_game_makes_it(got) -> None:
    """Bug: an argument of 0x5BBBE0 read from the wrong place, so an object is drawn with another's model or colour."""
    assert SCENE_PACKET in [va for va, _, _ in SCENE_QUEUES] and got.get("alike_1") == 1


def test_a_scene_queue_draws_all_its_source_can_send_and_writes_nothing_past_its_end(got) -> None:
    """Bugs: a queue smaller than what fills it; a packet, a state record or a part written past the end of its list."""
    wrong = {}
    for k, (name, (packets, *_)) in enumerate(QUEUES.items()):
        for parts, taken in ((0, packets), (1, min(packets, 0x1800 // 7))):
            result = tuple(got.get(f"{what}_{parts}_{k}") for what in ("taken", "right", "outside"))
            if result != (taken, 1, 0):
                wrong[name, parts] = result
    assert not wrong
