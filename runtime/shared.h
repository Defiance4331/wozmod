/** The defines the installer's build steps read as well as the DLL (wozmod.runtime.shared parses this file). Only these
    are in the steps' keys, so move a define here when a step starts to read it, or installed steps go stale. */

#ifndef WOZMOD_SHARED_H
#define WOZMOD_SHARED_H

/** The return addresses of the game's text draw calls, which tell a hook on the draw which page is drawn. */
#define NARRATION_DRAW 0x561111
#define STILL_DRAW 0x59C7BD
#define BRIEFING_DRAW 0x548F52
#define NARRATION_Z_DRAW 0x55F31C
#define STILL_Z_DRAW 0x59A785
/** The game's read of a cinematic cue, which serves as the captions' draw site. */
#define CAPTION_CUE 0x56A23F

/** hires.bin (wozmod.art.hires): the limits past which the runtime refuses the whole file, then its row flags. A scale
    is texels per stock texel. HIRES_KEY_ENTRY marks a row matched by its G1T registry key instead of its roots. */
#define HIRES_MAX 2048
#define HIRES_SHEETS 256
#define HIRES_BANKS 4
#define HIRES_SCALE_MIN 2
#define HIRES_SCALE_MAX 7
#define HIRES_LEVELS 3
#define HIRES_SIDE_MIN_LOG2 3
#define HIRES_SIDE_MAX_LOG2 12
#define HIRES_OVERLAY 0x80000000u
#define HIRES_RIGHT_GROW 0x40000000u
#define HIRES_SCALE_MASK 0x3fffffffu
#define HIRES_KEY_ENTRY 0xffffffffu

/** The side in texels of the square glyph sheet: glyphs.bin's G1T header (wozmod.art.build) states it, and the runtime
    allocates its pixels. */
#define GLYPH_SHEET 1024

/** The quad colours the runtime tints an Options value with, 0xAABBGGRR where 0x80 is 1, which the art build letters
    into the values that are drawn untinted (wozmod.art.vector). */
#define OPTION_VALUE_LIT 0x804E777Fu
#define OPTION_VALUE_DIM 0x804E4E4Eu

#endif
