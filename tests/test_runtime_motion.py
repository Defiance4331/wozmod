"""The runtime's motion sampler, square root, lip sample and depth key beside the stock code they stand in for."""

import os

import pytest

from stock_image import LOAD_IMAGE, c_edits, c_functions, run_in_stock_image
from wozmod.runtime.runtime_edits import DEPTH_KEY, LIP_SAMPLE, SQUARE_ROOT

PROGRAM = LOAD_IMAGE + r'''
#define RP(x, n) (*(u8 **)((u8 *)(x) + (n)))
#define RWORD(x, n) (*(u32 *)((u8 *)(x) + (n)))
#include "motion_sampler.h"
#include "motion_cache.h"
#include "motion_change.h"
INSTALL
static void install(void)
{
    motion_install();
    EDITS
}

static u32 seed = 1;
static u32 below(u32 n) { return seed ^= seed << 13, seed ^= seed >> 17, seed ^= seed << 5, seed % n; }
static float within(float low, float high) { return low + (high - low) * (below(1 << 24) / (float)(1 << 24)); }

enum { BONES = 84, IDS = 90, TRACKS = 90 };
struct model {
    short header[6 + IDS];
    float rest[BONES][12];
    const void *skeleton[2], *list[2], *group[4], *view[13];
};
static void make_model(struct model *m, int bones, int scaled)
{
    memset(m, 0, sizeof *m);
    m->header[0] = scaled, m->header[3] = IDS, m->header[5] = bones;
    for (int id = 0; id < IDS; id++)
        m->header[6 + id] = id < bones ? id : -1;
    for (int b = 0; b < bones; b++)
        for (int i = 0; i < 12; i++)
            m->rest[b][i] = within(-2, 2);
    m->skeleton[0] = m->header, m->skeleton[1] = m->rest;
    m->list[0] = m->list[1] = m->skeleton, m->group[3] = m->list, m->view[12] = m->group;
}
struct motion {
    __attribute__((aligned(16))) u8 bytes[1 << 18];
};
/* A motion whose layer has n tracks, for bones from id first on, of a type each or of a random one below 7. Its tracks
   end at 1. */
static void make_motion(struct motion *m, int layer, int first, int n, int type, int scaled, float length)
{
    static const int numbers[7] = {0, 3, 4, 6, 7, 9, 10};
    u8 *list = m->bytes + 48, *track = list + 16 * (1 + TRACKS / 2);
    memset(m, 0, sizeof *m);
    m->bytes[13] = scaled ? 0x10 : 0, *(float *)(m->bytes + 16) = length;
    *(int *)(m->bytes + 32 + 4 * layer) = 1, *(u16 *)list = n;
    for (int i = 0; i < n; i++) {
        int kind = type < 0 ? below(4) * 2 : type, at = 6;
        *(int *)(list + 4 + 8 * i) = first + i, *(int *)(list + 8 + 8 * i) = (track - list) / 16;
        *(int *)track = kind;
        for (int c = 0; c < numbers[kind]; c++) {
            int count = 1 + below(7);
            *(int *)(track + 4 + 8 * c) = count, *(int *)(track + 8 + 8 * c) = at;
            for (int k = 0; k < 4 * count; k++)
                *(float *)(track + 16 * at + 4 * k) = within(-1, 1);
            at += count;
            for (int k = 0; k < count; k++)
                *(float *)(track + 16 * at + 4 * k) = (k + 1) / (float)count;
            at += (count + 3) / 4;
        }
        track += 16 * at;
    }
}

static struct model model;
static struct motion motion;
/* Holds still most numbers of the motion, as the game's do: their cubics are all one constant, 0 of either sign at times. */
static void settle_tracks(void)
{
    static const int numbers[7] = {0, 3, 4, 6, 7, 9, 10};
    u8 *list = motion.bytes + 48;
    for (int i = 0; i < *(u16 *)list; i++) {
        u8 *track = list + 16 * *(int *)(list + 8 + 8 * i);
        int whole = below(2);
        for (int c = 0; c < numbers[*(int *)track]; c++) {
            float *k = (float *)(track + 16 * *(int *)(track + 8 + 8 * c));
            float value = c % 4 == 1 || below(4) ? within(-1, 1) : 0, zero = below(2) ? -0.f : 0;
            int same = below(8);
            if (whole || below(2))
                for (int n = 0; n < *(int *)(track + 4 + 8 * c); n++)
                    k[4 * n] = k[4 * n + 1] = k[4 * n + 2] = same ? zero : n % 2 ? -0.f : 0, k[4 * n + 3] = same ? value : -0.f;
        }
    }
}
static float matrices[BONES][16];
static const u8 *clip[4] = {[3] = motion.bytes};
static u8 pose[0x40];
struct seen {
    float rest[BONES][16], matrices[BONES][16];
    u32 x87;
};
static void strike_pose(int layer, float time, struct seen *seen)
{
    RP(pose, 0xc) = (u8 *)model.view, RP(pose, 0x10) = (u8 *)matrices;
    memset(matrices, 0, sizeof matrices);
    ((void(__attribute__((thiscall)) *)(void *))0x6202d0)(pose);
    memcpy(seen->rest, matrices, sizeof matrices);
    ((void(__attribute__((thiscall)) *)(void *, int, const void *, float))0x621580)(pose, layer, clip, time);
    memcpy(seen->matrices, matrices, sizeof matrices), seen->x87 = x87();
}
/* Poses number i: every size of skeleton, each kind of track, and times before, on, between and past the knots. The
   motion's last track is for an id that the skeleton does not know, and the number behind its table is a bone's. */
static void pose_case(int i, struct seen *seen)
{
    static const float times[] = {-1, 0, .25f, .5f, .999f, 1, 1.5f, 3};
    seed = i + 1;
    int bones = 1 + i % 9, angles = i % 16 == 15, layer = i >> 2 & 1, first = below(2);
    make_model(&model, bones, i & 1);
    model.header[3] = bones + 1, model.header[6 + bones + 1] = 0, model.list[0] = 0, RWORD(pose, 4) = 1;
    make_motion(&motion, layer, first, bones + 2 - first, angles ? 1 + 2 * below(3) : -1, i >> 1 & 1, i % 3 ? 1 : .5f);
    strike_pose(layer, i % 5 ? times[below(8)] : within(0, 1), seen);
}

/* The game's errno, for its 0x6A1B53 to find: a negative number sets it. */
static int error;
static int *error_at(void) { return &error; }
static u16 word = 0x7f;
static const u16 words[] = {0x7f, 0x27f, 0x37f, 0x47f, 0x7f, 0x7f, 0x7f, 0x7f};
struct root {
    long double root;
    u32 x87;
    int error;
};
static void root_case(int i, struct root *seen)
{
    static const u32 edges[] = {0, 0x80000000, 1, 0x7fffff, 0x800000, 0x7f7fffff, 0x7f800000, 0xff800000, 0x7fc00000, 0xbf800000};
    seed = i + 1;
    below(1), below(1);
    union { u32 half[2]; double number; float single; } from = {{below(-1), below(-1) & 0x7fffffff}};
    if (i < 80)
        from.half[0] = edges[i / 8];
    long double number = i < 80 || i & 1 ? (long double)from.single : from.number, root;
    memset(seen, 0, sizeof *seen);
    error = 0;
    __asm__ volatile("fldcw %0" : : "m"(words[i % 8]));
    __asm__ volatile("call *%1" : "=t"(root) : "r"(0x69c9f0), "0"(number) : "eax", "ecx", "edx", "memory");
    seen->x87 = x87(), seen->error = error;
    __asm__ volatile("fldcw %0" : : "m"(word));
    memcpy(&seen->root, &root, 10);
}

/* The game's loader (0x4BF811 calls it) copies a motion from a stream into what a heap gives it: always the same memory,
   as when a freed motion's address comes back. */
static u8 *shelf;
static const u8 *arriving;
static int __attribute__((thiscall)) read_stream(void *stream, u8 *to, u32 at, u32 n) { return memcpy(to + at, arriving + at, n), n; }
static void *__attribute__((thiscall)) take_heap(void *heap, u32 n, const char *name) { return shelf; }
static const u8 *load(struct motion *m)
{
    static const void *stream_table[16] = {[4] = read_stream}, *heap_table[16] = {[4] = take_heap};
    static const void *stream[1] = {stream_table}, *heap[1] = {heap_table};
    memcpy(m->bytes, "_A1G2400", 8), put32(m->bytes + 8, sizeof *m / 16);
    arriving = m->bytes;
    return ((const u8 *(*)(const void *, const void *))(0x4bf816 + *(int *)0x4bf812))(stream, heap);
}

/* A character of the game with a motion set of three, at the numbers that 0x41C0B0 looks them up by. */
static u8 *const man = (u8 *)0x9de420, change[0x200], entries[3][0x24], set[0x20];
static void make_man(void)
{
    memset(man, 0, 0x2200), memset(change, 0, sizeof change);
    for (int i = 0; i < 3; i++)
        *(u16 *)entries[i] = *(u16 *)(entries[i] + 2) = i, put32(entries[i] + 0x20, 0x40000000);
    RP(set, 8) = entries[0], RP(man, 0xe98) = set, RP(man, 0xea4) = change;
    RP(man, 0x16c) = (u8 *)model.view, RP(man, 0x170) = (u8 *)matrices, RP(man, 0x18cc) = entries[1];
}
static void call_with(u32 character, u32 function)
{
    __asm__ volatile("call *%1" : "+a"(character) : "r"(function) : "ecx", "edx", "memory", "cc");
}
static void call_with_man(u32 function) { call_with((u32)man, function); }
struct walk {
    float matrices[6][BONES][16];
    u32 x87;
};
static u8 *shelves[2];
/* A character plays the motion of case i at six times, among them -0, one before the start and one past the end. */
static void walk_case(int i, struct walk *seen)
{
    static const float times[] = {0, 1, 30, 59, 200, -5, 100};
    seed = i + 1;
    int bones = 1 + i % 84;
    make_model(&model, bones, i & 1);
    if (i % 7 == 3 && bones > 3)
        model.header[6 + 2] = 1;
    make_motion(&motion, 0, below(2), bones + 1, i % 16 == 15 ? 1 + 2 * below(3) : -1, i >> 1 & 1, (i % 3 + 1) / 2.f);
    settle_tracks();
    shelf = shelves[0];
    *(const void **)(0x9abfe8 + 4) = load(&motion);
    make_man();
    for (int k = 0; k < 6; k++) {
        *(float *)(man + 0x18d8) = k == 5 && i % 5 == 0 ? -0.f : k < 3 ? times[below(7)] : within(0, 62);
        memset(matrices, 0, sizeof matrices);
        call_with_man(0x41cba0);
        memcpy(seen->matrices[k], matrices, sizeof matrices);
    }
    seen->x87 = x87();
}

struct turn {
    float matrices[12][BONES][16], root[12][5];
    u32 x87;
};
static void strike_change(int step, struct turn *seen)
{
    *(float *)(change + 0x17c) = *(float *)(change + 0x180) * (12 - step) / 12;
    memset(matrices, 0, sizeof matrices), memset(man + 0xe80, 0x55, 20);
    call_with_man(0x41cb40);
    memcpy(seen->matrices[step], matrices, sizeof matrices), memcpy(seen->root[step], man + 0xe80, 20);
}
/* A character changes between the two motions of case i. On the way his lips move (step 2), he changes to the motion he
   came from (3), from another frame (4) and from the other motion (5), each motion makes room for another (6 and 7), his
   model for another one with its bones the other way round (8), and he changes to another frame (10). */
static void change_case(int i, struct turn *seen)
{
    seed = i + 1;
    int bones = 1 + i % 84;
    make_model(&model, bones, i & 1);
    if (i % 7 == 3 && bones > 3)
        model.header[6 + 2] = 1;
    make_man();
    RP(man, 0xe98) = set, put32(change + 0x190, 1), put32(change + 0x198, 2);
    *(float *)(change + 0x180) = 1 + below(8), *(float *)(change + 0x18c) = within(0, 59);
    for (int step = 0; step < 12; step++) {
        for (int end = 0; end < 2; end++)
            if (!step || step == 6 + end) {
                make_motion(&motion, 0, below(2), bones + 1 - below(bones), -1, i >> 1 & 1, 1);
                shelf = shelves[end];
                *(const void **)(0x9abfe8 + 4 + 4 * end) = load(&motion);
            }
        if (step == 2)
            model.rest[bones - 1][4 + below(8)] = within(-2, 2);
        if (step == 3)
            put32(change + 0x198, 1);
        if (step == 4)
            *(float *)(change + 0x18c) = within(0, 62);
        if (step == 5)
            put32(change + 0x190, 2);
        for (int id = 0; step == 8 && id < bones; id++)
            model.header[6 + id] = bones - 1 - id;
        if (step == 10)
            *(float *)(change + 0x194) = within(0, 62);
        strike_change(step, seen);
    }
    seen->x87 = x87();
}

static struct motion lips;
/* The rest pose and the scales a character with this many bones is left with. */
struct face {
    float rest[BONES][12], scales[BONES][4];
    u32 x87;
};
static void face_case(int bones, struct face *seen)
{
    static u8 slot[0x200];
    u8 *character = (u8 *)0x9de420;
    seed = 7;
    make_model(&model, bones, 0);
    memset(character, 0, 0x2200);
    RP(character, 0x16c) = (u8 *)model.view, RP(character, 0xea4) = slot, character[0x17e8] = 2;
    ((void (*)(void))0x41cd90)();
    u32 state = x87();
    memcpy(seen->rest, model.rest, sizeof model.rest);
    memcpy(seen->scales, character + 0xf94, sizeof seen->scales), seen->x87 = state;
}

/* The place in the drawing order of the sprite at a depth: every exponent and both signs, the ends of each, and
   the rest at random, each as the x87 holds it. */
struct key {
    long double place;
    u32 x87;
};
static void key_case(int i, struct key *seen)
{
    seed = i + 1;
    u32 bits = i < 512 * 4 ? (u32)i >> 2 << 23 | (const u32[]){0, 1, 0x400000, 0x7fffff}[i & 3] : (below(1), seed * 2654435761u);
    float depth;
    memcpy(&depth, &bits, 4);
    __asm__ volatile("fldcw %0" : : "m"(words[below(8)]));
    long double place = ((long double (*)(float))0x638c20)(depth);
    seen->x87 = x87();
    __asm__ volatile("fldcw %0" : : "m"(word));
    memcpy(&seen->place, &place, 10);
}

enum { POSES = 4000, ROOTS = 200000, KEYS = 200000, WALKS = 2000, TURNS = 1000 };
static struct face faces[2][3];
static float constants[2][4][16 + 12 * BONES + 4];

static void skin_case(int ours)
{
    void (__attribute__((thiscall)) *store)(void *, int, const float *) = (void *)0x5B7FB0;
    void *shader[18] = {0};
    float rows[20];
    seed = 29;
    for (int offset = 0; offset < 4; offset++) {
        float *out = constants[ours][offset];
        memset(out, 0xa5, sizeof constants[ours][offset]);
        shader[17] = out + offset;
        for (int i = 0; i < BONES; i++) {
            for (int j = 0; j < 20; j++)
                rows[j] = within(-50000, 50000);
            store(shader, i, rows + (i & 3));
        }
    }
}

int main(void)
{
    struct seen(*poses)[POSES] = calloc(2, sizeof *poses);
    struct root(*roots)[ROOTS] = calloc(2, sizeof *roots);
    struct key(*keys)[KEYS] = calloc(2, sizeof *keys);
    struct walk(*walks)[WALKS] = calloc(2, sizeof *walks);
    struct turn(*turns)[TURNS] = calloc(2, sizeof *turns);
    for (int i = 0; i < 2; i++)
        shelves[i] = calloc(1, sizeof motion + 64), shelves[i] += -(u32)shelves[i] & 15;
    if (!poses || !roots || !keys || !walks || !turns || !load_image())
        return 1;
    *(u8 *)0x6a1b53 = 0xe9, *(u32 *)0x6a1b54 = (u32)error_at - 0x6a1b58;
    __asm__ volatile("fldcw %0" : : "m"(word));
    make_motion(&lips, 0, 0x32, 0x1f, 2, 0, 1);
    static const u8 *lip_clip[4] = {[0] = lips.bytes, [3] = lips.bytes};
    memcpy((void *)0x9ac3e8, lip_clip, sizeof lip_clip);
    for (int ours = 0; ours < 2; ours++) {
        for (int i = 0; i < POSES; i++)
            pose_case(i, &poses[ours][i]);
        for (int i = 0; i < ROOTS; i++)
            root_case(i, &roots[ours][i]);
        for (int i = 0; i < KEYS; i++)
            key_case(i, &keys[ours][i]);
        for (int i = 0; i < 3; i++)
            face_case(79 + i, &faces[ours][i]);
        for (int i = 0; i < WALKS; i++)
            walk_case(i, &walks[ours][i]);
        for (int i = 0; i < TURNS; i++)
            change_case(i, &turns[ours][i]);
        skin_case(ours);
        if (!ours)
            install();
    }
    printf("skin %d\n", !!memcmp(constants[0], constants[1], sizeof constants[0]));
    int differ[4] = {0};
    for (int i = 0; i < POSES; i++)
        differ[0] += !!memcmp(&poses[0][i], &poses[1][i], sizeof **poses);
    for (int i = 0; i < ROOTS; i++)
        differ[1] += !!memcmp(&roots[0][i], &roots[1][i], sizeof **roots);
    for (int i = 0; i < KEYS; i++)
        differ[3] += !!memcmp(&keys[0][i], &keys[1][i], sizeof **keys);
    for (int i = 0; i < 3; i++)
        differ[2] += !!memcmp(&faces[0][i], &faces[1][i], sizeof **faces);
    int walks_differ = 0;
    for (int i = 0; i < WALKS; i++)
        walks_differ += !!memcmp(&walks[0][i], &walks[1][i], sizeof **walks);
    int turns_differ = 0;
    for (int i = 0; i < TURNS; i++)
        turns_differ += !!memcmp(&turns[0][i], &turns[1][i], sizeof **turns);
    printf("changes %d\n", turns_differ);
    printf("walks %d\n", walks_differ);
    printf("poses %d\nroots %d\nfaces %d\nkeys %d\n", differ[0], differ[1], differ[2], differ[3]);
    printf("lips %d\n", !memcmp(faces[0][0].rest[70], faces[0][1].rest[70], sizeof faces[0][0].rest[70]));
    fflush(stdout);
    /* From here on the stock work that a man no longer needs would crash. */
    RP(0x9ac3e8, 0) = RP(0x9ac3e8, 12) = 0;
    face_case(79, &faces[1][0]);
    *(u8 *)0x621585 = 0xcc, *(u8 *)0x6202d6 = 0xcc;
    make_motion(&motion, 0, 0, 9, -1, 0, 1);
    strike_pose(0, .5f, &poses[1][0]);
    *(u8 *)0x69c9f6 = 0xcc;
    root_case(44, &roots[1][0]);
    *(u8 *)0x638c27 = 0xcc;
    key_case(128 << 2, &keys[1][0]);
    printf("saved 1\n");
    fflush(stdout);
    *(u8 *)0x50B830 = 0xcc;
    skin_case(1);
    printf("direct 1\n");
    fflush(stdout);
    make_model(&model, BONES, 0);
    make_motion(&motion, 0, 0, TRACKS, 6, 0, 1);
    u32 most = 0, wrong = 0;
    struct seen first;
    shelf = shelves[1];
    *(const void **)(0x9abfe8 + 8) = load(&motion);
    for (int i = 0; i < 700; i++) {
        static u8 *far_shelf;
        if (!far_shelf && !(far_shelf = malloc(sizeof motion + 700 * 16 + 64)))
            return 1;
        shelf = far_shelf + (-(u32)far_shelf & 15) + 16 * i;
        *(const void **)(0x9abfe8 + 4) = load(&motion);
        make_man();
        memset(matrices, 0, sizeof matrices);
        *(float *)(man + 0x18d8) = 30;
        call_with_man(0x41cba0);
        if (!i)
            memcpy(first.matrices, matrices, sizeof matrices);
        wrong += !!memcmp(first.matrices, matrices, sizeof matrices);
        /* One motion is in use all along. Decoded again, without its list, it would need the stock sampler. */
        RP(man, 0x18cc) = entries[2];
        call_with_man(0x41cba0);
        memset(shelves[1] + 48, 0xff, 4);
        u32 held = 0;
        for (int b = 0; b < MOTION_BUCKETS; b++)
            for (struct decoded_motion *m = decoded_motions[b]; m; m = m->next)
                held += HeapSize(GetProcessHeap(), 0, m);
        most = held > most ? held : most;
    }
    printf("wrong %u\nmost %u\n", wrong, most);
    fflush(stdout);
    change_case(4, &turns[1][0]);
    static u8 many[64][sizeof change];
    for (int k = 0; k < 128; k++) {
        u8 *other = man + 0x2200 * (k % 64);
        if (k < 64) {
            memcpy(other, man, 0x2200), memcpy(many[k], change, sizeof change);
            RP(other, 0xea4) = many[k], *(float *)(many[k] + 0x18c) = k / 2.f;
        }
        if (k == 64)
            *(u8 *)0x620fe0 = *(u8 *)0x621110 = 0xcc;
        call_with((u32)other, 0x41cb40);
    }
    printf("mixed 1\n");
    fflush(stdout);
    *(const void **)(0x9abfe8 + 4) = load(&motion), RP(man, 0x18cc) = entries[1];
    make_model(&model, BONES, 0);
    call_with_man(0x41cba0);
    /* A motion that is kept needs neither the sampler of before nor its own list of tracks. */
    memset(shelf + 48, 0xff, 4), *(u8 *)0x621580 = *(u8 *)0x6202d0 = 0xcc;
    call_with_man(0x41cba0);
    printf("kept 1\n");
    fflush(stdout);
    /* A motion that turns bones by angles: the whole change is the game's, here one that only counts. */
    static int left;
    static const u8 count[] = {0xff, 0x05};
    memcpy((void *)0x41c9f0, count, 2), put32((void *)0x41c9f2, (u32)&left), *(u8 *)0x41c9f6 = 0xc3;
    *(u8 *)0x620fe0 = *(u8 *)0x621110 = 0xd9;
    make_motion(&motion, 0, 0, 9, 1, 0, 1);
    *(const void **)(0x9abfe8 + 4) = load(&motion);
    make_man();
    put32(change + 0x190, 1), put32(change + 0x198, 1), *(float *)(change + 0x17c) = 1, *(float *)(change + 0x180) = 2;
    call_with_man(0x41cb40);
    call_with_man(0x41cb40);
    printf("angles %d\n", left);
    return 0;
}
'''


@pytest.fixture(scope="module")
def beside_stock(tmp_path_factory, wine_prefix) -> dict[str, int]:
    """What differs between the stock code and the runtime's, each run in the game's own image on the same input."""
    program = PROGRAM.replace("INSTALL", c_functions("replace_function", "motion_install"))
    return run_in_stock_image(tmp_path_factory.mktemp("motion"), program.replace("EDITS", c_edits(SQUARE_ROOT + LIP_SAMPLE + DEPTH_KEY)),
                              wine_prefix)


pytestmark = [pytest.mark.linux_only("runs the stock code and the runtime's through MinGW and Wine"),
              pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")]


def test_a_pose_has_the_bits_the_game_gives_it(beside_stock):
    """Bugs: a time on a knot takes the stretch before it; the end of a clip, a time past its length, a motion that turns
    bones by angles, or a last group of fewer than four bones goes wrong; the rest pose loses its scales; a track for an
    id the skeleton does not know moves a bone; another layer or part than asked for; a sum in another order; a number
    left on the x87 stack."""
    assert beside_stock["poses"] == 0


def test_a_character_has_the_pose_the_game_gives_him(beside_stock):
    """Bugs: a motion loaded at a freed one's address plays the freed one; a still number loses the sign of its zero; a bone
    without a track, or with two, keeps another pose; a time at or past the end of a track reads behind it; a still bone
    loses its own scale or place."""
    assert beside_stock["walks"] == 0


def test_a_character_between_two_motions_has_the_pose_the_game_gives_him(beside_stock):
    """Bugs: he keeps the ends of an earlier change, of a motion or a model that is gone, or lips that no longer move; the
    weight counts the wrong way; a bone that only one motion moves, or that two tracks move, goes wrong; his root stays."""
    assert beside_stock["changes"] == 0


def test_a_change_of_motion_samples_its_ends_once(beside_stock):
    """Bugs: a key that never matches, or 64 characters who push each other's ends out, samples both ends at every step,
    with the right bits at the old cost."""
    assert beside_stock.get("mixed") == 1


def test_a_change_that_turns_bones_by_angles_is_left_to_the_game(beside_stock):
    """Bug: the change is mixed from the number that 0x621110 reads and nothing set, so a bone turns at random."""
    assert beside_stock.get("angles") == 2


def test_kept_motions_stay_within_four_megabytes(beside_stock):
    """Bugs: as a long battle goes through more motions than there is room for, they pile up, the newest makes room, or one
    in use at every step does."""
    assert beside_stock["wrong"] == 0
    assert 3 << 20 < beside_stock["most"] <= 4 << 20


def test_a_motion_is_decoded_once(beside_stock):
    """Bug: every pose decodes its motion again or goes the old way, with the right bits at the old cost."""
    assert beside_stock.get("kept") == 1


def test_a_square_root_has_the_bits_the_game_gives_it(beside_stock):
    """Bugs: a negative number, an infinity, or another precision or rounding than the game's takes the short way; the
    control word changes."""
    assert beside_stock["roots"] == 0


def test_a_sprite_has_the_place_the_game_gives_it(beside_stock):
    """Bugs: a depth of zero, a negative one, one below the smallest normal number, an infinity or a NaN takes the short
    way; the exponent is off by one; the sum keeps more digits than the game's at another precision; a number left on the
    x87 stack."""
    assert beside_stock["keys"] == 0


def test_only_a_model_with_a_face_moves_its_lips(beside_stock):
    """Bugs: a model of just 80 bones loses its lips; the count of bones is lost, so scales are left as they were."""
    assert (beside_stock["faces"], beside_stock["lips"]) == (0, 0)


def test_skinning_writes_the_same_three_shader_constants_per_bone_without_the_full_transpose(beside_stock):
    """A wrong stride or shuffle moves the model or overwrites the next bone. The full transpose costs two copies."""
    assert beside_stock["skin"] == 0
    assert beside_stock.get("direct") == 1


def test_a_pose_a_root_and_a_man_without_a_face_leave_the_slow_stock_code_alone(beside_stock):
    """Bug: a test turned round sends every call to the stock code, which gives the right bits at the old cost."""
    assert beside_stock.get("saved") == 1
