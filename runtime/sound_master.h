#ifndef WOZMOD_SOUND_MASTER_H
#define WOZMOD_SOUND_MASTER_H

/** The master stage on the finished mix, in interleaved frames: a gain that brings normal play to -16 LUFS, then a
    lookahead limiter that keeps the true peak at or under the ceiling. The gain counts on sound_headroom.h's trim. */
#define MASTER_GAIN_DB 5.6
#define MASTER_CEILING_DBTP (-1.0)

#define MASTER_LOOKAHEAD_US 2000
#define MASTER_RELEASE_MS 120
#define MASTER_TAPS 32
/** The half-width of the peak detector's main lobe: the gain is held this many frames either side of a peak, so the
    output stays under the ceiling between samples too. */
#define MASTER_PEAK_LOBE_FRAMES 8
#define MASTER_CHANNELS 32
#define MASTER_WINDOW 512
#define MASTER_POOL 8192

/** The 4x true-peak detector's in-between phases (ITU-R BS.1770-4 Annex 2): the value 1/4, 1/2 and 3/4 of the way from
    frame t-16 to t-15, from frames t-31 to t. A Kaiser-windowed sinc, beta 5, each phase scaled so its gain is at least
    1 up to 0.45 of the sample rate, so it never reads a peak low there. */
static const float master_phase[3][MASTER_TAPS] = {
    {-0.000901135447f, 0.00161270465f, -0.00260391755f, 0.00393821262f, -0.00569035004f, 0.00795184851f,
     -0.010840826f, 0.0145199738f, -0.01923043f, 0.025359169f, -0.03358428f, 0.0452259456f, -0.0632454671f,
     0.0959074518f, -0.178017073f, 0.901826509f, 0.299299676f, -0.125495362f, 0.0767584818f, -0.0531291977f,
     0.038851758f, -0.0291488336f, 0.0220845452f, -0.0167266715f, 0.0125689571f, -0.00930907053f, 0.00675082827f,
     -0.00475681127f, 0.00322382082f, -0.00206961251f, 0.00122557971f, -0.000632727687f},
    {-0.00107758111f, 0.00199958002f, -0.00329739334f, 0.00505767204f, -0.00738180846f, 0.010392571f, -0.0142461286f,
     0.0191539184f, -0.0254234491f, 0.0335382058f, -0.0443260196f, 0.0593529018f, -0.0819923735f, 0.121060358f,
     -0.208986106f, 0.638017792f, 0.638017792f, -0.208986106f, 0.121060358f, -0.0819923735f, 0.0593529018f,
     -0.0443260196f, 0.0335382058f, -0.0254234491f, 0.0191539184f, -0.0142461286f, 0.010392571f, -0.00738180846f,
     0.00505767204f, -0.00329739334f, 0.00199958002f, -0.00107758111f},
    {-0.000632727687f, 0.00122557971f, -0.00206961251f, 0.00322382082f, -0.00475681127f, 0.00675082827f,
     -0.00930907053f, 0.0125689571f, -0.0167266715f, 0.0220845452f, -0.0291488336f, 0.038851758f, -0.0531291977f,
     0.0767584818f, -0.125495362f, 0.299299676f, 0.901826509f, -0.178017073f, 0.0959074518f, -0.0632454671f,
     0.0452259456f, -0.03358428f, 0.025359169f, -0.01923043f, 0.0145199738f, -0.010840826f, 0.00795184851f,
     -0.00569035004f, 0.00393821262f, -0.00260391755f, 0.00161270465f, -0.000901135447f},
};

enum master_kind { MASTER_NONE, MASTER_F32, MASTER_S16, MASTER_S24, MASTER_S32 };

/** A stream's sample format. The stage cannot run on MASTER_NONE. block is the bytes of one frame. */
struct master_format {
    enum master_kind kind;
    unsigned int tag, bits, channels, rate, block;
};

static inline unsigned int master_u16(const unsigned char *p) { return p[0] | p[1] << 8; }
static inline unsigned int master_u32(const unsigned char *p)
{
    return master_u16(p) | (unsigned int)master_u16(p + 2) << 16;
}

/** The format of the WAVEFORMATEX or WAVEFORMATEXTENSIBLE at w. */
/* Fewer valid bits than the container holds are its high bits, so the container's size gives the kind:
   https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ksmedia/ns-ksmedia-waveformatextensible */
static inline struct master_format master_format_of(const unsigned char *w)
{
    static const unsigned char ks_tail[12] = {0x00, 0x00, 0x10, 0x00, 0x80, 0x00, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71};
    struct master_format f;
    unsigned int i;
    f.kind = MASTER_NONE, f.tag = master_u16(w), f.channels = master_u16(w + 2), f.rate = master_u32(w + 4);
    f.block = master_u16(w + 12), f.bits = master_u16(w + 14);
    if (f.tag == 0xFFFE) {
        if (master_u16(w + 16) < 22)
            return f;
        for (i = 0; i < 12; i++)
            if (w[28 + i] != ks_tail[i])
                return f;
        f.tag = master_u32(w + 24);
    }
    if (!f.channels || f.channels > MASTER_CHANNELS || !f.rate || f.block != f.channels * (f.bits / 8) || f.bits % 8)
        return f;
    if (f.tag == 3 && f.bits == 32)
        f.kind = MASTER_F32;
    else if (f.tag == 1)
        f.kind = f.bits == 16 ? MASTER_S16 : f.bits == 24 ? MASTER_S24 : f.bits == 32 ? MASTER_S32 : MASTER_NONE;
    return f;
}

/** e^x, without libm. */
static inline double master_exp(double x)
{
    const double ln2 = 0.69314718055994531;
    int k = (int)(x / ln2 + (x < 0 ? -0.5 : 0.5)), i;
    double r = x - k * ln2, term = 1, sum = 1;
    for (i = 1; i < 20; i++)
        term *= r / i, sum += term;
    for (; k > 0; k--)
        sum *= 2;
    for (; k < 0; k++)
        sum *= 0.5;
    return sum;
}

/** The amplitude of a level in dB. */
static inline double master_amplitude(double db)
{
    return master_exp(db * 0.11512925464970229);
}

/** One stream's limiter. A frame comes out lookahead + MASTER_PEAK_LOBE_FRAMES + 15 frames after it went in, times the
    gain; that is exact unless a true peak near it would pass the ceiling. */
struct master {
    unsigned int channels, lookahead, line_frames, line_at, ramp_at, now;
    unsigned int head, count;
    float gain, ceiling, half_last;
    double release, envelope, reduced;
    unsigned int when[MASTER_WINDOW];
    float need[MASTER_WINDOW];
    float ramp[MASTER_WINDOW];
    float line[MASTER_POOL];
};

/** Returns 0 when the stream does not fit the limiter's buffers: it must then pass through untouched. */
static inline int master_init(struct master *m, unsigned int rate, unsigned int channels)
{
    unsigned int i, lookahead = (unsigned int)(((unsigned long long)rate * MASTER_LOOKAHEAD_US + 500000) / 1000000);
    if (!channels || channels > MASTER_CHANNELS || lookahead + MASTER_PEAK_LOBE_FRAMES < MASTER_TAPS / 2
        || lookahead + 2 * MASTER_PEAK_LOBE_FRAMES > MASTER_WINDOW
        || (lookahead + MASTER_PEAK_LOBE_FRAMES + MASTER_TAPS / 2) * channels > MASTER_POOL)
        return 0;
    m->channels = channels, m->lookahead = lookahead;
    m->line_frames = lookahead + MASTER_PEAK_LOBE_FRAMES + MASTER_TAPS / 2;
    m->line_at = m->ramp_at = m->now = m->head = m->count = 0;
    m->gain = (float)master_amplitude(MASTER_GAIN_DB), m->ceiling = (float)master_amplitude(MASTER_CEILING_DBTP);
    m->half_last = 0, m->envelope = 1, m->reduced = 0;
    m->release = 1 - master_exp(-1000.0 / ((double)MASTER_RELEASE_MS * rate));
    for (i = 0; i < lookahead; i++)
        m->ramp[i] = 1;
    for (i = 0; i < m->line_frames * channels; i++)
        m->line[i] = 0;
    return 1;
}

static inline float master_abs(float v) { return v < 0 ? -v : v; }

/** Steps the envelope a frame: down to hold at once, or back up toward it. In double it comes so close to a hold of 1
    that its float is exactly 1; in float it would stall short of it. */
static inline void master_release_step(struct master *m, double hold)
{
    m->envelope = hold < m->envelope ? hold : m->envelope + (hold - m->envelope) * m->release;
}

/** Puts one frame through the stage in place: x takes the new frame's channels and gets the delayed frame's. */
static inline void master_frame(struct master *m, float *x)
{
    unsigned int n = m->channels, frames = m->line_frames, at = m->line_at, out = at + 1 == frames ? 0 : at + 1;
    unsigned int c, j, p, tap[MASTER_TAPS], back;
    float *line = m->line, peak = 0, both, need = 1, ramp_old, ramp_new, g;
    double hold;
    for (j = 0, p = at + frames - (MASTER_TAPS - 1); j < MASTER_TAPS; j++, p++)
        tap[j] = (p < frames ? p : p - frames) * n;
    for (c = 0; c < n; c++)
        line[at * n + c] = x[c] * m->gain;
    for (c = 0; c < n; c++) {
        float v = master_abs(line[tap[MASTER_TAPS / 2 - 1] + c]);
        peak = v > peak ? v : peak;
        for (p = 0; p < 3; p++) {
            float sum = 0;
            for (j = 0; j < MASTER_TAPS; j++)
                sum += master_phase[p][j] * line[tap[j] + c];
            v = master_abs(sum);
            peak = v > peak ? v : peak;
        }
    }
    both = peak > m->half_last ? peak : m->half_last;
    m->half_last = peak;
    if (both > m->ceiling)
        need = m->ceiling / both;

    while (m->count && m->need[back = (m->head + m->count - 1) % MASTER_WINDOW] >= need)
        m->count--;
    back = (m->head + m->count++) % MASTER_WINDOW;
    m->when[back] = m->now, m->need[back] = need;
    if (m->now - m->when[m->head] >= m->lookahead + 2 * MASTER_PEAK_LOBE_FRAMES)
        m->head = (m->head + 1) % MASTER_WINDOW, m->count--;
    m->now++;
    hold = m->need[m->head];

    master_release_step(m, hold);

    ramp_old = m->ramp[m->ramp_at], ramp_new = (float)m->envelope;
    m->ramp[m->ramp_at] = ramp_new;
    m->ramp_at = m->ramp_at + 1 == m->lookahead ? 0 : m->ramp_at + 1;
    m->reduced += (1.0 - ramp_new) - (1.0 - ramp_old);
    g = (float)(1 - m->reduced / m->lookahead);

    for (c = 0; c < n; c++)
        x[c] = line[out * n + c] * g;
    m->line_at = out;
}

/** Runs frames frames of a stream's buffer through the stage in place. f must be the format m was set up for, and not
    MASTER_NONE. */
static inline void master_run(struct master *m, const struct master_format *f, unsigned char *data, unsigned int frames)
{
    float x[MASTER_CHANNELS];
    unsigned int i, c, b, n = f->channels, bytes = f->bits / 8;
    double step = (double)(1u << (f->bits - 1));
    for (i = 0; i < frames; i++, data += f->block) {
        for (c = 0; c < n; c++) {
            unsigned int u = 0;
            for (b = 0; b < bytes; b++)
                u |= (unsigned int)data[bytes * c + b] << (8 * b + 32 - f->bits);
            if (f->kind == MASTER_F32)
                __builtin_memcpy(&x[c], &u, 4);
            else
                x[c] = (float)((int)u / 2147483648.0);
        }
        master_frame(m, x);
        for (c = 0; c < n; c++) {
            unsigned int u;
            if (f->kind == MASTER_F32)
                __builtin_memcpy(&u, &x[c], 4);
            else {
                double v = x[c] * step;
                v = v < 0 ? -(double)(long long)(0.5 - v) : (double)(long long)(v + 0.5);
                u = (unsigned int)(int)(v > step - 1 ? step - 1 : v < -step ? -step : v);
            }
            for (b = 0; b < bytes; b++)
                data[bytes * c + b] = (unsigned char)(u >> 8 * b);
        }
    }
}

#define MASTER_SILENT 2u
/** Call before a stream's own ReleaseBuffer, with the frames written at data and the call's flags. Returns the flags to
    pass on. */
/* The stream ignores a buffer flagged silent, but the delay line's tail still has to play:
   https://learn.microsoft.com/en-us/windows/win32/api/audioclient/ne-audioclient-_audclnt_bufferflags */
static inline unsigned int master_release(struct master *m, const struct master_format *f, unsigned char *data,
                                          unsigned int frames, unsigned int flags)
{
    if (flags & MASTER_SILENT)
        __builtin_memset(data, 0, (unsigned long)frames * f->block), flags &= ~MASTER_SILENT;
    master_run(m, f, data, frames);
    return flags;
}

#endif
