#ifndef WOZMOD_DISPLAY_FIT_H
#define WOZMOD_DISPLAY_FIT_H

static const unsigned short display_sizes[][2] = {
    {1280, 720}, {1280, 800}, {1366, 768}, {1440, 900}, {1600, 900}, {1680, 1050}, {1920, 1080}, {1920, 1200},
    {2560, 1080}, {2560, 1440}, {2560, 1600}, {3200, 1800}, {3440, 1440}, {3840, 1080}, {3840, 1600},
    {3840, 2160}, {5120, 1440}, {5120, 2160},
};
#define DISPLAY_SIZES (sizeof display_sizes / sizeof *display_sizes)

/* The game packs a 2D y as (y + 2048) * 16 in the low 16 bits of a word, its depth above (0x54A5D6), so a layout
   stays under 2048 px high. */
#define DISPLAY_LAYOUT_MAX_H 2047
#define DISPLAY_HUD_W 12
#define DISPLAY_HUD_H 5

/** Where the game's 16:9 layout space (SCREEN_W/H) sits in the back buffer: its corner x, y in back-buffer px, and
    scale back-buffer px per layout px. hud is how far an edge HUD element moves outwards, in layout px. */
struct display_fit {
    unsigned int layout_w, layout_h;
    unsigned int scale;
    int x, y;
    int hud;
};

static inline struct display_fit display_fit(unsigned int w, unsigned int h)
{
    struct display_fit f;
    unsigned int area_w = w, area_h = h, hud_w;
    if ((unsigned long long)w * 9 >= (unsigned long long)h * 16)
        area_w = h * 16 / 9;
    else
        area_h = w * 9 / 16;
    f.scale = area_h > DISPLAY_LAYOUT_MAX_H ? 2 : 1;
    f.layout_w = area_w / f.scale, f.layout_h = area_h / f.scale;
    f.x = (int)(w - f.layout_w * f.scale) / 2, f.y = (int)(h - f.layout_h * f.scale) / 2;
    hud_w = h * DISPLAY_HUD_W / DISPLAY_HUD_H < w ? h * DISPLAY_HUD_W / DISPLAY_HUD_H : w;
    f.hud = hud_w > f.layout_w * f.scale ? (int)(hud_w - f.layout_w * f.scale) / 2 / (int)f.scale : 0;
    return f;
}

/** Maps a 2D clip c = {x0, x1, y0, y1} in place from layout px to the px of an out_w x out_h output. A clip of the
    whole layout becomes the whole output. */
static inline void display_clip(const struct display_fit *f, unsigned int out_w, unsigned int out_h, unsigned int c[4])
{
    if ((int)c[0] <= 0 && (int)c[2] <= 0 && c[1] + 1 >= f->layout_w && c[3] + 1 >= f->layout_h) {
        c[0] = c[2] = 0, c[1] += out_w - f->layout_w, c[3] += out_h - f->layout_h;
        return;
    }
    c[0] = c[0] * f->scale + (unsigned int)f->x, c[1] = c[1] * f->scale + (unsigned int)f->x;
    c[2] = c[2] * f->scale + (unsigned int)f->y, c[3] = c[3] * f->scale + (unsigned int)f->y;
}

/** Moves the vertices of a GIF packet of qwc quadwords by delta, layout px in 12.4 fixed point: those in REGLIST
    tags. PACKED data, such as clips, stays. */
static inline void display_packet_shift(unsigned int *p, unsigned int qwc, int delta)
{
    unsigned int *end = p + qwc * 4, *q, lo, hi, nloop, flg, nreg, l, j, r;
    unsigned long long regs;
    while (p + 4 <= end) {
        lo = p[0], hi = p[1], nloop = lo & 0x7FFF, flg = hi >> 26 & 3, nreg = hi >> 28 ? hi >> 28 : 16;
        regs = (unsigned long long)p[3] << 32 | p[2], q = p + 4;
        if (flg == 1) {
            for (l = 0; l < nloop; l++)
                for (j = 0; j < nreg && q + 2 <= end; j++, q += 2)
                    if ((r = (unsigned int)(regs >> 4 * j) & 0xF) == 5 || r == 0xD)
                        q[0] += (unsigned int)delta;
            p = q;
        } else if (flg == 0) {
            p = q + 4 * nloop * nreg;
        } else if (flg == 2) {
            p = q + 4 * nloop;
        } else {
            break;
        }
    }
}

static inline int display_size_fits(unsigned int w, unsigned int h, unsigned int mw, unsigned int mh)
{
    return w <= mw && h <= mh;
}

/** The index to use for listed size i on a monitor of mw x mh: i when it fits, else the largest size that does, else
    0. */
static inline unsigned int display_size_clamp(unsigned int i, unsigned int mw, unsigned int mh)
{
    unsigned int k, best = 0, most = 0;
    if (display_size_fits(display_sizes[i][0], display_sizes[i][1], mw, mh))
        return i;
    for (k = 0; k < DISPLAY_SIZES; k++)
        if (display_size_fits(display_sizes[k][0], display_sizes[k][1], mw, mh)
            && (unsigned int)display_sizes[k][0] * display_sizes[k][1] > most)
            best = k, most = (unsigned int)display_sizes[k][0] * display_sizes[k][1];
    return best;
}

/** The index of w x h in display_sizes, or -1. */
static inline int display_size_index(unsigned int w, unsigned int h)
{
    unsigned int i;
    for (i = 0; i < DISPLAY_SIZES; i++)
        if (display_sizes[i][0] == w && display_sizes[i][1] == h)
            return (int)i;
    return -1;
}

#endif
