#ifndef WOZMOD_INFLATE_H
#define WOZMOD_INFLATE_H

#include <emmintrin.h>
#include <stdint.h>

#define INF_LIT_BITS 11
#define INF_DIST_BITS 9
#define INF_LEN_BITS 7

/** An entry is what the next code means: the code's length in its low 5 bits, and INF_LITERAL with a literal << 16,
    INF_END, or a base << 16 with its number of extra bits << 8. 0 is no code, or in a table one too long for it. */
#define INF_LITERAL 0x80u
#define INF_END 0x40u
#define INF_CODE_BITS(entry) ((entry) & 31)
#define INF_EXTRA_BITS(entry) ((entry) >> 8 & 15)

/** buf holds cnt bits, of which the last past are zeros from beyond the input. */
struct inf_bits {
    const uint8_t *in, *end;
    uint32_t buf, cnt, past;
};

/** A canonical code: how many codes have each length, and the meanings (entries without their bits) in code order. */
struct inf_code {
    uint16_t count[16];
    uint32_t meaning[288];
};

/** Leaves at least 24 bits in b. */
static inline __attribute__((always_inline)) void inf_fill(struct inf_bits *b)
{
    if (b->end - b->in >= 4) {
        uint32_t next;
        __builtin_memcpy(&next, b->in, 4);
        b->buf |= next << b->cnt;
        b->in += (31 - b->cnt) >> 3;
        b->cnt |= 24;
        return;
    }
    for (; b->cnt < 24; b->cnt += 8) {
        if (b->in < b->end)
            b->buf |= (uint32_t)*b->in++ << b->cnt;
        else
            b->past += 8;
    }
}

/** The next n bits, n at most 15 and at most cnt. */
static inline __attribute__((always_inline)) uint32_t inf_take(struct inf_bits *b, uint32_t n)
{
    uint32_t value = b->buf & ((1u << n) - 1);
    b->buf >>= n;
    b->cnt -= n;
    return value;
}

/** Sorts n symbols by code into c and fills table, 1 << bits entries. Returns 0 for lengths that zlib refuses: more
    codes than fit, or fewer, unless that is a single code of one bit or none at all. */
static int inf_build(struct inf_code *c, uint32_t *table, uint32_t bits, const uint8_t *lens, const uint32_t *meaning,
                     uint32_t n)
{
    uint16_t at[16];
    uint32_t i, len, code = 0, size = 1u << bits;
    int left = 1;
    __builtin_memset(c->count, 0, sizeof c->count);
    for (i = 0; i < n; i++)
        c->count[lens[i]]++;
    c->count[0] = 0;
    at[0] = 0;
    for (len = 1; len <= 15; len++) {
        left = left * 2 - c->count[len];
        if (left < 0)
            return 0;
        at[len] = (uint16_t)(at[len - 1] + c->count[len - 1]);
    }
    if (left && at[15] + c->count[15] != c->count[1])
        return 0;
    for (i = 0; i < n; i++)
        if (lens[i])
            c->meaning[at[lens[i]]++] = meaning[i];
    __builtin_memset(table, 0, size * sizeof *table);
    for (len = 1, i = 0; len <= bits; len++) {
        uint32_t k, slot, step;
        for (k = c->count[len]; k; k--, i++) {
            for (slot = code; slot < size; slot += 1u << len)
                table[slot] = c->meaning[i] ? c->meaning[i] | len : 0;
            for (step = 1u << (len - 1); code & step; step >>= 1)
                code ^= step;
            code |= step;
        }
    }
    return 1;
}

/** The entry of the code at the start of buf, whatever its length. */
static __attribute__((noinline)) uint32_t inf_long(const struct inf_code *c, uint32_t buf)
{
    uint32_t code = 0, first = 0, at = 0, len;
    for (len = 1; len <= 15; len++) {
        code |= buf >> (len - 1) & 1;
        if (code - first < c->count[len])
            return c->meaning[at + code - first] ? c->meaning[at + code - first] | len : 0;
        at += c->count[len];
        first = (first + c->count[len]) << 1;
        code <<= 1;
    }
    return 0;
}

/** Repeats the length bytes that start back bytes before out. room is what may be written from out on. */
static inline __attribute__((always_inline, target("sse2"))) void inf_copy(uint8_t *out, uint32_t back, uint32_t length,
                                                                           uint32_t room)
{
    uint8_t *stop = out + length;
    if (room < length + 15) {
        for (; out < stop; out++)
            *out = out[-(int32_t)back];
        return;
    }
    if (back == 1) {
        __m128i run = _mm_set1_epi8((char)out[-1]);
        for (; out < stop; out += 16)
            _mm_storeu_si128((__m128i *)out, run);
        return;
    }
    if (back < 16) {
        uint32_t i, period = back;
        for (i = 0; i < 16; i++)
            out[i] = out[(int32_t)(i - back)];
        while (period < 16)
            period += back;
        out += 16;
        back = period;
    }
    for (; out < stop; out += 16)
        _mm_storeu_si128((__m128i *)out, _mm_loadu_si128((const __m128i *)(out - back)));
}

/** Decodes one block's codes into out, where dst to out is written and stop ends the room. Returns the new out, or 0. */
static __attribute__((noinline, target("sse2"))) uint8_t *inf_block(
    struct inf_bits *bits, const struct inf_code *lit, const uint32_t *lit_table, const struct inf_code *dist,
    const uint32_t *dist_table, const uint8_t *dst, uint8_t *out, uint8_t *stop)
{
    struct inf_bits b = *bits;
    for (;;) {
        uint32_t entry, length, back;
        inf_fill(&b);
        entry = lit_table[b.buf & ((1u << INF_LIT_BITS) - 1)];
        if (!entry && !(entry = inf_long(lit, b.buf)))
            return 0;
        inf_take(&b, INF_CODE_BITS(entry));
        if (entry & INF_LITERAL) {
            if (out == stop)
                return 0;
            *out++ = (uint8_t)(entry >> 16);
            continue;
        }
        if (entry & INF_END) {
            *bits = b;
            return out;
        }
        length = (entry >> 16) + inf_take(&b, INF_EXTRA_BITS(entry));
        inf_fill(&b);
        entry = dist_table[b.buf & ((1u << INF_DIST_BITS) - 1)];
        if (!entry && !(entry = inf_long(dist, b.buf)))
            return 0;
        inf_take(&b, INF_CODE_BITS(entry));
        if (b.cnt < INF_EXTRA_BITS(entry))
            inf_fill(&b);
        back = (entry >> 16) + inf_take(&b, INF_EXTRA_BITS(entry));
        if (back > (uint32_t)(out - dst) || length > (uint32_t)(stop - out))
            return 0;
        inf_copy(out, back, length, (uint32_t)(stop - out));
        out += length;
    }
}

/** Reads the code lengths that head a dynamic block into lens. Returns 0 for a bad header. */
static int inf_lengths(struct inf_bits *b, uint8_t *lens, uint32_t *hlit, uint32_t *hdist)
{
    static const uint8_t order[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
    struct inf_code code;
    uint8_t clens[19] = {0};
    uint32_t i, meaning[19], table[1u << INF_LEN_BITS], hclen;
    inf_fill(b);
    *hlit = inf_take(b, 5) + 257;
    *hdist = inf_take(b, 5) + 1;
    hclen = inf_take(b, 4) + 4;
    if (*hlit > 286 || *hdist > 30)
        return 0;
    for (i = 0; i < 19; i++)
        meaning[i] = INF_LITERAL | i << 16;
    for (i = 0; i < hclen; i++) {
        inf_fill(b);
        clens[order[i]] = (uint8_t)inf_take(b, 3);
    }
    if (!inf_build(&code, table, INF_LEN_BITS, clens, meaning, 19))
        return 0;
    for (i = 0; i < *hlit + *hdist;) {
        uint32_t entry, sym, rep;
        uint8_t value = 0;
        inf_fill(b);
        entry = table[b->buf & ((1u << INF_LEN_BITS) - 1)];
        if (!entry)
            return 0;
        inf_take(b, INF_CODE_BITS(entry));
        sym = entry >> 16;
        if (sym < 16) {
            lens[i++] = (uint8_t)sym;
            continue;
        }
        if (sym == 16) {
            if (!i)
                return 0;
            value = lens[i - 1];
        }
        rep = sym == 16 ? 3 + inf_take(b, 2) : sym == 17 ? 3 + inf_take(b, 3) : 11 + inf_take(b, 7);
        if (rep > *hlit + *hdist - i)
            return 0;
        while (rep--)
            lens[i++] = value;
    }
    return 1;
}

/** Copies a stored block to out, whose room ends at stop. Returns the new out, or 0. */
static uint8_t *inf_stored(struct inf_bits *b, uint8_t *out, const uint8_t *stop)
{
    uint32_t len, whole;
    if (b->past > b->cnt)
        return 0;
    whole = (b->cnt - b->past) >> 3;
    b->in -= whole;
    b->buf = b->cnt = b->past = 0;
    if (b->end - b->in < 4)
        return 0;
    len = b->in[0] | (uint32_t)b->in[1] << 8;
    if ((len ^ 0xFFFF) != (b->in[2] | (uint32_t)b->in[3] << 8))
        return 0;
    b->in += 4;
    if (len > (uint32_t)(b->end - b->in) || len > (uint32_t)(stop - out))
        return 0;
    __builtin_memcpy(out, b->in, len);
    b->in += len;
    return out + len;
}

/** Decompresses a raw DEFLATE stream (RFC 1951) with no heap memory. Returns 1 when it decodes to exactly dst_len
    bytes, else 0, with dst's bytes then undefined. Reads dst as it goes, so dst must not be write-combined memory. */
static int inflate_raw(const uint8_t *src, uint32_t src_len, uint8_t *dst, uint32_t dst_len)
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
    struct inf_bits b = {src, src + src_len, 0, 0, 0};
    struct inf_code lit, dist;
    uint32_t lit_table[1u << INF_LIT_BITS], dist_table[1u << INF_DIST_BITS];
    uint32_t lit_meaning[288] = {0}, dist_meaning[32] = {0}, i, last;
    uint8_t *out = dst, *stop = dst + dst_len;

    for (i = 0; i < 256; i++)
        lit_meaning[i] = INF_LITERAL | i << 16;
    lit_meaning[256] = INF_END;
    for (i = 0; i < 29; i++)
        lit_meaning[257 + i] = (uint32_t)lbase[i] << 16 | (uint32_t)lext[i] << 8;
    for (i = 0; i < 30; i++)
        dist_meaning[i] = (uint32_t)dbase[i] << 16 | (uint32_t)dext[i] << 8;
    do {
        uint32_t type, hlit = 288, hdist = 32;
        uint8_t lens[320];
        inf_fill(&b);
        last = inf_take(&b, 1);
        type = inf_take(&b, 2);
        if (type == 0) {
            if (!(out = inf_stored(&b, out, stop)))
                return 0;
            continue;
        }
        if (type == 1) {
            __builtin_memset(lens, 8, 144);
            __builtin_memset(lens + 144, 9, 112);
            __builtin_memset(lens + 256, 7, 24);
            __builtin_memset(lens + 280, 8, 8);
            __builtin_memset(lens + 288, 5, 32);
        } else if (type != 2 || !inf_lengths(&b, lens, &hlit, &hdist)) {
            return 0;
        }
        if (!inf_build(&lit, lit_table, INF_LIT_BITS, lens, lit_meaning, hlit)
            || !inf_build(&dist, dist_table, INF_DIST_BITS, lens + hlit, dist_meaning, hdist))
            return 0;
        if (!(out = inf_block(&b, &lit, lit_table, &dist, dist_table, dst, out, stop)))
            return 0;
    } while (!last);
    return b.past <= b.cnt && out == stop;
}

#endif
