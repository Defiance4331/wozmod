/** Checks of the files the DLL reads at start. Run them before anything is patched: when one fails, the DLL must patch
    nothing. */
#ifndef WOZMOD_STARTUP_FILES_H
#define WOZMOD_STARTUP_FILES_H

static inline unsigned startup_u32(const unsigned char *p)
{
    return (unsigned)p[0] | (unsigned)p[1] << 8 | (unsigned)p[2] << 16 | (unsigned)p[3] << 24;
}

static inline const char *record_space(const char *p)
{
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')
        p++;
    return p;
}

/** 1 when table.bin (wozmod.runtime.english_runtime.table_blob), t of size bytes, keeps its slots and its name table
    inside the file. */
static inline int table_ok(const unsigned *t, unsigned size)
{
    return size >= 12 && !(size % 4) && !(t[0] & (t[0] + 1)) && 20 + 12ull * t[0] <= size && !(t[1] % 4)
        && t[1] <= size - 4 && t[t[1] / 4] <= (size - t[1]) / 4 - 1;
}

/** Where the value of a top-level key, given with its quotes, starts in the install record, or 0. json is
    wozmod/install.json (wozmod.install._write_manifest), NUL-ended. Sections may hold the same keys of their own. */
static inline const char *record_value(const char *json, const char *key)
{
    const char *p = record_space(json), *end;
    unsigned depth = 0, i;
    if (*p != '{')
        return 0;
    while (*p) {
        if (*p == '{' || *p == '[')
            depth++;
        else if ((*p == '}' || *p == ']') && !--depth)
            return 0;
        if (*p != '"') {
            p++;
            continue;
        }
        for (end = p + 1; *end != '"'; end++)
            if (!*end || (*end == '\\' && !*++end))
                return 0;
        end++;
        for (i = 0; key[i] && p[i] == key[i]; i++)
            ;
        i = !key[i] && p + i == end;
        p = record_space(end);
        if (i && depth == 1 && *p == ':')
            return record_space(p + 1);
    }
    return 0;
}

/** Where the first key of the record's "files" object starts, or 0. */
static inline const char *record_files(const char *json)
{
    const char *p = record_value(json, "\"files\"");
    return p && *p == '{' ? p + 1 : 0;
}

/** Copies the version of wozmod that wrote the record into out (size bytes, NUL-ended). Returns 0 where the record has
    none that fits. */
static inline int record_version(const char *json, char *out, unsigned size)
{
    const char *p = record_value(json, "\"version\"");
    unsigned n = 0;
    if (!p || *p++ != '"')
        return 0;
    for (; *p != '"'; p++) {
        if (*p == '\\' || (unsigned char)*p < 0x20 || n + 1 >= size)
            return 0;
        out[n++] = *p;
    }
    out[n] = 0;
    return n > 0;
}

/** Copies the next file's path at *at into out (size bytes, NUL-ended, '/' as written) and moves *at past it: 1.
    Returns 0 at the object's end, and -1 where the record cannot be read. */
static inline int record_next(const char **at, char *out, unsigned size)
{
    const char *p = record_space(*at);
    unsigned n = 0;
    if (*p == ',')
        p = record_space(p + 1);
    if (*p == '}')
        return 0;
    if (*p++ != '"')
        return -1;
    for (; *p != '"'; p++) {
        if (!*p || *p == '\\' || (unsigned char)*p < 0x20 || n + 1 >= size)
            return -1;
        out[n++] = *p;
    }
    out[n] = 0;
    p = record_space(p + 1);
    if (!n || *p != ':')
        return -1;
    p = record_space(p + 1);
    if (*p++ != '"')
        return -1;
    while (*p != '"')
        if (!*p || *p++ == '\\')
            return -1;
    p = record_space(p + 1);
    if (*p != ',' && *p != '}')
        return -1;
    *at = p;
    return 1;
}

/** 1 when the list in voice/Lips.bin (wozmod.voices.build) fits: u32 id count, then u32 offset and u32 size per id. */
static inline int lips_ok(const unsigned char *data, unsigned size)
{
    return data && size >= 4 && startup_u32(data) <= (size - 4) / 8;
}

/** 1 when the rows fill voice/Slots.bin (wozmod.voices.maps.slot_table): u32 row count, then 8 bytes per row. */
static inline int slots_ok(const unsigned char *data, unsigned size)
{
    return data && size >= 4 && !((size - 4) % 8) && startup_u32(data) == (size - 4) / 8;
}

/** 1 when the gains fill voice/Gains.bin (wozmod.formats.audio.voice_gains): u32 id count, then an s16 per id. */
static inline int gains_ok(const unsigned char *data, unsigned size)
{
    return data && size >= 4 && !((size - 4) % 2) && startup_u32(data) == (size - 4) / 2;
}

/** The clip gain of Voice.bin id, in hundredths of a dB, from a Gains.bin that passed gains_ok. 0 past its end. */
static inline int clip_gain(const unsigned char *data, unsigned id)
{
    return id < startup_u32(data) ? (short)(data[4 + 2 * id] | data[5 + 2 * id] << 8) : 0;
}

#define PACKAGE_MAGIC 0x33B59u
#define G1T_HEAD 28
/** 1 when each of the n slots is an item of the texture package data (a prompts-<family>.bin,
    wozmod.art.build.pad_prompts) that holds a whole G1T. */
/* The game finds an item at its offset word times the package's alignment (0x5AD170). */
static inline int package_items_ok(const unsigned char *data, unsigned size, const unsigned char *slots, unsigned n)
{
    unsigned count, i;
    if (!data || size < 16 || startup_u32(data) != PACKAGE_MAGIC || startup_u32(data + 8) != 16)
        return 0;
    count = startup_u32(data + 4);
    if (count > (size - 16) / 8)
        return 0;
    for (i = 0; i < n; i++) {
        unsigned unit, length, at;
        if (slots[i] >= count)
            return 0;
        unit = startup_u32(data + 16 + 8 * slots[i]), length = startup_u32(data + 20 + 8 * slots[i]), at = unit * 16;
        if (unit > size / 16 || length > size - at || length < G1T_HEAD)
            return 0;
        if (data[at] != 'G' || data[at + 1] != 'T' || data[at + 2] != '1' || data[at + 3] != 'G'
            || startup_u32(data + at + 8) > length)
            return 0;
    }
    return 1;
}

#endif
