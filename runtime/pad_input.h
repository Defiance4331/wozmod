#ifndef WOZMOD_PAD_INPUT_H
#define WOZMOD_PAD_INPUT_H

enum { PAD_OTHER, PAD_XBOX, PAD_PLAYSTATION, PAD_NINTENDO };

/** The family of a pad from its SDL_GamepadType and the SDL_GamepadButtonLabel of its south button, which a
    third-party pad can set apart from its type: https://github.com/libsdl-org/SDL/blob/main/src/joystick/SDL_gamepad.c */
static inline int pad_family(int mapped, int type, int south)
{
    if (!mapped)
        return PAD_OTHER;
    if (south == 5 || (type >= 4 && type <= 6))
        return PAD_PLAYSTATION;
    if (south == 2 || (type >= 7 && type <= 10))
        return PAD_NINTENDO;
    return PAD_XBOX;
}

/** The game's button for an SDL_GamepadButton (PAD_OTHER: a raw joystick button), or -1 for none, as for the D-pad.
    Saved Key Config files hold these numbers (0x5E2290), so they must not change. */
static inline int pad_button(unsigned family, unsigned button)
{
    static const signed char xbox[] = {0,1,2,3,6,10,7,8,9,4,5,-1,-1,-1,-1,11,12,13,14,15,16};
    static const signed char sony[] = {1,2,0,3,8,12,9,10,11,4,5,-1,-1,-1,-1,14,15,16,17,18,13};
    if (family == PAD_OTHER)
        return button < 128 ? (int)button : -1;
    return button < sizeof xbox ? (family == PAD_PLAYSTATION ? sony : xbox)[button] : -1;
}

static inline int pad_scale(int value)
{
    return value * 255 / (value < 0 ? 32768 : 32767);
}

/** Fills state, the X, Y, Z, Rx, Ry and Rz of a DIJOYSTATE (-255 to 255), from SDL's axes and hat. The game's poll
    takes its axes 2 to 5 from Z, Rz, Ry and Rx (0x5E4F7C). An Xbox pad's triggers are the two halves of Z. */
static inline void pad_axes(int *state, unsigned family, const int axes[6], unsigned hat)
{
    int i;
    for (i = 0; i < 6; i++)
        state[i] = pad_scale(axes[i]);
    if (family == PAD_OTHER)
        return;
    if (family == PAD_PLAYSTATION) {
        state[5] = state[3];
        state[3] = state[4] * 2 - 255;
        state[4] = pad_scale(axes[5]) * 2 - 255;
    } else {
        state[4] = state[3];
        state[3] = state[2];
        state[2] = (axes[4] - axes[5]) * 255 / 32767;
    }
    if (hat) {
        state[0] = 255 * (!!(hat & 2) - !!(hat & 8));
        state[1] = 255 * (!!(hat & 4) - !!(hat & 1));
    }
}
#endif
