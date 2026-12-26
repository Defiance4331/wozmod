#ifndef WOZMOD_TERRAIN_EMIT_H
#define WOZMOD_TERRAIN_EMIT_H

#include <emmintrin.h>

struct terrain_cell { unsigned flags; short height; unsigned short tile[3]; unsigned char kind, shape, more[6]; };
struct terrain_tile { unsigned short texture, uv, colour[4]; };
struct terrain_in {
    const struct terrain_cell *cells;       /* 0xC25910 */
    const struct terrain_tile *tiles;       /* 0xC25928 */
    const unsigned char (*uvs)[8];          /* 0xC2592C */
    const float (*colours)[4];              /* 0xC25930 */
    const float (*tints)[4];                /* 0xC0F970 + 160 * view */
    const unsigned (*grid)[4];              /* 0x1413200 + 0x600 * view */
    const unsigned char *mask;              /* 0xC0FB10 + 5 * 0x1E90 * view */
    const unsigned char *rect;              /* 0xC0FAF0 + 4 * view */
    unsigned width, skipped;                /* 0xC25960, the texture 0x522190 leaves out */
    float scale, bias;                      /* 0x79A8C8 and 0x79A8BC by the stage's light kind */
};
_Static_assert(sizeof(struct terrain_cell) == 20 && sizeof(struct terrain_tile) == 12, "terrain strides");
/** Appends the four-vertex tiles of the cells in view, as 0x5225D0 does for layers 0 to 2, to rings: the current set's
    first slot of the scene's 18, where layer and turned pick slot 3 * (2 * layer + turned). A layer stops at a full
    ring. Grows box, the lows x, y, z, w and then the highs. SSE single precision rounds as the game's 24-bit x87 control
    word does. A window the grid cannot hold, which 0x524780 stores for a camera past the map's edge, shows no tile. */
static unsigned char terrain_ring_opaque[6];

__attribute__((target("sse2"), force_align_arg_pointer))
static void terrain_emit(const struct terrain_in *t, struct ground_ring *rings, float *box)
{
    static float terrain_u[256];
    for (int i = 0; i < 6; i++)
        terrain_ring_opaque[i] = 1;
    if (terrain_u[255] == 0)
        for (int i = 0; i < 256; i++)
            _mm_store_ss(terrain_u + i, _mm_div_ss(_mm_cvtsi32_ss(_mm_setzero_ps(), i), _mm_set_ss(255)));
    const __m128 scale = _mm_set_ps(1, t->scale, t->scale, t->scale), bias = _mm_set_ps(0, t->bias, t->bias, t->bias);
    const __m128 to_byte = _mm_set_ps(1.9921875f, 1, 1, 1);
    const __m128i alpha_ff = _mm_set1_epi32((int)0xff000000u);
    int least = 32767, most = -32768, west = 1 << 20, east = -1, north = 1 << 20, south = -1;
    unsigned open = 7, x0 = t->rect[0], x1 = t->rect[2], y0 = t->rect[1], y1 = t->rect[3], stride = t->width + 1;
    if (x1 - x0 > GROUND_SIDE || y1 - y0 > GROUND_SIDE)
        return;
    for (unsigned z = y0; z < y1; z++) {
        const struct terrain_cell *row = t->cells + stride * z;
        for (unsigned at = 0; at < x1 - x0 && x1 > x0; at += 32) {
            unsigned bits = t->grid[z - y0][at / 32];
            if (x1 - x0 - at < 32)
                bits &= (1u << (x1 - x0 - at)) - 1;
            for (; bits; bits &= bits - 1) {
                unsigned x = x0 + at + __builtin_ctz(bits);
                if (t->mask[(z * 250 + x) >> 3] >> ((x + z * 2) & 7) & 1)
                    continue;
                const struct terrain_cell *c = row + x;
                if ((c->tile[0] == 0xffff || !(open & 1)) && (c->tile[1] == 0xffff || !(open & 2))
                    && (c->tile[2] == 0xffff || !(open & 4)))
                    continue;
                unsigned turned = c->shape & 1, drawn = 0;
                static const unsigned char order[2][4] = {{3, 2, 1, 0}, {2, 3, 0, 1}};
                const struct terrain_cell *corner[4] = {c, c + 1, c + stride, c + stride + 1};
                __m128 place[4], tint[4];
                for (unsigned i = 0; i < 4; i++) {
                    unsigned k = order[turned][i];
                    place[i] = _mm_cvtepi32_ps(_mm_set_epi32(0, (z + (k >> 1)) * 500, corner[k]->height, (x + (k & 1)) * 500));
                    tint[i] = _mm_loadu_ps(t->tints[corner[k]->kind & 0x7f]);
                }
                for (unsigned layer = 0; layer < 3; layer++) {
                    unsigned id = c->tile[layer];
                    if (id == 0xffff || !(open >> layer & 1))
                        continue;
                    const struct terrain_tile *tile = t->tiles + id;
                    if (tile->texture == t->skipped)
                        continue;
                    struct ground_ring *r = rings + 3 * (2 * layer + turned);
                    if (r->end <= r->next + GROUND_QUAD_BYTES || r->cursor >= r->limit) {
                        open &= ~(1u << layer);
                        continue;
                    }
                    struct ground_command *k = r->cursor++;
                    k->texture = tile->texture, k->type = 4, k->count = 4;
                    k->first = (unsigned)(r->next - r->base) / 36;
                    float *v = (float *)r->next;
                    r->last = r->next, r->next += GROUND_QUAD_BYTES;
                    const unsigned char *uv = t->uvs[tile->uv];
                    __m128i rgba[4];
                    for (unsigned i = 0; i < 4; i++) {
                        __m128 shade = _mm_add_ps(_mm_mul_ps(_mm_loadu_ps(t->colours[tile->colour[i]]), scale), bias);
                        rgba[i] = _mm_cvttps_epi32(_mm_mul_ps(_mm_mul_ps(shade, tint[i]), to_byte));
                    }
                    rgba[0] = _mm_packus_epi16(_mm_packs_epi32(rgba[0], rgba[1]), _mm_packs_epi32(rgba[2], rgba[3]));
                    unsigned ring_i = 2 * layer + turned;
                    if (terrain_ring_opaque[ring_i]
                        && _mm_movemask_epi8(_mm_cmpeq_epi8(_mm_and_si128(rgba[0], alpha_ff), alpha_ff)) != 0xffff)
                        terrain_ring_opaque[ring_i] = 0;
                    const __m128i normal_yz = _mm_cvtsi32_si128((int)0xbf800000);
                    for (unsigned i = 0; i < 4; i++, v += 9, uv += 2) {
                        __m128i colour_u = _mm_unpacklo_epi32(rgba[0], _mm_castps_si128(_mm_load_ss(terrain_u + uv[0])));
                        _mm_storeu_ps(v, place[i]);
                        _mm_storeu_si128((__m128i *)(v + 4), _mm_unpacklo_epi64(normal_yz, colour_u));
                        _mm_store_ss(v + 8, _mm_load_ss(terrain_u + uv[1]));
                        rgba[0] = _mm_srli_si128(rgba[0], 4);
                    }
                    drawn = 1;
                }
                if (drawn) {
                    for (unsigned i = 0; i < 4; i++) {
                        int h = corner[i]->height;
                        least = h < least ? h : least, most = h > most ? h : most;
                    }
                    west = (int)x < west ? (int)x : west, east = (int)x > east ? (int)x : east;
                    north = (int)z < north ? (int)z : north, south = z;
                }
            }
        }
    }
    if (east >= 0) {
        __m128 low = _mm_cvtepi32_ps(_mm_set_epi32(0, north * 500, least, west * 500));
        __m128 high = _mm_cvtepi32_ps(_mm_set_epi32(0, (south + 1) * 500, most, (east + 1) * 500));
        float w0 = box[3], w1 = box[7];
        _mm_storeu_ps(box, _mm_min_ps(_mm_loadu_ps(box), low)), _mm_storeu_ps(box + 4, _mm_max_ps(_mm_loadu_ps(box + 4), high));
        box[3] = w0, box[7] = w1;
    }
}
#endif
