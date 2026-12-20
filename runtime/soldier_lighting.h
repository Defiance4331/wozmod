/* Unbuffed character material tint from stock 0x46D422..0x46D5EE and 0x5B7EA0:
   stage flags 0x1680000 force neutral 1.0, otherwise each zone RGB channel
   scales around 128 by the stage brightness scalar (0x78EDC4) into 0..2. */
#define STAGE_LIGHT_NEUTRAL_FLAGS 0x1680000u

static void stage_base_tint(unsigned flags, const float *zone, float bright, float out[3])
{
    for (int h = 0; h < 3; h++)
        out[h] = (flags & STAGE_LIGHT_NEUTRAL_FLAGS) || !zone
                     ? 1.0f
                     : ((zone[h] - 128.0f) * bright + 128.0f) * (1.0f / 128.0f);
}

/* Apply a character tint to diffuse (0..2) and ambient (4..6) material RGB,
   leaving alpha (3, 7) and specular (8..11) intact, matching 0x5B7EA0. */
static void apply_surface_tint(float out[12], const float surface[12], const float tint[3])
{
    for (int i = 0; i < 12; i++)
        out[i] = surface[i];
    for (int h = 0; h < 3; h++) {
        out[h] *= tint[h];
        out[h + 4] *= tint[h];
    }
}
