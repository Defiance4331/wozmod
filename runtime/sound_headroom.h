#ifndef WOZMOD_SOUND_HEADROOM_H
#define WOZMOD_SOUND_HEADROOM_H

/** How much quieter every sound plays, in hundredths of a dB. Under 1210 the loudest fight clips. */
#define HEADROOM_MB 1300

/** How much less dialogue is lowered than the rest, before its clip's own gain. */
#define DIALOGUE_RAISE_MB 300

/** The volume mb, in hundredths of a dB, less the headroom and plus raise. Silence stays silence. DirectSound takes
    only -10000 to 0: https://learn.microsoft.com/en-us/previous-versions/windows/desktop/mt708939(v=vs.85) */
static inline long headroom_trim(long mb, long raise)
{
    long v = mb - HEADROOM_MB + raise;
    return mb <= -10000 || v < -10000 ? -10000 : v > 0 ? 0 : v;
}

/* The game's channel streams (built by 0x677AE0). Only the voice frame 0x5D8590 starts one, through 0x5D8A00 and
   0x5D8A80, so a channel stream is dialogue and any other stream is music. */
#define KSL_PLAYER 0x390u
#define KSL_CHANNELS_ARRAY 0x20u
#define KSL_CHANNELS_COUNT 0x24u
#define KSL_CHANNEL_STREAM 8u
#define KSL_CHANNEL_BYTES 0x588u
/** The index of the channel stream that has this player, or -1 for any other stream. The streams' array is count
    elements at base. */
static inline int ksl_channel_index(unsigned long base, unsigned long count, unsigned long player)
{
    unsigned long at = player - KSL_PLAYER - KSL_CHANNEL_STREAM - base;
    return base && at < count * KSL_CHANNEL_BYTES && !(at % KSL_CHANNEL_BYTES) ? (int)(at / KSL_CHANNEL_BYTES) : -1;
}

/** The channel streams' array, and the clip gain in hundredths of a dB of each voice buffer: loaded for the clip in
    the buffer, playing for the clip its stream last started. */
struct dialogue_level {
    volatile unsigned long base, count;
    volatile short loaded[2], playing[2];
};

/** Call at a voice load into the buffer at record, one of the two of the voice manager vm, with its clip's gain. */
static inline void dialogue_load(struct dialogue_level *d, const unsigned char *vm, unsigned long record, int gain)
{
    unsigned long k = (record - (unsigned long)vm - 0xC) / 0x40;
    if (vm && k < 2 && record == (unsigned long)vm + 0xC + 0x40 * k)
        d->loaded[k] = (short)gain;
}

/** Call as the voice frame starts buffer k on channel stream k; the streams' array is count elements at base. */
static inline void dialogue_start(struct dialogue_level *d, unsigned long base, unsigned long count, unsigned long k)
{
    d->count = count, d->base = base;
    if (k < 2)
        d->playing[k] = d->loaded[k];
}

/** The raise for the stream with this player, in hundredths of a dB: 0 for music. */
static inline long dialogue_raise(const struct dialogue_level *d, unsigned long player)
{
    int k = ksl_channel_index(d->base, d->count, player);
    return k < 0 ? 0 : DIALOGUE_RAISE_MB + (k < 2 ? d->playing[k] : 0);
}

#endif
