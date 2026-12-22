#ifndef WOZMOD_EVENT_LINE_H
#define WOZMOD_EVENT_LINE_H

/** Writes a subtitle's key with its voice into key: s, "@V" and the four-digit voice id, as
    wozmod.text.stock.event_voice_form does. Returns key, or 0 when voice is over 9999 or the key passes size bytes. */
static inline char *voice_key(const char *s, unsigned int voice, char *key, unsigned int size)
{
    unsigned int i, n = 0;
    if (voice > 9999)
        return 0;
    while (s[n])
        n++;
    if (n + 7 > size)
        return 0;
    for (i = 0; i < n; i++)
        key[i] = s[i];
    key[n] = '@', key[n + 1] = 'V';
    key[n + 2] = (char)('0' + voice / 1000 % 10), key[n + 3] = (char)('0' + voice / 100 % 10);
    key[n + 4] = (char)('0' + voice / 10 % 10), key[n + 5] = (char)('0' + voice % 10), key[n + 6] = 0;
    return key;
}

/** voice_key for an event subtitle. s must point where the game's draw reads it, with 8 readable bytes before it;
    voice_mode is set for the WO1 events. Returns 0 also when s is not the text of a line record. */
/* The speak command points the subtitle 8 bytes into its line record, past the u16 voice index at +4 (0x49E560). The
   voice start adds that index to 0x8F4 for the WO1 events, else to 0xAF3 (0x513720). */
static inline char *event_line_key(const char *s, unsigned int voice_mode, char *key, unsigned int size)
{
    const unsigned char *record = (const unsigned char *)s - 8;
    unsigned int index;
    if (record[0] != 0xFF || record[1] != 0xFF || record[2] != 0xFF || record[3] != 0xFF)
        return 0;
    index = record[4] | (unsigned int)record[5] << 8;
    if (index >= (voice_mode ? 0x1FFu : 0x150u))
        return 0;
    return voice_key(s, (voice_mode ? 0x8F4u : 0xAF3u) + index, key, size);
}

/** The line whose voice a WO1 still event plays at line `line` of scene; its voice id is 0x59B420(scene) + this. */
/* In scene 0x25 the voice start takes one less for lines 20 to 22 (0x59CB92). */
static inline unsigned int still_voice_line(unsigned int scene, unsigned int line)
{
    return scene == 0x25 && line - 20 <= 2 ? line - 1 : line;
}

#endif
