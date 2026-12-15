#ifndef WOZMOD_INFLATE_H
#define WOZMOD_INFLATE_H

/* Bounds-checked RFC 1951 raw DEFLATE decompressor (stored, fixed Huffman, dynamic Huffman).
 * Returns 1 on exact match (output fills out_len bytes cleanly), 0 on any corrupt/truncated stream.
 * Zero heap allocations; uses fixed stack tables. */

#include <stdint.h>

struct inf_bits {
    const uint8_t *src;
    uint32_t len, pos, buf;
    int cnt;
};

struct inf_huff {
    uint16_t count[16];
    uint16_t sym[288];
};

static inline int inf_need(struct inf_bits *b, int n)
{
    while (b->cnt < n) {
        if (b->pos >= b->len)
            return 0;
        b->buf |= (uint32_t)b->src[b->pos++] << b->cnt;
        b->cnt += 8;
    }
    return 1;
}

static inline int inf_get(struct inf_bits *b, int n, uint32_t *out)
{
    if (!n) {
        *out = 0;
        return 1;
    }
    if (!inf_need(b, n))
        return 0;
    *out = b->buf & ((1u << n) - 1u);
    b->buf >>= n;
    b->cnt -= n;
    return 1;
}

static int inf_build(struct inf_huff *h, const uint8_t *lens, int n)
{
    uint16_t offs[16];
    int i, left = 1;
    for (i = 0; i < 16; i++)
        h->count[i] = 0;
    for (i = 0; i < n; i++) {
        if (lens[i] > 15)
            return 0;
        h->count[lens[i]]++;
    }
    if (h->count[0] == n)
        return 1;
    for (i = 1; i <= 15; i++) {
        left <<= 1;
        left -= h->count[i];
        if (left < 0)
            return 0;
    }
    offs[1] = 0;
    for (i = 1; i < 15; i++)
        offs[i + 1] = (uint16_t)(offs[i] + h->count[i]);
    for (i = 0; i < n; i++)
        if (lens[i])
            h->sym[offs[lens[i]]++] = (uint16_t)i;
    return 1;
}

static int inf_decode(struct inf_bits *b, const struct inf_huff *h, uint32_t *sym)
{
    int code = 0, first = 0, index = 0, len;
    uint32_t bit;
    for (len = 1; len <= 15; len++) {
        if (!inf_get(b, 1, &bit))
            return 0;
        code |= (int)bit;
        if (code - h->count[len] < first) {
            *sym = h->sym[index + (code - first)];
            return 1;
        }
        index += h->count[len];
        first = (first + h->count[len]) << 1;
        code <<= 1;
    }
    return 0;
}

static int inf_codes(struct inf_bits *b, const struct inf_huff *lit, const struct inf_huff *dist,
                     uint8_t *dst, uint32_t dst_cap, uint32_t *out_pos)
{
    static const uint16_t lbase[29] = {
        3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31,
        35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258
    };
    static const uint8_t lext[29] = {
        0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2,
        3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0
    };
    static const uint16_t dbase[30] = {
        1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193,
        257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577
    };
    static const uint8_t dext[30] = {
        0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6,
        7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13
    };
    uint32_t pos = *out_pos;
    for (;;) {
        uint32_t sym, extra, length, back, dsym;
        if (!inf_decode(b, lit, &sym))
            return 0;
        if (sym < 256) {
            if (pos >= dst_cap)
                return 0;
            dst[pos++] = (uint8_t)sym;
        } else if (sym == 256) {
            *out_pos = pos;
            return 1;
        } else {
            sym -= 257;
            if (sym >= 29 || !inf_get(b, lext[sym], &extra))
                return 0;
            length = lbase[sym] + extra;
            if (!inf_decode(b, dist, &dsym) || dsym >= 30 || !inf_get(b, dext[dsym], &extra))
                return 0;
            back = dbase[dsym] + extra;
            if (!back || back > pos || length > dst_cap - pos)
                return 0;
            while (length--) {
                dst[pos] = dst[pos - back];
                pos++;
            }
        }
    }
}

static int inflate_raw(const uint8_t *src, uint32_t src_len, uint8_t *dst, uint32_t dst_len)
{
    static const uint8_t order[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
    struct inf_bits b = {src, src_len, 0, 0, 0};
    struct inf_huff lit, dist;
    uint32_t out_pos = 0, last = 0;

    while (!last) {
        uint32_t btype;
        if (!inf_get(&b, 1, &last) || !inf_get(&b, 2, &btype))
            return 0;
        if (btype == 0) {
            uint16_t len, nlen;
            b.buf = 0;
            b.cnt = 0;
            if (b.len - b.pos < 4)
                return 0;
            len = (uint16_t)(b.src[b.pos] | (b.src[b.pos + 1] << 8));
            nlen = (uint16_t)(b.src[b.pos + 2] | (b.src[b.pos + 3] << 8));
            b.pos += 4;
            if ((uint16_t)~len != nlen || len > b.len - b.pos || len > dst_len - out_pos)
                return 0;
            for (uint32_t i = 0; i < len; i++)
                dst[out_pos++] = b.src[b.pos++];
        } else if (btype == 1) {
            uint8_t lens[288], dlens[32];
            int i;
            for (i = 0; i < 144; i++) lens[i] = 8;
            for (; i < 256; i++) lens[i] = 9;
            for (; i < 280; i++) lens[i] = 7;
            for (; i < 288; i++) lens[i] = 8;
            for (i = 0; i < 32; i++) dlens[i] = 5;
            if (!inf_build(&lit, lens, 288) || !inf_build(&dist, dlens, 32))
                return 0;
            if (!inf_codes(&b, &lit, &dist, dst, dst_len, &out_pos))
                return 0;
        } else if (btype == 2) {
            uint32_t hlit, hdist, hclen, i;
            uint8_t clens[19] = {0}, lens[320];
            struct inf_huff code;
            if (!inf_get(&b, 5, &hlit) || !inf_get(&b, 5, &hdist) || !inf_get(&b, 4, &hclen))
                return 0;
            hlit += 257;
            hdist += 1;
            hclen += 4;
            if (hlit > 286 || hdist > 30)
                return 0;
            for (i = 0; i < hclen; i++) {
                uint32_t v;
                if (!inf_get(&b, 3, &v))
                    return 0;
                clens[order[i]] = (uint8_t)v;
            }
            if (!inf_build(&code, clens, 19))
                return 0;
            i = 0;
            while (i < hlit + hdist) {
                uint32_t sym, rep = 0, val = 0, extra;
                if (!inf_decode(&b, &code, &sym))
                    return 0;
                if (sym < 16) {
                    lens[i++] = (uint8_t)sym;
                    continue;
                }
                if (sym == 16) {
                    if (!i || !inf_get(&b, 2, &extra))
                        return 0;
                    val = lens[i - 1];
                    rep = 3 + extra;
                } else if (sym == 17) {
                    if (!inf_get(&b, 3, &extra))
                        return 0;
                    rep = 3 + extra;
                } else if (sym == 18) {
                    if (!inf_get(&b, 7, &extra))
                        return 0;
                    rep = 11 + extra;
                } else {
                    return 0;
                }
                if (i + rep > hlit + hdist)
                    return 0;
                while (rep--)
                    lens[i++] = (uint8_t)val;
            }
            if (!lens[256] || !inf_build(&lit, lens, (int)hlit) || !inf_build(&dist, lens + hlit, (int)hdist))
                return 0;
            if (!inf_codes(&b, &lit, &dist, dst, dst_len, &out_pos))
                return 0;
        } else {
            return 0;
        }
    }
    return out_pos == dst_len;
}

#endif
