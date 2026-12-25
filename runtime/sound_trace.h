#ifndef WOZMOD_SOUND_TRACE_H
#define WOZMOD_SOUND_TRACE_H
#include "log_queue.h"

/** Test builds only (ENRT_TEST): a runtime.log line for every sound the game asks for and every effect it starts, "snd
    TAG ms ret ...", in hex, floats as their bits. They reach the log a moment after the lines around them. Set
    snd_trace.on to 0 to stop them. */

#define SND_SLOTS 0xC0CC48u
#define SND_LISTENER 0xBFD9C0u

static struct { char magic[16]; volatile u32 on, lines; } snd_trace = {"ENRT-SND-TRACE", 1};

static void snd_line(const char *tag, struct frame *f, const u32 *v, u32 n);

/** The vol line. HOOK_STREAM_VOLUME and HOOK_STREAM_FIRST_VOLUME: the id, the game's volume, the dialogue raise (both
    1/100 dB), the stream's player and its channel index (-1 for music). HOOK_VOICE_BUFFER_TO_STREAM: the id, the
    buffer, its clip gain, the voice manager, its voice id. */
static void snd_volume(struct frame *f, u32 id, u32 a, long b)
{
    u32 v[5];
    v[0] = id, v[1] = a, v[2] = (u32)b;
    if (id == HOOK_VOICE_BUFFER_TO_STREAM)
        v[3] = f->edi, v[4] = f->ebx < 2 ? *(const u32 *)(f->edi + 0xC + 0x40 * f->ebx + 0x10) : ~0u;
    else
        v[3] = f->esi, v[4] = (u32)ksl_channel_index(dialogue.base, dialogue.count, f->esi);
    snd_line("vol", f, v, 5);
}
#define SND_EVERY 6u
#define SND_V(r, off) (*(u32 *)((u8 *)(r) + (off)))
#define SND_COM(obj, slot) ((*(void ***)(obj))[(slot) / 4])

/** The rms line, once per buffer: record index, group | bank << 8 | entry << 16, the mean square of its samples (full
    scale 1.0), its frames, channels | bits << 16, and its sample peak of 32768. Skips buffers that are not 16-bit. */
static void snd_rms(struct frame *f, u8 *r, u32 index)
{
    static void *seen[0x80];
    void *buf = *(void **)(r + 0xC), *p1 = 0, *p2 = 0;
    u32 n1 = 0, n2 = 0, fmt[5] = {0}, written = 0, v[6], i, frames, peak = 0;
    long hr;
    double sum = 0;
    union { float f; u32 u; } ms;
    if (index >= 0x80 || seen[index] == buf)
        return;
    seen[index] = buf;
    ((long (__stdcall *)(void *, void *, u32, u32 *))SND_COM(buf, 0x14))(buf, fmt, sizeof fmt, &written);
    if ((fmt[3] >> 16) != 16)
        return;
    hr = ((long (__stdcall *)(void *, u32, u32, void **, u32 *, void **, u32 *, u32))SND_COM(buf, 0x2C))(
        buf, 0, 0, &p1, &n1, &p2, &n2, 2);
    if (hr < 0)
        return;
    for (i = 0; i < n1 / 2; i++) {
        int s = ((short *)p1)[i];
        sum += (double)s * s;
        if ((u32)(s < 0 ? -s : s) > peak)
            peak = (u32)(s < 0 ? -s : s);
    }
    ((long (__stdcall *)(void *, void *, u32, void *, u32))SND_COM(buf, 0x4C))(buf, p1, n1, p2, n2);
    frames = n1 / 2 / (fmt[0] >> 16 ? fmt[0] >> 16 : 1);
    ms.f = n1 ? (float)(sum / (n1 / 2) / (32768.0 * 32768.0)) : 0;
    v[0] = index, v[1] = r[0x6C] | r[0x6D] << 8 | r[0x6E] << 16, v[2] = ms.u, v[3] = frames;
    v[4] = (fmt[0] >> 16) | (fmt[3] >> 16) << 16, v[5] = peak;
    snd_line("rms", f, v, 6);
}

/** The tick line: free records; voices and buffers of live 2D, live 3D, new 2D and new 3D; the tick. Every SND_EVERY
    ticks also the v lines, four words a voice: record index | state << 8 | 3D << 11 | mute << 12 | playing << 13 |
    buffers << 14 | priority << 16; entry | bank << 8 | (volume + 10000) << 16; distance from the listener | sub entry
    << 16; min | max distance << 16. */
/* A voice in state 3 is new: this step is what plays it (0x6770B0). */
static void snd_pool(struct frame *f)
{
    static u32 ticks;
    u8 *pool = (u8 *)f->ecx, *r, *b;
    u32 count[8] = {0}, words[24], n = 0, kind, buffers, state, status, i;
    int vol;
    float pos[3], lo, hi, dx, dy, dz, d2, d;
    const float *ear = (const float *)SND_LISTENER;
    int snapshot = ticks++ % SND_EVERY == 0;
    for (r = *(u8 **)(pool + 0x5C); r; r = *(u8 **)r) {
        state = SND_V(r, 0x74);
        kind = SND_V(r, 0x18) >> 4 & 1;
        for (buffers = 0, b = r; b; b = *(u8 **)(b + 8))
            buffers++;
        if (state == 3)
            count[4 + 2 * kind]++, count[5 + 2 * kind] += buffers;
        else if (state)
            count[2 * kind]++, count[1 + 2 * kind] += buffers;
        if (!snapshot)
            continue;
        vol = -10000, status = 0, d = 0, lo = hi = 0;
        ((long (__stdcall *)(void *, int *))SND_COM(*(void **)(r + 0xC), 0x18))(*(void **)(r + 0xC), &vol);
        ((long (__stdcall *)(void *, u32 *))SND_COM(*(void **)(r + 0xC), 0x24))(*(void **)(r + 0xC), &status);
        if (kind && *(void **)(r + 0x10)) {
            void *b3 = *(void **)(r + 0x10);
            ((long (__stdcall *)(void *, float *))SND_COM(b3, 0x28))(b3, pos);
            ((long (__stdcall *)(void *, float *))SND_COM(b3, 0x20))(b3, &lo);
            ((long (__stdcall *)(void *, float *))SND_COM(b3, 0x1C))(b3, &hi);
            /* The game negates z for DirectSound (0x6711B0). */
            dx = pos[0] - ear[0], dy = pos[1] - ear[1], dz = pos[2] + ear[2];
            d2 = dx * dx + dy * dy + dz * dz;
            for (d = d2 > 1 ? d2 / 2 : 1, i = 0; i < 24; i++)
                d = (d + d2 / d) / 2;
        }
        if (state == 4)
            snd_rms(f, r, (u32)(r - *(u8 **)(pool + 4)) / 0x88);
        words[n++] = (u32)(r - *(u8 **)(pool + 4)) / 0x88 | state << 8 | kind << 11 | (SND_V(r, 0x18) >> 17 & 1) << 12
                     | (status & 1) << 13 | (buffers < 3 ? buffers : 3) << 14 | (u32)*(u16 *)(r + 0x84) << 16;
        words[n++] = r[0x6D] | r[0x6C] << 8 | (u32)(vol + 10000) << 16;
        words[n++] = (d < 65535 ? (u32)(int)d : 65535) | (u32)r[0x6E] << 16;
        words[n++] = (lo < 65535 ? (u32)(int)lo : 65535) | (hi < 65535 ? (u32)(int)hi : 65535) << 16;
        if (n == 24)
            snd_line("v", f, words, n), n = 0;
    }
    if (n)
        snd_line("v", f, words, n);
    {
        u32 line[10] = {SND_V(pool, 0x58), count[0], count[1], count[2], count[3], count[4], count[5], count[6],
                        count[7], ticks};
        snd_line("tick", f, line, 10);
    }
}

static void snd_line(const char *tag, struct frame *f, const u32 *v, u32 n)
{
    char line[256], *p = line;
    u32 i;
    if (!snd_trace.on || runtime_log == INVALID_HANDLE_VALUE)
        return;
    *p++ = 's', *p++ = 'n', *p++ = 'd', *p++ = ' ';
    while (*tag)
        *p++ = *tag++;
    *p++ = ' ', p = put_hex(p, GetTickCount(), 8);
    *p++ = ' ', p = put_hex(p, f->ret, 8);
    for (i = 0; i < n; i++)
        *p++ = ' ', p = put_hex(p, v[i], 8);
    *p++ = '\r', *p++ = '\n';
    log_queue_add(runtime_log, line, p - line);
    snd_trace.lines++;
}

static const u32 *snd_slot(u32 slot)
{
    static const u32 none[2] = {0xFFFFFFFF, 0xFFFFFFFF};
    return slot - 1 < 100 ? (const u32 *)(SND_SLOTS + (slot - 1) * 0x3C) : none;
}

/** The lines of the hooks on the game's sound calls. req (0x510840): emitter, flag, id, then up to six words on the
    stack that may be its callers. fx (0x512EB0): id, four arguments. 2d (0x5D5C40): group, bank, entry, slot, volume,
    the slot's emitter and id. 3d (0x5D5CC0): group, bank, entry, slot, the slot's emitter and id, the source's x, y, z,
    min and max distance, the listener's x, y, z, the start gain. buf (0x67A960): its five arguments. */
static void snd_hook(u32 id, struct frame *f)
{
    u32 v[16], n = 0, i;
    switch (id) {
    case HOOK_SOUND_REQUEST:
        v[n++] = f->arg[0], v[n++] = f->arg[1], v[n++] = f->eax;
        for (i = 2; i < 48 && n < 9; i++)
            if (f->arg[i] - 0x401000u < 0x2CAE8Bu)
                v[n++] = f->arg[i];
        snd_line("req", f, v, n);
        break;
    case HOOK_SOUND_DIRECT_PLAY:
        snd_line("fx", f, f->arg, 5);
        break;
    case HOOK_SOUND_BUFFER_CREATE:
        snd_line("buf", f, f->arg, 5);
        break;
    case HOOK_VOICE_POOL_STEP:
        snd_pool(f);
        break;
    case HOOK_EFFECT_START_2D: {
        const u32 *s = snd_slot(f->arg[3]);
        for (i = 0; i < 5; i++)
            v[n++] = f->arg[i];
        v[n++] = s[0], v[n++] = s[1];
        snd_line("2d", f, v, n);
        break;
    }
    case HOOK_EFFECT_START_3D: {
        const u32 *s = snd_slot(f->arg[3]), *req = (const u32 *)f->arg[4], *ear = (const u32 *)SND_LISTENER;
        for (i = 0; i < 4; i++)
            v[n++] = f->arg[i];
        v[n++] = s[0], v[n++] = s[1];
        v[n++] = req[0], v[n++] = req[1], v[n++] = req[2], v[n++] = req[8], v[n++] = req[9];
        v[n++] = ear[0], v[n++] = ear[1], v[n++] = ear[2];
        v[n++] = *(const u32 *)0x72D6A0;
        snd_line("3d", f, v, n);
        break;
    }
    }
}
#endif
