/** The Direct3D states that the draw of the distant soldiers sets, and how the game gets its own back. The draw sets
    states only through the set_ functions here, and record_own_states calls each of them. */
enum { D3DRS_ZENABLE = 7, D3DRS_ZWRITEENABLE = 14, D3DRS_ALPHATESTENABLE = 15, D3DRS_SRCBLEND = 19,
       D3DRS_DESTBLEND = 20, D3DRS_CULLMODE = 22, D3DRS_ZFUNC = 23, D3DRS_ALPHAREF = 24, D3DRS_ALPHAFUNC = 25,
       D3DRS_ALPHABLENDENABLE = 27, D3DRS_FOGENABLE = 28, D3DRS_SEPARATEALPHABLENDENABLE = 206 };
enum { D3DCMP_LESSEQUAL = 4, D3DCMP_GREATER = 5, D3DCULL_CW = 2, D3DBLEND_SRCALPHA = 5,
       D3DBLEND_INVSRCALPHA = 6 };
/** Vertex sampler 0 (D3DVERTEXTEXTURESAMPLER0). */
enum { VERTEX_TEXTURE = 257 };
static int set_states(void *dev, const u32 (*states)[2], unsigned count)
{
    for (unsigned i = 0; i < count; i++)
        if (RC(dev, 57, 3)(dev, states[i][0], states[i][1]) < 0)
            return 0;
    return 1;
}
/** How the parts of a model are drawn, as 0x5BF600 does it: the opaque ones (solid without alpha test or blend, then
    fading with both), then of the see-through ones the solid pixels, which hide what is behind them, and last their
    soft edges, which do not. */
enum { OPAQUE_PARTS, OPAQUE_FADING, SOLID_PIXELS, SOFT_EDGES, DRAW_STEPS };
static const u32 step_states[DRAW_STEPS][5][2] = {
    {{D3DRS_ALPHATESTENABLE, 0}, {D3DRS_ALPHABLENDENABLE, 0}, {D3DRS_ALPHAFUNC, D3DCMP_GREATER}, {D3DRS_ALPHAREF, 0},
     {D3DRS_ZWRITEENABLE, 1}},
    {{D3DRS_ALPHATESTENABLE, 1}, {D3DRS_ALPHABLENDENABLE, 1}, {D3DRS_ALPHAFUNC, D3DCMP_GREATER}, {D3DRS_ALPHAREF, 0},
     {D3DRS_ZWRITEENABLE, 1}},
    {{D3DRS_ALPHATESTENABLE, 1}, {D3DRS_ALPHABLENDENABLE, 1}, {D3DRS_ALPHAFUNC, D3DCMP_GREATER}, {D3DRS_ALPHAREF, 192},
     {D3DRS_ZWRITEENABLE, 1}},
    {{D3DRS_ALPHATESTENABLE, 1}, {D3DRS_ALPHABLENDENABLE, 1}, {D3DRS_ALPHAFUNC, D3DCMP_LESSEQUAL},
     {D3DRS_ALPHAREF, 192}, {D3DRS_ZWRITEENABLE, 0}},
};
/** Sets what the whole draw shares, with view as the matrix and pixel_shader as the pixel shader. Returns 0 or an error
    number. */
static int set_scene(void *dev, const float *view, void *pixel_shader)
{
    static const u32 states[][2] = {{D3DRS_ZENABLE, 1},
                                    {D3DRS_ZFUNC, D3DCMP_LESSEQUAL},
                                    {D3DRS_FOGENABLE, 0},
                                    {D3DRS_ALPHATESTENABLE, 1},
                                    {D3DRS_CULLMODE, D3DCULL_CW},
                                    {D3DRS_ALPHABLENDENABLE, 1},
                                    {D3DRS_SRCBLEND, D3DBLEND_SRCALPHA},
                                    {D3DRS_DESTBLEND, D3DBLEND_INVSRCALPHA},
                                    {D3DRS_SEPARATEALPHABLENDENABLE, 0}};
    if (!set_states(dev, states, sizeof states / sizeof *states))
        return 21;
    if (RC(dev, 87, 2)(dev, (u32)rd) < 0 || RC(dev, 92, 2)(dev, (u32)rv) < 0
        || RC(dev, 107, 2)(dev, (u32)pixel_shader) < 0 || RC(dev, 94, 4)(dev, 0, (u32)view, 4) < 0)
        return 22;
    if (RC(dev, 102, 3)(dev, 1, 0x80000001) < 0)
        return 24;
    float c[2][4];
    shader_constants(c);
    if (RC(dev, 65, 3)(dev, VERTEX_TEXTURE, (u32)pe_tex) < 0)
        return 28;
    for (u32 t = 5; t <= 7; t++)
        RC(dev, 69, 4)(dev, VERTEX_TEXTURE, t, t == 7 ? 0 : 1);
    RC(dev, 69, 4)(dev, VERTEX_TEXTURE, 1, 3), RC(dev, 69, 4)(dev, VERTEX_TEXTURE, 2, 3);
    return RC(dev, 94, 4)(dev, 5, (u32)c, 2) < 0 ? 28 : 0;
}
static int set_light(void *dev, const float (*light)[4], const float *from)
{
    return RC(dev, 109, 4)(dev, 0, (u32)light, 7) >= 0 && RC(dev, 109, 4)(dev, 10, (u32)light[10], 1) >= 0
           && RC(dev, 94, 4)(dev, 4, (u32)from, 1) >= 0;
}
static int set_step(void *dev, int step)
{
    return set_states(dev, step_states[step], sizeof step_states[step] / sizeof *step_states[step]);
}
static int set_mesh(void *dev, void *texture, void *vertices, void *indices, void **last_tex, void **last_vb,
                    void **last_ib)
{
    if (*last_tex != texture) {
        if (RC(dev, 65, 3)(dev, 0, (u32)texture) < 0)
            return 0;
        *last_tex = texture;
    }
    if (*last_ib != indices) {
        if (RC(dev, 104, 2)(dev, (u32)indices) < 0)
            return 0;
        *last_ib = indices;
    }
    if (*last_vb != vertices) {
        if (RC(dev, 100, 5)(dev, 0, (u32)vertices, 0, sizeof(struct pe_vertex)) < 0)
            return 0;
        *last_vb = vertices;
    }
    return 1;
}
/** Draws the mesh count times, by the items of buffer from first on. */
static int set_instances(void *dev, void *buffer, u32 first, u32 count, u32 *last_first, u32 *last_count)
{
    const u32 size = sizeof(struct res_item);
    if (*last_count != count) {
        if (RC(dev, 102, 3)(dev, 0, 0x40000000 | count) < 0)
            return 0;
        *last_count = count;
    }
    if (*last_first != first) {
        if (RC(dev, 100, 5)(dev, 1, (u32)buffer, first * size, size) < 0)
            return 0;
        *last_first = first;
    }
    return 1;
}
static int set_tint(void *dev, const float *colors)
{
    return RC(dev, 109, 4)(dev, 7, (u32)colors, 3) >= 0;
}

/** A state block of the states above, or 0 until the first draw and where Direct3D refuses it. */
static void *own_states;
static int own_states_refused;
/** Releases own_states. Call before a Reset, which a state block does not outlive. */
static void forget_own_states(void)
{
    drop_gpu(&own_states);
    own_states_refused = 0;
}
/** Makes own_states. Needs what res_init makes. The values do not matter, as each draw captures the game's. */
static int record_own_states(void *dev)
{
    static const float zero[11][4];
    void *t = (void *)1, *v = (void *)1, *i = (void *)1;
    u32 lf = ~0u, lc = ~0u;
#ifdef WOZMOD_EARLY_Z_H
    ez_flush_rs(dev, 0, 0);
    if (ez_cur_ps_valid)
        ez_flush_ps(dev, ez_cur_ps);
#endif
#ifdef WOZMOD_CONST_CACHE_H
    const_cache_flush_constants(dev);
#endif
    if (RC(dev, 60, 1)(dev) < 0)
        return 0;
#ifdef WOZMOD_CONST_CACHE_H
    const_cache_recording = 1;
#endif
    int named = !set_scene(dev, zero[0], rp) && set_light(dev, zero, zero[0]) && set_step(dev, OPAQUE_PARTS)
                && set_mesh(dev, 0, 0, 0, &t, &v, &i) && set_instances(dev, stream, 0, 1, &lf, &lc)
                && set_tint(dev, zero[0]);
#ifdef WOZMOD_CONST_CACHE_H
    const_cache_recording = 0;
#endif
    if (RC(dev, 61, 2)(dev, (u32)&own_states) < 0)
        own_states = 0;
    if (!named)
        drop_gpu(&own_states);
    return own_states != 0;
}
/** The game's states: in own_states, with the places of its vertex streams, or in a block of the whole device. */
struct kept_states {
    void *whole;
    struct {
        void *buffer;
        u32 offset, stride;
    } streams[2];
};
static void drop_streams(struct kept_states *k)
{
    for (u32 i = 0; i < 2; i++)
        drop_gpu(&k->streams[i].buffer);
}
static int keep_own_states(void *dev, struct kept_states *k)
{
    if (!own_states && !own_states_refused && !record_own_states(dev)) {
        own_states_refused = 1;
        note_value("distant soldiers: Direct3D refused a state block, so each draw saves the whole device:", 1);
    }
    if (!own_states)
        return 0;
    int ok = RC(own_states, 4, 1)(own_states) >= 0;
    /* A recorded block leaves out the offset of a stream, which the game takes to be as it set it (0x484050).
       https://github.com/doitsujin/dxvk/blob/master/src/d3d9/d3d9_stateblock.h */
    for (u32 i = 0; i < 2; i++)
        ok &= RC(dev, 101, 5)(dev, i, (u32)&k->streams[i].buffer, (u32)&k->streams[i].offset,
                              (u32)&k->streams[i].stride) >= 0;
    if (!ok)
        drop_streams(k);
    return ok;
}
/** Keeps the game's states in k, for one give_back_states. Returns Direct3D's error, below 0, when it cannot, and nothing
    may be drawn. */
static long keep_states(void *dev, struct kept_states *k)
{
    *k = (struct kept_states){0};
#ifdef WOZMOD_EARLY_Z_H
    ez_flush_rs(dev, 0, 0);
    if (ez_cur_ps_valid)
        ez_flush_ps(dev, ez_cur_ps);
#endif
#ifdef WOZMOD_CONST_CACHE_H
    const_cache_flush_constants(dev);
#endif
    return keep_own_states(dev, k) ? 0 : (long)RC(dev, 59, 3)(dev, 1, (u32)&k->whole);
}
/** Returns Direct3D's last error, below 0, when a state did not come back. */
static long give_back_states(void *dev, struct kept_states *k)
{
    RC(dev, 102, 3)(dev, 0, 1);
    RC(dev, 102, 3)(dev, 1, 1);
    void *block = k->whole ? k->whole : own_states;
    long result = RC(block, 5, 1)(block);
#ifdef WOZMOD_CONST_CACHE_H
    const_cache_invalidate();
#endif
#ifdef WOZMOD_EARLY_Z_H
    ez_invalidate_device_state();
#endif
    for (u32 i = 0; i < 2 && !k->whole; i++) {
        long placed = RC(dev, 100, 5)(dev, i, (u32)k->streams[i].buffer, k->streams[i].offset, k->streams[i].stride);
        result = placed < 0 ? placed : result;
    }
    drop_streams(k);
    drop_gpu(&k->whole);
    return result;
}
