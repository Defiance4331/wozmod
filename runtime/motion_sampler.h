#include <emmintrin.h>

/* Direct3D 9 sets the game thread's x87 to single precision, where each operation rounds as its SSE counterpart does,
   down to 2^-126. Below that the x87 rounds to 24 bits, then again as it stores the number, so the last bit can differ.
   https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dcreate */
#define SSE_FLOATS __attribute__((target("sse2,fpmath=sse")))
#define SSE_VECTORS __attribute__((target("sse2")))
#define CALLED_BY_GAME __attribute__((thiscall, force_align_arg_pointer))

/** Writes the three shader constants for bone i. 0x5B7FB0 takes the first three rows of the transpose made by
    0x50B830, starting at register 4. */
SSE_VECTORS CALLED_BY_GAME static void skin_constants(const u8 *shader, u32 i, const float *matrix)
{
    float *out = (float *)RP(shader, 0x44) + 16 + 12 * i;
    __m128 x = _mm_loadu_ps(matrix), y = _mm_loadu_ps(matrix + 4),
           z = _mm_loadu_ps(matrix + 8), w = _mm_loadu_ps(matrix + 12);
    _MM_TRANSPOSE4_PS(x, y, z, w);
    _mm_storeu_ps(out, x);
    _mm_storeu_ps(out + 4, y);
    _mm_storeu_ps(out + 8, z);
}

/** Where a bone's matrix goes, and the size, turn (a quaternion) and place it is made from. */
struct bone_parts {
    float *matrix;
    const float *scale, *turn, *place;
};
/** Four matrices with the operations of 0x61F920 in their order, or of 0x41E8F0 when scaled is 0, so every bit is the
    same but the last of a number near or below 2^-126. */
SSE_VECTORS static void build_matrices(const struct bone_parts bone[4], int scaled)
{
    const __m128 one = _mm_set1_ps(1), first_three = _mm_castsi128_ps(_mm_set_epi32(0, -1, -1, -1)),
                 last_one = _mm_set_ps(1, 0, 0, 0);
    __m128 x = _mm_loadu_ps(bone[0].turn), y = _mm_loadu_ps(bone[1].turn), z = _mm_loadu_ps(bone[2].turn),
           w = _mm_loadu_ps(bone[3].turn);
    _MM_TRANSPOSE4_PS(x, y, z, w);
    __m128 x2 = _mm_add_ps(x, x), y2 = _mm_add_ps(y, y), z2 = _mm_add_ps(z, z);
    __m128 xx = _mm_mul_ps(x2, x), yy = _mm_mul_ps(y2, y), zz = _mm_mul_ps(z2, z), wx = _mm_mul_ps(w, x2),
           wy = _mm_mul_ps(w, y2), wz = _mm_mul_ps(w, z2), yz = _mm_mul_ps(z, y2), xz = _mm_mul_ps(z2, x),
           xy = _mm_mul_ps(x2, y);
    __m128 a0 = _mm_sub_ps(_mm_sub_ps(one, yy), zz), a1 = _mm_add_ps(wz, xy), a2 = _mm_sub_ps(xz, wy);
    __m128 b0 = _mm_sub_ps(xy, wz), b1 = _mm_sub_ps(_mm_sub_ps(one, zz), xx), b2 = _mm_add_ps(wx, yz);
    __m128 c0 = _mm_add_ps(wy, xz), c1 = _mm_sub_ps(yz, wx), c2 = _mm_sub_ps(_mm_sub_ps(one, xx), yy);
    if (scaled) {
        __m128 sx = _mm_loadu_ps(bone[0].scale), sy = _mm_loadu_ps(bone[1].scale), sz = _mm_loadu_ps(bone[2].scale),
               unused = _mm_loadu_ps(bone[3].scale);
        _MM_TRANSPOSE4_PS(sx, sy, sz, unused);
        a0 = _mm_mul_ps(a0, sx), a1 = _mm_mul_ps(a1, sx), a2 = _mm_mul_ps(a2, sx);
        b0 = _mm_mul_ps(b0, sy), b1 = _mm_mul_ps(b1, sy), b2 = _mm_mul_ps(b2, sy);
        c0 = _mm_mul_ps(c0, sz), c1 = _mm_mul_ps(c1, sz), c2 = _mm_mul_ps(c2, sz);
    }
    __m128 a3 = _mm_setzero_ps(), b3 = a3, c3 = a3;
    _MM_TRANSPOSE4_PS(a0, a1, a2, a3);
    _MM_TRANSPOSE4_PS(b0, b1, b2, b3);
    _MM_TRANSPOSE4_PS(c0, c1, c2, c3);
    const __m128 a[4] = {a0, a1, a2, a3}, b[4] = {b0, b1, b2, b3}, c[4] = {c0, c1, c2, c3};
    for (int i = 0; i < 4; i++) {
        float *to = bone[i].matrix;
        _mm_storeu_ps(to, a[i]), _mm_storeu_ps(to + 4, b[i]), _mm_storeu_ps(to + 8, c[i]);
        _mm_storeu_ps(to + 12, _mm_or_ps(_mm_and_ps(_mm_loadu_ps(bone[i].place), first_three), last_one));
    }
}
/** Builds the matrices of the first n bones, up to four. The others need no parts. */
SSE_VECTORS static void build_some(struct bone_parts bone[4], int n, int scaled)
{
    float spare[16];
    for (int i = n; i < 4; i++)
        bone[i] = bone[0], bone[i].matrix = spare;
    build_matrices(bone, scaled);
}

/** The skeleton of the model that a pose is for. */
struct skeleton {
    const struct {
        u8 flags, unknown[5];
        short ids;
        u16 unknown_8, bones;
        short bone_of_id[];
    } *header;
    const float (*rest)[3][4];
};
enum { SKELETON_SCALED = 1, MOTION_SCALED = 0x10 };
static const struct skeleton *skeleton_of(const u8 *pose)
{
    return *(const struct skeleton *const *)(RP(RP(RP(pose, 0xc), 0x30), 0xc) + 4 * RWORD(pose, 4));
}

/** Takes the place of 0x6202D0: every bone's matrix from the skeleton's rest pose. */
SSE_VECTORS CALLED_BY_GAME static void pose_at_rest(const u8 *pose)
{
    const struct skeleton *skeleton = skeleton_of(pose);
    float(*matrices)[16] = (float(*)[16])RP(pose, 0x10);
    const int bones = skeleton->header->bones, scaled = skeleton->header->flags & SKELETON_SCALED;
    for (int at = 0; at < bones; at += 4) {
        struct bone_parts bone[4];
        int n = 0;
        for (; n < 4 && at + n < bones; n++) {
            const float(*rest)[4] = skeleton->rest[at + n];
            bone[n] = (struct bone_parts){matrices[at + n], rest[0], rest[1], rest[2]};
        }
        build_some(bone, n, scaled);
    }
}

/** Component c of a track at a time, as 0x623770 finds it: a cubic over the stretch that ends at the first knot after the
    time. *stretch is the one to try first, and becomes the one found. Returns 0 at the end of the track, where the stock
    code reads the numbers behind it. */
SSE_FLOATS static inline int track_component(const u8 *track, int c, float time, int *stretch, float *value)
{
    const int count = *(const int *)(track + 4 + 8 * c), first = *(const int *)(track + 8 + 8 * c);
    const float *knots = (const float *)(track + 16 * (first + count));
    int at = *stretch;
    if (at >= count || !(time < knots[at]) || (at && time < knots[at - 1])) {
        int end = count;
        at = 0;
        while (at < end) {
            int middle = (at + end) / 2;
            if (time < knots[middle])
                end = middle;
            else
                at = middle + 1;
        }
        if (at == count)
            return 0;
        *stretch = at;
    }
    const float *k = (const float *)(track + 16 * (first + at));
    float u = at ? (time - knots[at - 1]) / (knots[at] - knots[at - 1]) : time / knots[at];
    *value = ((u * k[0] + k[1]) * u + k[2]) * u + k[3];
    return 1;
}

/** What a track moves, besides the bone's turn. The odd types turn a bone by angles instead of a quaternion. */
enum track_type { TRACK_REST = 0, TRACK_TURN = 2, TRACK_PLACE = 4, TRACK_SCALE = 6 };
/** The matrices of the bones a motion moves, as 0x621580 makes them. Returns 0, perhaps with some of them written, for a
    motion that turns a bone by angles and for a time past the motion's length or at the end of a track. */
SSE_FLOATS static int sample_motion(const u8 *pose, int layer, const u8 *clip, float time)
{
    const u8 *motion = RP(clip, 0xc);
    const u8 *list = motion + 16 * (*(const int *)(motion + 0x20 + 4 * layer) + 2);
    const int tracks = *(const u16 *)list;
    const struct {
        int id, at;
    } *entry = (const void *)(list + 4);
    const struct skeleton *skeleton = skeleton_of(pose);
    const int scaled = skeleton->header->flags & SKELETON_SCALED || motion[0xd] & MOTION_SCALED;
    float(*matrices)[16] = (float(*)[16])RP(pose, 0x10);
    float moved[4][3][4] = {0};
    struct bone_parts bone[4];
    int waiting = 0, stretch = 0;
    if (time < 0)
        time = 0;
    float duration = *(const float *)(motion + 0x10);
    if (time > duration)
        time = duration;
    for (int i = 0; i < tracks; i++) {
        const int b = entry[i].id < skeleton->header->ids ? skeleton->header->bone_of_id[entry[i].id] : -1;
        if (b < 0)
            continue;
        const u8 *track = list + 16 * entry[i].at;
        const u32 type = *(const u32 *)track;
        if (type > TRACK_SCALE || type & 1)
            return 0;
        const float(*rest)[4] = skeleton->rest[b];
        float(*to)[4] = moved[waiting], *turn = to[1];
        if (type >= TRACK_TURN) {
            for (int part = type == TRACK_SCALE ? 0 : 1, c = 0; part < (type >= TRACK_PLACE ? 3 : 2); part++)
                for (int axis = 0; axis < (part == 1 ? 4 : 3); axis++)
                    if (!track_component(track, c++, time, &stretch, &to[part][axis]))
                        return 0;
            float by = 1 / __builtin_sqrtf(turn[0] * turn[0] + turn[1] * turn[1] + turn[2] * turn[2] + turn[3] * turn[3]);
            for (int axis = 0; axis < 4; axis++)
                turn[axis] *= by;
        }
        bone[waiting++] = (struct bone_parts){matrices[b], type == TRACK_SCALE ? to[0] : rest[0],
                                              type >= TRACK_TURN ? turn : rest[1], type >= TRACK_PLACE ? to[2] : rest[2]};
        if (waiting == 4)
            build_matrices(bone, scaled), waiting = 0;
    }
    if (waiting)
        build_some(bone, waiting, scaled);
    return 1;
}
/** The stock 0x621580, past the jump in its first two instructions. */
__attribute__((naked, thiscall)) static void stock_pose_in_motion(const u8 *pose, int layer, const u8 *clip, float time)
{
    __asm__("fldz\n\tsubl $0x48, %esp\n\tmovl $0x621585, %eax\n\tjmp *%eax");
}
/** Takes the place of 0x621580. */
SSE_FLOATS CALLED_BY_GAME static void pose_in_motion(const u8 *pose, int layer, const u8 *clip, float time)
{
    if (!sample_motion(pose, layer, clip, time))
        stock_pose_in_motion(pose, layer, clip, time);
}
