#ifndef WOZMOD_POSE_PARALLEL_H
#define WOZMOD_POSE_PARALLEL_H
#include <emmintrin.h>

/** Parallelizes 0x41D050 (local character poses) and 0x41E2C0 (world bone trees), plus bit-exact SSE2 replacements for
    0x4BE400 (motion length), 0x5F3829 (D3DXMatrixMultiply), 0x620770 (bone post-scale), and 0x5DABD0 (16B zero fill). */

struct pose_job {
    u8 *actor;
    const u8 *pose;
    const u8 *clip;
    const struct decoded_motion *decoded;
    float time;
    int fallback;
};

SSE_FLOATS __attribute__((force_align_arg_pointer))
static void pose_job_run(unsigned index, unsigned lane, void *ctx)
{
    (void)lane;
    struct pose_job *job = (struct pose_job *)ctx + index;
    if (!decoded_pose_from(job->pose, job->decoded, job->time))
        job->fallback = 1;
}

static inline void pose_alloc_matrices(u8 *pose, u8 *pool)
{
    ((void(__fastcall *)(u8 *, u8 *))0x41c980)(pose, pool);
}

static inline const u8 *pose_lookup_clip(u8 *actor, u32 action)
{
    u32 fn = 0x41c0b0;
    __asm__ volatile("call *%2" : "+a"(action), "+c"(actor) : "r"(fn) : "st", GAME_CALL_CLOBBERS);
    return (const u8 *)action;
}

static inline void pose_call_actor(u8 *actor, u32 fn)
{
    __asm__ volatile("call *%1" : "+a"(actor) : "r"(fn) : "ecx", "st", GAME_CALL_CLOBBERS);
}

static void pose_queue_one(u8 *actor, struct pose_job *jobs, unsigned *njobs, u8 **serial, unsigned *nserial)
{
    const u8 *entry = RP(actor, 0x18cc);
    if (!entry) {
        serial[(*nserial)++] = actor;
        return;
    }
    const u8 *clip = pose_lookup_clip(actor, *(const u16 *)entry);
    if (!clip)
        clip = pose_lookup_clip(actor, 0);
    if (!clip) {
        serial[(*nserial)++] = actor;
        return;
    }
    float time = ((float (*)(float))0x4be0e0)(*(const float *)(actor + 0x18d8));
    const struct decoded_motion *decoded = decoded_prepare(clip);
    if (!decoded || time > decoded->length || !(time < decoded->end) || __builtin_signbit(time)) {
        serial[(*nserial)++] = actor;
        return;
    }
    jobs[(*njobs)++] = (struct pose_job){actor, actor + 0x160, clip, decoded, time, 0};
}

enum { POSE_PARALLEL_LEAST = 16, TREE_PARALLEL_LEAST = 12 };

/** Replaces 0x41D050: poses all active horses and characters (0x9DE420..0xBFC220, 255 actors). */
CALLED_BY_GAME static void pose_all_characters(void)
{
    u32 frame_idx = *(const u32 *)0x140a290;
    u8 *pool = (u8 *)(0x8ef96c + frame_idx * 12);
    *(u32 *)(pool + 4) = 0;

    if (!RWORD(0x8ef990, 0) || RWORD(0x8ef994, 0) == RWORD(0x8ef990, 0)) {
        for (u32 addr = 0x9de420; addr < 0xbfc220; addr += 0x2200) {
            u8 *a = (u8 *)addr;
            if ((a[0x17e8] & 2) && RP(a, 0xea4) && RP(a, 0x16c))
                ((void (*)(void))0x69cc85)();
        }
    }

    struct pose_job jobs[255];
    u8 *blends[255], *serial[255];
    unsigned njobs = 0, nblends = 0, nserial = 0;
    u32 evictions = decoded_evictions;

    for (u32 addr = 0x9de420; addr < 0xbfc220; addr += 0x2200) {
        u8 *a = (u8 *)addr;
        if (!(a[0x17e8] & 2) || !RP(a, 0xea4) || RWORD(a, 0xea0) != 0x92 || !RP(a, 0x16c))
            continue;
        RWORD(a, 0x19c) = 0;
        pose_alloc_matrices(a + 0x160, pool);
        pose_queue_one(a, jobs, &njobs, serial, &nserial);
    }
    for (u32 addr = 0x9de420; addr < 0xbfc220; addr += 0x2200) {
        u8 *a = (u8 *)addr;
        if (!(a[0x17e8] & 2) || !RP(a, 0xea4) || RWORD(a, 0xea0) == 0x92 || !RP(a, 0x16c))
            continue;
        RWORD(a, 0x19c) = 0;
        pose_alloc_matrices(a + 0x160, pool);
        u8 *slot = RP(a, 0xea4);
        if (*(const float *)(slot + 0x180) > 0.f)
            blends[nblends++] = a;
        else
            pose_queue_one(a, jobs, &njobs, serial, &nserial);
    }

    if (decoded_evictions != evictions) {
        for (unsigned i = 0; i < njobs; i++)
            pose_call_actor(jobs[i].actor, 0x41cba0);
        njobs = 0;
    }

    int running = work_begin(pose_job_run, jobs, njobs, POSE_PARALLEL_LEAST);
    for (unsigned i = 0; i < nblends; i++)
        pose_call_actor(blends[i], 0x41cb40);
    if (running)
        work_join();
    for (unsigned i = 0; i < nserial; i++)
        pose_call_actor(serial[i], 0x41cba0);
    for (unsigned i = 0; i < njobs; i++)
        if (jobs[i].fallback) {
            pose_at_rest(jobs[i].pose);
            pose_in_motion(jobs[i].pose, 0, jobs[i].clip, jobs[i].time);
        }
}

static void tree_job_run(unsigned index, unsigned lane, void *ctx)
{
    (void)lane;
    u8 *actor = ((u8 **)ctx)[index];
    ((void (*)(u8 *))0x41d8d0)(actor);
}

/** Replaces 0x41E2C0: evaluates world bone trees for horses first, then unlinked characters. Actors with a cloth handle
    (+0x1E0) run on the game thread because 0x627E60 uses non-atomic refcounts. */
CALLED_BY_GAME static void pose_world_trees(void)
{
    u8 *horses[255], *parallel[255], *cloth[255];
    unsigned nhorses = 0, npar = 0, ncloth = 0;
    for (u32 addr = 0x9de420; addr < 0xbfc220; addr += 0x2200) {
        u8 *a = (u8 *)addr;
        if (!(a[0x17e8] & 2) || !RP(a, 0xea4) || !RP(a, 0x16c))
            continue;
        if (RWORD(a, 0xea0) == 0x92) {
            horses[nhorses++] = a;
            continue;
        }
        if (RP(a, 0x1940) && a[0x1931] != 0xff)
            continue;
        if (RP(a, 0x1e0))
            cloth[ncloth++] = a;
        else
            parallel[npar++] = a;
    }
    work_parallel(tree_job_run, horses, nhorses, TREE_PARALLEL_LEAST);
    int running = work_begin(tree_job_run, parallel, npar, TREE_PARALLEL_LEAST);
    for (unsigned i = 0; i < ncloth; i++)
        ((void (*)(u8 *))0x41d8d0)(cloth[i]);
    if (running)
        work_join();
}

/** Replaces 0x4BE400: returns a motion clip's length in frames using SSE2 truncation instead of x87 fldcw/fistp. */
SSE_FLOATS __attribute__((force_align_arg_pointer)) static int fast_motion_length(u32 clip)
{
    const u8 *m = *(const u8 *const *)(clip + 0xc);
    float v = *(const float *)(m + 0x10);
    return (m[0xd] & 0xf) == 1 ? (int)(v * 60.f) : (int)v;
}

SSE_VECTORS static inline void mul_matrix_rows(float *restrict out, const float *restrict a, const float *restrict b)
{
    __m128 b0 = _mm_loadu_ps(b + 0);
    __m128 b1 = _mm_loadu_ps(b + 4);
    __m128 b2 = _mm_loadu_ps(b + 8);
    __m128 b3 = _mm_loadu_ps(b + 12);

    __m128 a0 = _mm_loadu_ps(a + 0);
    __m128 r0 = _mm_add_ps(
        _mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a0, a0, 0x00), b0), _mm_mul_ps(_mm_shuffle_ps(a0, a0, 0x55), b1)),
        _mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a0, a0, 0xaa), b2), _mm_mul_ps(_mm_shuffle_ps(a0, a0, 0xff), b3)));
    _mm_storeu_ps(out + 0, r0);

    __m128 a1 = _mm_loadu_ps(a + 4);
    __m128 r1 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a1, a1, 0x00), b0),
                              _mm_mul_ps(_mm_shuffle_ps(a1, a1, 0x55), b1)),
                   _mm_mul_ps(_mm_shuffle_ps(a1, a1, 0xaa), b2)),
        _mm_mul_ps(_mm_shuffle_ps(a1, a1, 0xff), b3));
    _mm_storeu_ps(out + 4, r1);

    __m128 a2 = _mm_loadu_ps(a + 8);
    __m128 r2 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a2, a2, 0x00), b0),
                              _mm_mul_ps(_mm_shuffle_ps(a2, a2, 0x55), b1)),
                   _mm_mul_ps(_mm_shuffle_ps(a2, a2, 0xaa), b2)),
        _mm_mul_ps(_mm_shuffle_ps(a2, a2, 0xff), b3));
    _mm_storeu_ps(out + 8, r2);

    __m128 a3 = _mm_loadu_ps(a + 12);
    __m128 r3 = _mm_add_ps(
        _mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a3, a3, 0x00), b0), _mm_mul_ps(_mm_shuffle_ps(a3, a3, 0x55), b1)),
        _mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a3, a3, 0xaa), b2), _mm_mul_ps(_mm_shuffle_ps(a3, a3, 0xff), b3)));
    _mm_storeu_ps(out + 12, r3);
}

/** Replaces 0x5F3829 (D3DXMatrixMultiply SSE2 path): replaces movlps/movhps split loads with movups + row shuffles,
    keeping exact row addition order so output is bit-exact with zero x87 spills. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static float *__stdcall
fast_matrix_mul(float *out, const float *a, const float *b)
{
    if (__builtin_expect(((u32)out - (u32)a + 63u) >= 127u && ((u32)out - (u32)b + 63u) >= 127u, 1)) {
        mul_matrix_rows(out, a, b);
        return out;
    }
    float tmp[16];
    mul_matrix_rows(tmp, a, b);
    _mm_storeu_ps(out + 0, _mm_loadu_ps(tmp + 0));
    _mm_storeu_ps(out + 4, _mm_loadu_ps(tmp + 4));
    _mm_storeu_ps(out + 8, _mm_loadu_ps(tmp + 8));
    _mm_storeu_ps(out + 12, _mm_loadu_ps(tmp + 12));
    return out;
}

/** Replaces 0x620770: scales the 3x3 upper-left of each bone matrix by scales[i].xyz while preserving column 3. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static void __thiscall
fast_scale_bones(u8 *pose, const u8 *const *skel, const float (*scales)[4])
{
    unsigned bones = *(const u16 *)(skel[0] + 0xa);
    float (*m)[16] = *(float (**)[16])(pose + 0x10);
    const __m128 keep_w = _mm_castsi128_ps(_mm_set_epi32(-1, 0, 0, 0));
    const __m128 keep_xyz = _mm_castsi128_ps(_mm_set_epi32(0, -1, -1, -1));
    for (unsigned i = 0; i < bones; i++) {
        __m128 s = _mm_loadu_ps(scales[i]);
        __m128 sx = _mm_shuffle_ps(s, s, 0x00);
        __m128 sy = _mm_shuffle_ps(s, s, 0x55);
        __m128 sz = _mm_shuffle_ps(s, s, 0xaa);
        __m128 r0 = _mm_loadu_ps(m[i] + 0);
        __m128 r1 = _mm_loadu_ps(m[i] + 4);
        __m128 r2 = _mm_loadu_ps(m[i] + 8);
        _mm_storeu_ps(m[i] + 0, _mm_or_ps(_mm_and_ps(_mm_mul_ps(r0, sx), keep_xyz), _mm_and_ps(r0, keep_w)));
        _mm_storeu_ps(m[i] + 4, _mm_or_ps(_mm_and_ps(_mm_mul_ps(r1, sy), keep_xyz), _mm_and_ps(r1, keep_w)));
        _mm_storeu_ps(m[i] + 8, _mm_or_ps(_mm_and_ps(_mm_mul_ps(r2, sz), keep_xyz), _mm_and_ps(r2, keep_w)));
    }
}

/** Replaces 0x5DABD0: zeroes count 16-byte blocks with SSE2 stores. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static void fast_zero_blocks(void *dst, u32 count)
{
    u8 *p = (u8 *)dst;
    __m128 zero = _mm_setzero_ps();
    for (u32 i = 0; i < count; i++, p += 16)
        _mm_storeu_ps((float *)p, zero);
}

SSE_FLOATS static inline float sin_poly(float t, int pos)
{
    float s2 = t * t;
    double d = s2;
    double v = pos ? (20.0 * (6.0 - d) + d * d) : (20.0 * (d - 6.0) - d * d);
    return (float)(v * (double)t * 0.008333330042660236);
}

SSE_FLOATS static inline float cos_poly(float t, int pos)
{
    float s2 = t * t;
    double d = s2;
    double v = pos ? ((30.0 - d) * (d * d + 360.0) - 10080.0) : ((d - 30.0) * (d * d + 360.0) + 10080.0);
    return (float)(v * 0.0013888899702578783);
}

/** Replaces 0x412CB0: stock degree-5/6 sin/cos polynomial using SSE2 instead of x87 fnstsw/store-forwarding stalls. */
SSE_FLOATS __attribute__((force_align_arg_pointer)) static void __cdecl
fast_sin_cos(float angle, float *out_sin, float *out_cos)
{
    if (angle == 0.f) {
        *out_sin = 0.f;
        *out_cos = 1.f;
        return;
    }
    int sin_pos = 1, cos_pos = 1;
    float x = angle;
    if (x < 0.f) {
        x = -x;
        sin_pos = 0;
    }
    if (!(x < 1e7f)) {
        *out_sin = 0.f;
        *out_cos = 1.f;
        return;
    }
    const double two_pi = 6.2831854820251465;
    const double pi = 3.1415927410125732;
    const double half_pi = 1.5707963705062866;
    if (x >= 25.132741928100586)
        x = (float)((double)x - (double)(int)((double)x * 0.15915493667125702) * two_pi);
    while ((double)x >= two_pi)
        x = (float)((double)x - two_pi);
    if ((double)x >= pi) {
        x = (float)((double)x - pi);
        sin_pos ^= 1;
        cos_pos = 0;
    }
    if ((double)x >= half_pi) {
        x = (float)(pi - (double)x);
        cos_pos ^= 1;
    }
    if ((double)x >= 0.9083185195922852) {
        float t = (float)(half_pi - (double)x);
        *out_sin = cos_poly(t, sin_pos);
        *out_cos = sin_poly(t, cos_pos);
    } else if (x >= 0.668318510055542f) {
        float t = (float)(half_pi - (double)x);
        *out_cos = cos_poly(x, cos_pos);
        *out_sin = cos_poly(t, sin_pos);
    } else {
        *out_sin = sin_poly(x, sin_pos);
        *out_cos = cos_poly(x, cos_pos);
    }
}

/** Replaces 0x5B7C90: returns 1 if any lane of two float4s differs (IEEE-754 exact including -0.0 and NaN). */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static u8 __thiscall fast_vec4_ne(const float *a, const float *b)
{
    return (u8)(_mm_movemask_ps(_mm_cmpeq_ps(_mm_loadu_ps(a), _mm_loadu_ps(b))) != 0xf);
}

/** Replaces 0x413160: row-vector float4 * mat4x4 using SSE2 instead of 45 x87 instructions. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static void __cdecl
fast_mat4_vec4(float *out, const float *m, const float *v)
{
    __m128 vv = _mm_loadu_ps(v);
    __m128 r = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(vv, vv, 0x00), _mm_loadu_ps(m + 0)),
                              _mm_mul_ps(_mm_shuffle_ps(vv, vv, 0x55), _mm_loadu_ps(m + 4))),
                   _mm_mul_ps(_mm_shuffle_ps(vv, vv, 0xaa), _mm_loadu_ps(m + 8))),
        _mm_mul_ps(_mm_shuffle_ps(vv, vv, 0xff), _mm_loadu_ps(m + 12)));
    _mm_storeu_ps(out, r);
}

/** Replaces 0x60EF80: upper-left 3x3 matrix inverse written into 4x4 out (leaves out untouched when |det| <= 100*FLT_EPSILON). */
SSE_VECTORS __attribute__((force_align_arg_pointer, used)) static float *__cdecl
fast_mat3_inv(float *out, const float *in)
{
    __m128 r0 = _mm_loadu_ps(in + 0);
    __m128 r1 = _mm_loadu_ps(in + 4);
    __m128 r2 = _mm_loadu_ps(in + 8);
    __m128 t0 = _mm_unpacklo_ps(r0, r1);
    __m128 t1 = _mm_unpackhi_ps(r0, r1);
    __m128 c0 = _mm_movelh_ps(t0, r2);
    __m128 c1 = _mm_shuffle_ps(t0, r2, _MM_SHUFFLE(0, 1, 3, 2));
    __m128 c2 = _mm_shuffle_ps(t1, r2, _MM_SHUFFLE(0, 2, 1, 0));
    __m128 c1_yzx = _mm_shuffle_ps(c1, c1, _MM_SHUFFLE(3, 0, 2, 1));
    __m128 c1_zxy = _mm_shuffle_ps(c1, c1, _MM_SHUFFLE(3, 1, 0, 2));
    __m128 c2_yzx = _mm_shuffle_ps(c2, c2, _MM_SHUFFLE(3, 0, 2, 1));
    __m128 c2_zxy = _mm_shuffle_ps(c2, c2, _MM_SHUFFLE(3, 1, 0, 2));
    __m128 p0 = _mm_sub_ps(_mm_mul_ps(c1_yzx, c2_zxy), _mm_mul_ps(c1_zxy, c2_yzx));
    __m128 dp = _mm_mul_ps(c0, p0);
    __m128 det_v = _mm_add_ss(_mm_add_ss(dp, _mm_shuffle_ps(dp, dp, 0x55)), _mm_shuffle_ps(dp, dp, 0xaa));
    const __m128 eps_p = _mm_castsi128_ps(_mm_set1_epi32(0x37480000));
    const __m128 eps_n = _mm_castsi128_ps(_mm_set1_epi32((int)0xb7480000u));
    if ((_mm_movemask_ps(_mm_and_ps(_mm_cmpge_ss(det_v, eps_n), _mm_cmple_ss(det_v, eps_p))) & 1) != 0)
        return out;
    __m128 one = _mm_castsi128_ps(_mm_set1_epi32(0x3f800000));
    __m128 inv = _mm_div_ss(one, det_v);
    inv = _mm_shuffle_ps(inv, inv, 0);
    __m128 c0_yzx = _mm_shuffle_ps(c0, c0, _MM_SHUFFLE(3, 0, 2, 1));
    __m128 c0_zxy = _mm_shuffle_ps(c0, c0, _MM_SHUFFLE(3, 1, 0, 2));
    __m128 p1 = _mm_sub_ps(_mm_mul_ps(c2_yzx, c0_zxy), _mm_mul_ps(c2_zxy, c0_yzx));
    __m128 p2 = _mm_sub_ps(_mm_mul_ps(c0_yzx, c1_zxy), _mm_mul_ps(c0_zxy, c1_yzx));
    const __m128 mask_xyz = _mm_castsi128_ps(_mm_set_epi32(0, -1, -1, -1));
    _mm_storeu_ps(out + 0, _mm_and_ps(_mm_mul_ps(p0, inv), mask_xyz));
    _mm_storeu_ps(out + 4, _mm_and_ps(_mm_mul_ps(p1, inv), mask_xyz));
    _mm_storeu_ps(out + 8, _mm_and_ps(_mm_mul_ps(p2, inv), mask_xyz));
    _mm_storeu_ps(out + 12, _mm_castsi128_ps(_mm_set_epi32(0x3f800000, 0, 0, 0)));
    return out;
}

/** Preserves edx across 0x60EF80, which stock code leaves untouched. */
__attribute__((naked)) static void mat3_inv_entry(void)
{
    __asm__("pushl %%edx\n\t"
            "pushl 12(%%esp)\n\t"
            "pushl 12(%%esp)\n\t"
            "call %P0\n\t"
            "addl $8, %%esp\n\t"
            "popl %%edx\n\t"
            "ret\n\t"
            : : "i"(fast_mat3_inv));
}

/** Transposes a 4x4 matrix and writes its first 3 rows (columns 0..2 of m) to dst. */
SSE_VECTORS static inline void fast_bone_t3(float *dst, const float *m)
{
    __m128 b0 = _mm_loadu_ps(m + 0);
    __m128 b1 = _mm_loadu_ps(m + 4);
    __m128 b2 = _mm_loadu_ps(m + 8);
    __m128 b3 = _mm_loadu_ps(m + 12);
    __m128 t0 = _mm_unpacklo_ps(b0, b1);
    __m128 t1 = _mm_unpacklo_ps(b2, b3);
    __m128 t2 = _mm_unpackhi_ps(b0, b1);
    __m128 t3 = _mm_unpackhi_ps(b2, b3);
    _mm_storeu_ps(dst + 0, _mm_movelh_ps(t0, t1));
    _mm_storeu_ps(dst + 4, _mm_movehl_ps(t1, t0));
    _mm_storeu_ps(dst + 8, _mm_movelh_ps(t2, t3));
}

/** Computes columns 0..2 of (a * b) directly into dst, bit-identical to 0x5EB38E followed by 0x5B7FB0. */
SSE_VECTORS static inline void fast_bone_mul_t3(float *dst, const float *a, const float *b)
{
    __m128 a0 = _mm_loadu_ps(a + 0);
    __m128 a1 = _mm_loadu_ps(a + 4);
    __m128 a2 = _mm_loadu_ps(a + 8);
    __m128 a3 = _mm_loadu_ps(a + 12);
    _MM_TRANSPOSE4_PS(a0, a1, a2, a3);
    __m128 b0 = _mm_loadu_ps(b + 0);
    __m128 b1 = _mm_loadu_ps(b + 4);
    __m128 b2 = _mm_loadu_ps(b + 8);
    __m128 b3 = _mm_loadu_ps(b + 12);
    __m128 c0 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(a0, _mm_shuffle_ps(b0, b0, 0x00)),
                              _mm_mul_ps(a1, _mm_shuffle_ps(b1, b1, 0x00))),
                   _mm_mul_ps(a2, _mm_shuffle_ps(b2, b2, 0x00))),
        _mm_mul_ps(a3, _mm_shuffle_ps(b3, b3, 0x00)));
    __m128 c1 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(a0, _mm_shuffle_ps(b0, b0, 0x55)),
                              _mm_mul_ps(a1, _mm_shuffle_ps(b1, b1, 0x55))),
                   _mm_mul_ps(a2, _mm_shuffle_ps(b2, b2, 0x55))),
        _mm_mul_ps(a3, _mm_shuffle_ps(b3, b3, 0x55)));
    __m128 c2 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(a0, _mm_shuffle_ps(b0, b0, 0xaa)),
                              _mm_mul_ps(a1, _mm_shuffle_ps(b1, b1, 0xaa))),
                   _mm_mul_ps(a2, _mm_shuffle_ps(b2, b2, 0xaa))),
        _mm_mul_ps(a3, _mm_shuffle_ps(b3, b3, 0xaa)));
    _mm_storeu_ps(dst + 0, c0);
    _mm_storeu_ps(dst + 4, c1);
    _mm_storeu_ps(dst + 8, c2);
}

/** Replaces 0x5B7FB0: transposes a 4x4 bone matrix and stores its first 3 rows into render_ctx's constant buffer. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static void __thiscall
fast_bone_transpose(u8 *render_ctx, u32 slot, const float *mat)
{
    u8 *buf = *(u8 **)(render_ctx + 0x44);
    fast_bone_t3((float *)(buf + 0x40 + slot * 48u), mat);
}

/** Replaces the per-bone skinning upload loops in 0x5BFB20 (0x5BFBC4..0x5BFC67) and 0x5BFCB0 (0x5BFD57..0x5BFDF8). */
SSE_VECTORS __attribute__((force_align_arg_pointer, used)) static void __stdcall
fast_upload_bones(const u32 *entries, int count, u8 *gfx_ctx, u8 *render_obj, const u8 *model, const u8 *alt_model)
{
    if (count <= 0)
        return;
    u8 *dst = *(u8 **)(*(u8 **)(gfx_ctx + 0x14) + 0x44) + 0x40;
    const u8 *const *banks = *(const u8 *const *const *)(render_obj + 8);
    const u8 *inv0 = model ? *(const u8 *const *)(model + 0x40) + 0x10 : NULL;
    const u8 *inv1 = alt_model ? *(const u8 *const *)(alt_model + 0x40) + 0x10 : NULL;
    for (int i = 0; i < count; i++, entries += 3, dst += 48) {
        u32 a_idx = entries[1];
        u32 b_idx = entries[2];
        const float *b = (const float *)(banks[b_idx >> 31] + ((b_idx & 0x7fffffffu) << 6));
        if (a_idx == b_idx) {
            fast_bone_t3((float *)dst, b);
        } else {
            u32 inv_slot = entries[0];
            const u8 *inv = ((int)inv_slot < 0) ? inv1 : inv0;
            const float *a = (const float *)(inv + ((inv_slot & 0x7fffffffu) << 6));
            fast_bone_mul_t3((float *)dst, a, b);
        }
    }
}

__attribute__((naked)) static void bone_loop_5bfb20(void)
{
    __asm__("pushl 0x64(%%esp)\n\t"
            "pushl 0x64(%%esp)\n\t"
            "pushl 0x18(%%esp)\n\t"
            "pushl %%ebx\n\t"
            "pushl %%esi\n\t"
            "pushl %%ebp\n\t"
            "call %P0\n\t"
            "movl $0x5bfc67, %%eax\n\t"
            "jmp *%%eax\n\t"
            : : "i"(fast_upload_bones));
}

__attribute__((naked)) static void bone_loop_5bfcb0(void)
{
    __asm__("pushl 0x64(%%esp)\n\t"
            "pushl 0x64(%%esp)\n\t"
            "pushl 0x18(%%esp)\n\t"
            "pushl %%ebx\n\t"
            "pushl %%esi\n\t"
            "pushl %%ebp\n\t"
            "call %P0\n\t"
            "movl $0x5bfdf8, %%eax\n\t"
            "jmp *%%eax\n\t"
            : : "i"(fast_upload_bones));
}

struct quad_node {
    float cx, cy, cz, unk, half;
    u32 payload, pad[2];
    const struct quad_node *child[4];
};
struct quad_out {
    u32 items[0x13f];
    u32 pad;
    u32 count;
};

/** Replaces 0x42F6B0: iterative SSE2 quadtree DFS preserving exact visit order, strict NaN-skip inequalities, and 0x13F cap. */
SSE_VECTORS __attribute__((force_align_arg_pointer, used)) static void __cdecl
fast_quad_query(void *tree, struct quad_out *out, const struct quad_node *root, const float *rect)
{
    (void)tree;
    if (!root || out->count >= 0x13fu)
        return;
    const __m128 rv = _mm_loadu_ps(rect);
    const __m128 r_max = _mm_shuffle_ps(rv, rv, 0xdd);
    const __m128 r_min = _mm_shuffle_ps(rv, rv, 0x88);
    const __m128 neg_mask = _mm_castsi128_ps(_mm_set_epi32(0, 0, (int)0x80000000u, (int)0x80000000u));
    const struct quad_node *stack[128];
    unsigned sp = 0;
    stack[sp++] = root;
    while (sp) {
        const struct quad_node *n = stack[--sp];
        out->items[out->count++] = n->payload;
        if (out->count >= 0x13fu)
            return;
        __m128 c = _mm_loadu_ps(&n->cx);
        __m128 cxz = _mm_shuffle_ps(c, c, 0x88);
        __m128 h = _mm_shuffle_ps(_mm_load_ss(&n->half), _mm_load_ss(&n->half), 0);
        __m128 bounds = _mm_add_ps(cxz, _mm_xor_ps(h, neg_mask));
        __m128 lhs = _mm_shuffle_ps(bounds, r_min, 0x44);
        __m128 rhs = _mm_shuffle_ps(r_max, bounds, 0xe4);
        int mask = _mm_movemask_ps(_mm_cmplt_ps(lhs, rhs));
        if ((mask & 0xc) == 0xc && n->child[3]) {
            if (sp < 128) stack[sp++] = n->child[3];
            else fast_quad_query(tree, out, n->child[3], rect);
        }
        if ((mask & 0x9) == 0x9 && n->child[2]) {
            if (sp < 128) stack[sp++] = n->child[2];
            else fast_quad_query(tree, out, n->child[2], rect);
        }
        if ((mask & 0x6) == 0x6 && n->child[1]) {
            if (sp < 128) stack[sp++] = n->child[1];
            else fast_quad_query(tree, out, n->child[1], rect);
        }
        if ((mask & 0x3) == 0x3 && n->child[0]) {
            if (sp < 128) stack[sp++] = n->child[0];
            else fast_quad_query(tree, out, n->child[0], rect);
        }
    }
}

/** Preserves edx across 0x42F6B0: 0x42F81B keeps out live in edx across the call. */
__attribute__((naked)) static void quad_query_entry(void)
{
    __asm__("pushl %%edx\n\t"
            "pushl 20(%%esp)\n\t"
            "pushl 20(%%esp)\n\t"
            "pushl 20(%%esp)\n\t"
            "pushl 20(%%esp)\n\t"
            "call %P0\n\t"
            "addl $16, %%esp\n\t"
            "popl %%edx\n\t"
            "ret\n\t"
            : : "i"(fast_quad_query));
}

SSE_VECTORS static inline void fast_mat4_mul_inline(float *out, const float *a, const float *b)
{
    __m128 b0 = _mm_loadu_ps(b + 0);
    __m128 b1 = _mm_loadu_ps(b + 4);
    __m128 b2 = _mm_loadu_ps(b + 8);
    __m128 b3 = _mm_loadu_ps(b + 12);
    __m128 a0 = _mm_loadu_ps(a + 0);
    __m128 a1 = _mm_loadu_ps(a + 4);
    __m128 a2 = _mm_loadu_ps(a + 8);
    __m128 a3 = _mm_loadu_ps(a + 12);
    __m128 r0 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a0, a0, 0x00), b0),
                              _mm_mul_ps(_mm_shuffle_ps(a0, a0, 0x55), b1)),
                   _mm_mul_ps(_mm_shuffle_ps(a0, a0, 0xaa), b2)),
        _mm_mul_ps(_mm_shuffle_ps(a0, a0, 0xff), b3));
    __m128 r1 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a1, a1, 0x00), b0),
                              _mm_mul_ps(_mm_shuffle_ps(a1, a1, 0x55), b1)),
                   _mm_mul_ps(_mm_shuffle_ps(a1, a1, 0xaa), b2)),
        _mm_mul_ps(_mm_shuffle_ps(a1, a1, 0xff), b3));
    __m128 r2 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a2, a2, 0x00), b0),
                              _mm_mul_ps(_mm_shuffle_ps(a2, a2, 0x55), b1)),
                   _mm_mul_ps(_mm_shuffle_ps(a2, a2, 0xaa), b2)),
        _mm_mul_ps(_mm_shuffle_ps(a2, a2, 0xff), b3));
    __m128 r3 = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_mul_ps(_mm_shuffle_ps(a3, a3, 0x00), b0),
                              _mm_mul_ps(_mm_shuffle_ps(a3, a3, 0x55), b1)),
                   _mm_mul_ps(_mm_shuffle_ps(a3, a3, 0xaa), b2)),
        _mm_mul_ps(_mm_shuffle_ps(a3, a3, 0xff), b3));
    _mm_storeu_ps(out + 0, r0);
    _mm_storeu_ps(out + 4, r1);
    _mm_storeu_ps(out + 8, r2);
    _mm_storeu_ps(out + 12, r3);
}

/** Replaces 0x622960: full SSE2 bone-tree evaluation inlining 0x6206E0, 0x5EB38E, and 0x620770. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static void __thiscall
fast_bone_tree(u8 *pose, const float *root_mat, const float *scale)
{
    const u8 *model = *(const u8 *const *)(pose + 0xc);
    const u8 *group = *(const u8 *const *)(model + 0x30);
    const u8 *const *skels = *(const u8 *const *const *)(group + 0xc);
    const u8 *skel = skels[*(const u32 *)(pose + 4)];
    if (*(const u32 *)(pose + 0x14)) {
        typedef void(__thiscall * attached_fn)(u8 *, const u8 *, const float *);
        ((attached_fn)0x6226f0)(pose, skel, scale);
        fast_scale_bones(pose, (const u8 *const *)skel, (const float (*)[4])scale);
        return;
    }
    const u8 *hdr = *(const u8 *const *)skel;
    unsigned bones = *(const u16 *)(hdr + 0xa);
    if (!bones)
        return;
    const float *root = *(const float *const *)(pose + 0x34);
    if (!root)
        root = root_mat;
    float (*mats)[16] = *(float (**)[16])(pose + 0x10);
    int roots = (int)(((*(const u32 *)hdr) >> 1) & 0x7fffu) + 1;
    const short *skip_tbl = (const short *)(hdr + 0xc + 2 * (int)*(const short *)(hdr + 6));
    for (int idx = 0, r = 0; r < roots; r++) {
        fast_mat4_mul_inline(mats[idx], mats[idx], root);
        idx += 1 + (int)skip_tbl[r];
    }
    const u8 *nodes = *(const u8 *const *)(skel + 4);
    const __m128 keep_xyz = _mm_castsi128_ps(_mm_set_epi32(0, -1, -1, -1));
    const __m128 keep_w = _mm_castsi128_ps(_mm_set_epi32(-1, 0, 0, 0));
    const __m128 ones = _mm_castsi128_ps(_mm_set1_epi32(0x3f800000));
    for (unsigned i = 1; i < bones; i++) {
        int par = *(const int *)(nodes + i * 0x30u + 0xcu);
        if (par < 0 || (unsigned)par >= bones)
            continue;
        __m128 ps = _mm_loadu_ps(scale + par * 4);
        if ((_mm_movemask_ps(_mm_cmpeq_ps(ps, ones)) & 7) != 7) {
            __m128 tr = _mm_loadu_ps(mats[i] + 12);
            _mm_storeu_ps(mats[i] + 12, _mm_or_ps(_mm_and_ps(_mm_mul_ps(tr, ps), keep_xyz), _mm_and_ps(tr, keep_w)));
        }
        fast_mat4_mul_inline(mats[i], mats[i], mats[par]);
    }
    for (unsigned i = 0; i < bones; i++) {
        __m128 sv = _mm_loadu_ps(scale + i * 4);
        if ((_mm_movemask_ps(_mm_cmpeq_ps(sv, ones)) & 7) == 7)
            continue;
        __m128 sx = _mm_shuffle_ps(sv, sv, 0x00);
        __m128 sy = _mm_shuffle_ps(sv, sv, 0x55);
        __m128 sz = _mm_shuffle_ps(sv, sv, 0xaa);
        __m128 r0 = _mm_loadu_ps(mats[i] + 0);
        __m128 r1 = _mm_loadu_ps(mats[i] + 4);
        __m128 r2 = _mm_loadu_ps(mats[i] + 8);
        _mm_storeu_ps(mats[i] + 0, _mm_or_ps(_mm_and_ps(_mm_mul_ps(r0, sx), keep_xyz), _mm_and_ps(r0, keep_w)));
        _mm_storeu_ps(mats[i] + 4, _mm_or_ps(_mm_and_ps(_mm_mul_ps(r1, sy), keep_xyz), _mm_and_ps(r1, keep_w)));
        _mm_storeu_ps(mats[i] + 8, _mm_or_ps(_mm_and_ps(_mm_mul_ps(r2, sz), keep_xyz), _mm_and_ps(r2, keep_w)));
    }
}

typedef long(__stdcall *nt_delay_exec_fn)(unsigned char alertable, const LARGE_INTEGER *interval);
static nt_delay_exec_fn pacer_nt_delay;
static int pacer_nt_resolved;

/** Replaces the Sleep(0) busy-wait loop in 0x5CA3C5..0x5CA3FB while keeping Present before wait unchanged. */
__attribute__((force_align_arg_pointer, used)) static unsigned long long __stdcall
fast_pacer_wait(const unsigned long long *last_end_ptr, unsigned long long target_delta, unsigned long long freq)
{
    if (!pacer_nt_resolved) {
        HMODULE ntdll = GetModuleHandleA("ntdll.dll");
        if (ntdll)
            pacer_nt_delay = (nt_delay_exec_fn)(void *)GetProcAddress(ntdll, "NtDelayExecution");
        pacer_nt_resolved = 1;
    }
    unsigned long long last_end = *last_end_ptr;
    unsigned long long sleep_thresh = freq / 200ULL;
    unsigned long long spin_margin = freq / 400ULL;
    for (;;) {
        LARGE_INTEGER li;
        QueryPerformanceCounter(&li);
        unsigned long long now = (unsigned long long)li.QuadPart;
        unsigned long long elapsed = now - last_end;
        if (elapsed >= target_delta)
            return now;
        unsigned long long rem = target_delta - elapsed;
        if (pacer_nt_delay && freq && rem > sleep_thresh) {
            unsigned long long ticks = rem - spin_margin;
            if (ticks > freq)
                ticks = freq;
            LARGE_INTEGER delay;
            delay.QuadPart = -(long long)((ticks * 10000000ULL) / freq);
            pacer_nt_delay(0, &delay);
            continue;
        }
        YieldProcessor();
    }
}

__attribute__((naked)) static void pacer_wait_entry(void)
{
    __asm__("pushl 0x14(%%esp)\n\t"
            "pushl 0x14(%%esp)\n\t"
            "pushl 0x24(%%esp)\n\t"
            "pushl 0x24(%%esp)\n\t"
            "leal 0x1a8(%%esi), %%eax\n\t"
            "pushl %%eax\n\t"
            "call %P0\n\t"
            "movl %%eax, %%ebx\n\t"
            "movl %%edx, %%ebp\n\t"
            "movl $0x5ca3fb, %%eax\n\t"
            "jmp *%%eax\n\t"
            : : "i"(fast_pacer_wait));
}

/** Replaces 0x5B8040: SSE2 material bind avoiding 16 scalar stores and 200-byte rep movsd. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static void __thiscall
fast_bind_material(u8 *self, const u8 *mat, u8 *textures, u32 tex_offset)
{
    __m128i ones = _mm_set1_epi32(1);
    _mm_storeu_si128((__m128i *)(self + 0x2c), ones);
    _mm_storeu_si128((__m128i *)(self + 0x3c), ones);
    _mm_storeu_si128((__m128i *)(self + 0x4c), ones);
    _mm_storeu_si128((__m128i *)(self + 0x5c), ones);
    u32 flags = *(const u32 *)(self + 0x308);
    if ((flags & 0x200u) && !(*(const u32 *)(self + 0x3bc) & 0x80u)) {
        u32 eq = (u32)(self + 0x234), mc = (u32)mat;
        __asm__ volatile("call *%2"
                         : "+a"(eq), "+c"(mc)
                         : "r"(0x5b1550)
                         : "st", GAME_CALL_CLOBBERS, "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7");
        if ((eq & 0xffu) == 0)
            *(u32 *)(self + 0x3bc) |= 0x80u;
    }
    u8 *dst = self + 0x234;
    for (int i = 0; i < 12; i++)
        _mm_storeu_si128((__m128i *)(dst + i * 16), _mm_loadu_si128((const __m128i *)(mat + i * 16)));
    *(u32 *)(dst + 192) = *(const u32 *)(mat + 192);
    *(u32 *)(dst + 196) = *(const u32 *)(mat + 196);
    if (textures)
        (*(u32 *)(textures + 4))++;
    u8 *old = *(u8 **)(self + 0x304);
    if (old && --(*(u32 *)(old + 4)) == 0) {
        typedef void(__thiscall * dtor_fn)(u8 *);
        ((dtor_fn)(*(void ***)old)[2])(old);
    }
    *(u8 **)(self + 0x304) = textures;
    if (tex_offset) {
        u16 n = *(const u16 *)mat;
        u8 *slot = self + 0x23c;
        for (u16 i = 0; i < n; i++, slot += 12)
            *(u16 *)slot = (u16)(*(u16 *)slot + (u16)tex_offset);
    }
    u32 dirty = *(u32 *)(self + 0x3bc);
    if (*(u32 *)(self + 0x32c))
        dirty |= 0x400u;
    else
        dirty &= ~0x400u;
    dirty |= 0x140u;
    *(u32 *)(self + 0x3bc) = dirty;
    if ((flags & 0x100u) && !(dirty & 2u)) {
        typedef void(__thiscall * apply_fn)(u8 *, u8 *, u8 *);
        ((apply_fn)0x60d850)(self, self + 0x234, textures);
    }
}

#endif
