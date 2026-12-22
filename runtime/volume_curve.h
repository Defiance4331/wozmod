#ifndef WOZMOD_VOLUME_CURVE_H
#define WOZMOD_VOLUME_CURVE_H

/** By option level, what turns the stock gain into the curve's, in 1/65536: level 15 is stock, each level below it 3
    dB less, and level 0 silent. */
#define VOLUME_LEVELS 16
static const unsigned volume_scale[VOLUME_LEVELS] = {
    0, 7809, 5515, 5193, 5502, 6217, 7318, 8861, 10952, 13751, 17481, 22448, 29066, 37899, 49710, 65536,
};

/** The gain a volume call sets: stock, the game's own gain for the call (at most 0x3FFF, its ducks included), on the
    curve of the option at level. A level the sliders cannot set keeps the stock gain. */
static inline unsigned volume_scaled(unsigned stock, unsigned level)
{
    return level < VOLUME_LEVELS ? (stock * volume_scale[level] + 0x8000) >> 16 : stock;
}

#endif
