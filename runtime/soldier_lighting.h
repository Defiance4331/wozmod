/** The tint the game gives an unbuffed character's material (0x46D2C0): 0 to 2, 1 being neutral. zone is the zone's
    RGB, 0 to 255, or NULL. */
#define STAGE_LIGHT_NEUTRAL_FLAGS 0x1680000u

static void stage_base_tint(unsigned flags, const float *zone, float bright, float out[3])
{
    for (int h = 0; h < 3; h++)
        out[h] = (flags & STAGE_LIGHT_NEUTRAL_FLAGS) || !zone
                     ? 1.0f
                     : ((zone[h] - 128.0f) * bright + 128.0f) * (1.0f / 128.0f);
}

/** Tints a material as 0x5B7EA0 does: the RGB of diffuse (0 to 2) and ambient (4 to 6). The rest passes through. */
static void apply_surface_tint(float out[12], const float surface[12], const float tint[3])
{
    for (int i = 0; i < 12; i++)
        out[i] = surface[i];
    for (int h = 0; h < 3; h++) {
        out[h] *= tint[h];
        out[h + 4] *= tint[h];
    }
}
