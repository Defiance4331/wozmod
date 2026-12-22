#ifndef WOZMOD_LIP_CLOCK_H
#define WOZMOD_LIP_CLOCK_H
/** Makes an event line's lips follow its voice as heard. */
/* The stock lip time (0x89AA04) steps by the event clock, 30 lip frames a second (0x4A1C40), but the voice starts later
   and plays on through a slow pass (0x5D8590). */
#include "voice_play.h"

#define LIP_FRAMES_A_SECOND 30.0
#define LIP_NO_BUFFER 2u
#define LIP_NO_VOICE VOICE_NO_ID
#define LIP_VOICE_PENDING 0x2u  /* the voice frame starts a buffer with this flag once VOICE_LOADED clears (0x5D8590) */
#define LIP_STREAM_PLAYING 1u   /* the stream player's state (0x678780) */
#define LIP_STREAM_PAUSED 2u

/** What a voice buffer shows of a voice id: another clip or none, its play still waiting, or its clip handed to the
    sound engine until its channel falls quiet. */
enum lip_buffer {
    LIP_GONE,
    LIP_PLAY_WAITS,
    LIP_STARTED
};

/** A voice buffer has no line, one not heard yet, or one whose stream has played. */
enum lip_phase {
    LIP_NONE,
    LIP_WAITING,
    LIP_HEARD
};

/** The lip slot a voice buffer drives, in the scene with lip time array scene, and the voice id it follows. rate is the
    clip's sample rate, 0 until known. voice is where the voice is by the wall clock, in lip frames; since is the time
    of its last playing pass in seconds, or -1. start_gap and end_drift are the posed lip time less voice, in lip
    frames. */
struct lip_line {
    enum lip_phase phase;
    unsigned int slot, id;
    unsigned int scene;
    unsigned int rate;
    float start_gap, end_drift;
    double voice, since;
};

/** What a pass reads from the game. stream returns the state of the stream playing buffer's clip and sets *played to
    the samples played, and *rate, while it is 0, to the clip's rate once known. slot returns the running scene's lip
    time of slot, or 0, and sets *length to its block's frames, or 0 when the time may only be read. report gets a line
    that ended more than a lip frame off its voice. now is in seconds. */
struct lip_game {
    unsigned int (*stream)(unsigned int buffer, unsigned int *played, unsigned int *rate);
    float *(*slot)(unsigned int slot, unsigned int *length);
    void (*report)(const struct lip_line *);
    double (*now)(void);
};

/** One line per voice buffer. Zero it to start. */
struct lip_clock {
    struct lip_line line[2];
};

/** What buffer b of the voice manager m shows of voice id, given the ids from voice_waits. */
/* A loaded buffer holds a clip not played yet, but keeps the started bit of the clip before it (0x5D8160). */
static inline enum lip_buffer lip_buffer(const unsigned char *m, unsigned int b, unsigned int id,
                                         const unsigned int waits[2])
{
    unsigned int flags = VOICE_FLAGS(m, b);
    if (waits[b] == id)
        return LIP_PLAY_WAITS;
    if (VOICE_ID(m, b) != id || flags & VOICE_LOADED)
        return LIP_GONE;
    return flags & LIP_VOICE_PENDING ? LIP_PLAY_WAITS : flags & VOICE_STARTED ? LIP_STARTED : LIP_GONE;
}

static inline float lip_abs(float x)
{
    return x < 0 ? -x : x;
}

static inline char *lip_put(char *p, const char *s)
{
    while (*s)
        *p++ = *s++;
    return p;
}

static inline char *lip_put_tenths(char *p, float v)
{
    char digits[12];
    float a = v < 0 ? -v : v;
    unsigned int t = a < 4e8f ? (unsigned int)(a * 10.0f + 0.5f) : 4000000000u, n = 0;
    if (v < 0 && t)
        *p++ = '-';
    do
        digits[n++] = (char)('0' + t % 10);
    while ((t /= 10) || n < 2);
    while (n > 1)
        *p++ = digits[--n];
    *p++ = '.', *p++ = digits[0];
    return p;
}

/** Writes a reported line's text into out, 96 bytes. Returns out. */
static inline char *lip_text(const struct lip_line *l, char *out)
{
    static const char hex[] = "0123456789ABCDEF";
    char *p = lip_put(out, "lips off their voice: id ");
    int shift = 28;
    while (shift > 0 && !(l->id >> shift & 15))
        shift -= 4;
    for (; shift >= 0; shift -= 4)
        *p++ = hex[l->id >> shift & 15];
    p = lip_put_tenths(lip_put(p, ", start gap "), l->start_gap);
    p = lip_put_tenths(lip_put(p, ", end drift "), l->end_drift);
    *lip_put(p, " lip frames") = 0;
    return out;
}

static inline void lip_end(struct lip_line *l, const struct lip_game *g)
{
    if (l->phase == LIP_HEARD && (lip_abs(l->start_gap) > 1.0f || lip_abs(l->end_drift) > 1.0f) && g->report)
        g->report(l);
    l->phase = LIP_NONE;
}

/** Call when a block is handed to slot of scene. id is the voice its speak started, or LIP_NO_VOICE, and waits the ids
    from voice_waits. The slot keeps the event clock when no buffer's play of id waits. */
static inline void lip_hand(struct lip_clock *c, const struct lip_game *g, const unsigned char *m, unsigned int slot,
                            unsigned int scene, unsigned int id, const unsigned int waits[2])
{
    unsigned int b, found = LIP_NO_BUFFER;
    for (b = 0; b < 2; b++) {
        if (c->line[b].phase != LIP_NONE && c->line[b].slot == slot)
            lip_end(&c->line[b], g);
        if (found == LIP_NO_BUFFER && id != LIP_NO_VOICE && lip_buffer(m, b, id, waits) == LIP_PLAY_WAITS)
            found = b;
    }
    if (found == LIP_NO_BUFFER)
        return;
    lip_end(&c->line[found], g);
    c->line[found] = (struct lip_line){LIP_WAITING, slot, id, scene, 0, 0.0f, 0.0f, 0.0, -1.0};
}

/** Whether l's slot is in the scene with lip time array scene. A pass of another scene leaves the line as it is. */
static inline int lip_line_in_scene(const struct lip_line *l, unsigned int scene)
{
    return l->scene == scene;
}

/** Whether a stream in this state plays or is paused. One that does neither has not opened yet while its line waits,
    and has ended once the line was heard. */
static inline int lip_stream_live(unsigned int state)
{
    return state == LIP_STREAM_PLAYING || state == LIP_STREAM_PAUSED;
}

/** Call each pass, after the event timeline steps and before the poses read the lip times. scene is the running scene's
    lip time array. */
static inline void lip_pass(struct lip_clock *c, const struct lip_game *g, const unsigned char *m, unsigned int scene,
                            const unsigned int waits[2])
{
    unsigned int b;
    for (b = 0; b < 2; b++) {
        struct lip_line *l = &c->line[b];
        enum lip_buffer seen;
        unsigned int played = 0, length = 0, state = 0, first = 0, playing;
        float *time, heard;
        double now, voice;
        if (l->phase == LIP_NONE)
            continue;
        if ((seen = lip_buffer(m, b, l->id, waits)) == LIP_GONE) {
            lip_end(l, g);
            continue;
        }
        if (!lip_line_in_scene(l, scene))
            continue;
        if (seen == LIP_STARTED) {
            state = g->stream(b, &played, &l->rate);
            if (l->phase == LIP_WAITING && lip_stream_live(state))
                l->phase = LIP_HEARD, first = 1;
        }
        if (!(time = g->slot(l->slot, &length)))
            continue;
        if (l->phase == LIP_WAITING) {
            if (length)
                *time = 0.0f;
            continue;
        }
        if (!l->rate)
            continue;
        heard = (float)(LIP_FRAMES_A_SECOND * played / l->rate);
        if (length && heard > (float)(length - 1))
            heard = (float)(length - 1);
        if (length)
            *time = heard;
        if (!lip_stream_live(state))
            continue;
        now = g->now(), playing = state == LIP_STREAM_PLAYING;
        if (first)
            l->voice = LIP_FRAMES_A_SECOND * played / l->rate;
        else if (l->since >= 0.0)
            l->voice += LIP_FRAMES_A_SECOND * (now - l->since);
        l->since = playing ? now : -1.0;
        voice = length && l->voice > length - 1 ? length - 1 : l->voice;
        l->end_drift = (float)(*time - voice);
        if (first)
            l->start_gap = l->end_drift;
    }
}

#endif
