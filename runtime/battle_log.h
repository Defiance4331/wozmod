#ifndef WOZMOD_BATTLE_LOG_H
#define WOZMOD_BATTLE_LOG_H

#include <string.h>

/** Times in steps of 0.1 ms. Step i counts the times above i - 1 and up to i steps, and the last one every time beyond
    the table's 100 ms. */
#define BATTLE_STEP_US 100
#define BATTLE_STEPS 1000
struct battle_times {
    unsigned count, worst_us, steps[BATTLE_STEPS + 2];
};

static unsigned battle_step(unsigned us)
{
    return us / BATTLE_STEP_US + !!(us % BATTLE_STEP_US);
}

static void battle_time(struct battle_times *t, unsigned us)
{
    unsigned step = battle_step(us);
    t->steps[step > BATTLE_STEPS ? BATTLE_STEPS + 1 : step]++;
    t->count++;
    if (us > t->worst_us)
        t->worst_us = us;
}

/** The steps that percent of the times stay within: the worst time's when that lies beyond the table, and 0 when there
    are no times. */
static unsigned battle_within(const struct battle_times *t, unsigned percent)
{
    unsigned long long need = ((unsigned long long)t->count * percent + 99) / 100, seen = 0;
    for (unsigned i = 0; i <= BATTLE_STEPS && t->count; i++)
        if ((seen += t->steps[i]) >= need)
            return i;
    return battle_step(t->worst_us);
}

#define BATTLE_STALL_US 50000
#define BATTLE_STALL_LINES 20
/** A frame this long is a freeze, or time the game spent out of focus: it gets a stall line and is not counted. */
#define BATTLE_AWAY_US 2000000

/** One battle, in the clock's own units. A frame goes from one Present's return to the next one's; work is the part
    between the last wait and the moment the picture is ready, before any wait to present it. */
struct battle_log {
    int open;
    unsigned stage, rate, ticks_seen;
    long long hz, began, from, returned, ticked, resume, counted;
    double us;
    unsigned late, ticks, stalls, stall_lines, most_men;
    struct battle_times work, present, frame;
};

/** What a frame's end tells battle_frame. waited is when the frame limiter's last wait ended, ticks a count that only
    a change of rate resets, and playing 0 in a pause or a scene. */
struct battle_present {
    long long waited, ready, entered, returned;
    unsigned rate, ticks, men;
    int playing;
};

static void battle_open(struct battle_log *b, unsigned stage, unsigned rate, long long now, long long hz)
{
    memset(b, 0, sizeof *b);
    b->open = 1;
    b->stage = stage, b->rate = rate;
    b->hz = hz, b->us = 1e6 / (double)hz;
    b->began = b->returned = b->ticked = now;
    b->resume = now + hz;
}

static unsigned battle_us(const struct battle_log *b, long long from, long long to)
{
    double us = (double)(to - from) * b->us;
    return us <= 0 ? 0 : us >= 4e9 ? 4000000000u : (unsigned)us;
}

static unsigned battle_work(const struct battle_log *b, const struct battle_present *p)
{
    return battle_us(b, p->waited > b->from && p->waited < p->ready ? p->waited : b->from, p->ready);
}

/** Counts a frame. Returns its length in microseconds when it is a stall to log, else 0. Frames in a pause or a scene,
    with no tick for a quarter of a second, or within a second after either or after a freeze are not counted, and rate
    is the one the last counted frame had: a pause runs at 60. */
static unsigned battle_frame(struct battle_log *b, const struct battle_present *p)
{
    long long from = b->from = b->returned;
    unsigned ran = p->ticks >= b->ticks_seen ? p->ticks - b->ticks_seen : p->ticks;
    unsigned length = battle_us(b, from, p->returned), work;
    b->returned = p->returned;
    b->ticks_seen = p->ticks;
    if (ran)
        b->ticked = p->returned;
    if (!p->playing || p->returned - b->ticked > b->hz / 4) {
        b->resume = p->returned + b->hz;
        return 0;
    }
    if (from < b->resume) {
        if (length >= BATTLE_AWAY_US)
            b->resume = p->returned + b->hz;
        return 0;
    }
    b->rate = p->rate;
    if (length >= BATTLE_AWAY_US)
        b->resume = p->returned + b->hz;
    else {
        work = battle_work(b, p);
        battle_time(&b->work, work);
        battle_time(&b->present, battle_us(b, p->entered, p->returned));
        battle_time(&b->frame, length);
        b->counted += p->returned - from;
        b->late += (unsigned long long)work * p->rate > 1000000;
        b->ticks += ran;
        if (p->men > b->most_men)
            b->most_men = p->men;
    }
    if (length <= BATTLE_STALL_US)
        return 0;
    b->stalls++;
    return b->stall_lines < BATTLE_STALL_LINES ? b->stall_lines++, length : 0;
}

static char *battle_put(char *p, const char *s)
{
    while ((*p = *s++))
        p++;
    return p;
}

/** Writes value with at least digits digits. */
static char *battle_count(char *p, unsigned long long value, int digits)
{
    char back[20];
    int n = 0;
    do
        back[n++] = (char)('0' + value % 10);
    while ((value /= 10) || n < digits);
    while (n)
        *p++ = back[--n];
    *p = 0;
    return p;
}

/** Writes value / 10^places, with places digits after the point. */
static char *battle_decimal(char *p, unsigned long long value, int places)
{
    unsigned long long one = 1;
    for (int i = 0; i < places; i++)
        one *= 10;
    p = battle_count(p, value / one, 1);
    *p++ = '.';
    return battle_count(p, value % one, places);
}

/** Writes seconds as hh:mm:ss. */
static char *battle_clock(char *p, unsigned seconds)
{
    p = battle_count(p, seconds / 3600, 2);
    p = battle_count(battle_put(p, ":"), seconds / 60 % 60, 2);
    return battle_count(battle_put(p, ":"), seconds % 60, 2);
}

/** Writes a length in the clock's units as 9m58s. */
static char *battle_length(char *p, const struct battle_log *b, long long length)
{
    unsigned seconds = (unsigned)(length / b->hz);
    p = battle_count(p, seconds / 60, 1);
    p = battle_count(battle_put(p, "m"), seconds % 60, 2);
    return battle_put(p, "s");
}

static char *battle_spread(char *p, const char *name, const struct battle_times *t)
{
    static const struct { const char *text; unsigned percent; } marks[] = {{" ms p50 ", 50}, {" p95 ", 95}, {" p99 ", 99}};
    p = battle_put(p, name);
    for (int i = 0; i < 3; i++)
        p = battle_decimal(battle_put(p, marks[i].text), battle_within(t, marks[i].percent), 1);
    return battle_decimal(battle_put(p, " worst "), battle_step(t->worst_us), 1);
}

typedef void (*battle_line_fn)(const char *text);

/** Hands line the battle so far. how says what ended it, up_seconds how long the game has run, and threads how many it
    has, 0 to leave them out. No line is above 140 characters. */
static void battle_summary(const struct battle_log *b, const char *how, long long now, unsigned up_seconds,
                           unsigned threads, battle_line_fn line)
{
    char text[200], *p;
    unsigned frames = b->frame.count;
    p = battle_count(battle_put(text, "battle: stage "), b->stage, 1);
    p = battle_clock(battle_put(battle_put(battle_put(p, " "), how), " at "), up_seconds);
    p = battle_length(battle_put(p, ", counted "), b, b->counted);
    p = battle_length(battle_put(p, " of "), b, now - b->began);
    p = battle_put(battle_count(battle_put(p, ", "), frames, 1), " frames");
    if (!frames || b->counted <= 0) {
        line(text);
        return;
    }
    p = battle_decimal(battle_put(p, ", "), (unsigned long long)frames * 10 * b->hz / b->counted, 1);
    p = battle_count(battle_put(p, " FPS of "), b->rate, 1);
    p = battle_decimal(battle_put(p, ", work late "), (unsigned long long)b->late * 1000 / frames, 1);
    battle_put(p, "%");
    line(text);
    p = battle_spread(battle_put(text, "battle: "), "work", &b->work);
    battle_spread(battle_put(p, ", "), "Present", &b->present);
    line(text);
    p = battle_spread(battle_put(text, "battle: "), "frame", &b->frame);
    p = battle_count(battle_put(p, ", stalls "), b->stalls, 1);
    p = battle_decimal(battle_put(p, ", ticks a frame "), (unsigned long long)b->ticks * 100 / frames, 2);
    p = battle_count(battle_put(p, ", most distant men "), b->most_men, 1);
    if (threads)
        battle_count(battle_put(p, ", threads "), threads, 1);
    line(text);
}

/** Writes the line of the stall battle_frame just returned. */
static void battle_stall(const struct battle_log *b, const struct battle_present *p, unsigned length, char text[200])
{
    char *at = battle_count(battle_put(text, "stall: "), length / 1000, 1);
    at = battle_count(battle_put(at, " ms, work "), battle_work(b, p) / 1000, 1);
    at = battle_count(battle_put(at, " Present "), battle_us(b, p->entered, p->returned) / 1000, 1);
    at = battle_count(battle_put(at, ", stage "), b->stage, 1);
    battle_length(battle_put(at, ", "), b, p->returned - b->began);
}

#endif
