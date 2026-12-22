#ifndef WOZMOD_PAD_MAP_H
#define WOZMOD_PAD_MAP_H

/** An action's second binding, the pad's: device is a pad index 0 to 7, or 10 for none; is_axis (0x5E42D0) makes code
    (0x5E3E20) an axis rather than a button, and negative (0x5E3E00) is that axis's direction. */
struct pad_binding {
    unsigned int device;
    unsigned char is_axis, unused[3];
    unsigned int negative;
    unsigned int code;
};

/** An input map is PAD_MAP_ACTIONS actions of PAD_ACTION_SIZE bytes. */
#define PAD_MAP_ACTIONS 21
#define PAD_CAMERA_FIRST 17
#define PAD_ACTION_SIZE 0x28
#define PAD_BINDING_OFFSET 0x18
#define PAD_BINDING(map, action) ((struct pad_binding *)((map) + (action) * PAD_ACTION_SIZE + PAD_BINDING_OFFSET))
#define PAD_MAP_DEVICE(map, action) (PAD_BINDING(map, action)->device)

/** Whether a pad binding on no pad is one the stock layout never binds, rather than one that lost its pad. */
/* The stock Xbox layout leaves the camera's actions, 17 to 20, on no pad, all fields 0 (0x5E2D30, 0x5E3E20). */
#define PAD_BINDING_UNBOUND_BY_DEFAULT(action, binding)                                                                \
    ((action) >= PAD_CAMERA_FIRST && !(binding)->is_axis && !(binding)->negative && !(binding)->code)

/** Puts the cleared bindings of a map with none on joy back on it. Call only on a map just loaded from a file, with the
    joy that file stored: a map the game built itself has no such loss. Returns how many it put back. */
/* The stock load cleared the device of every binding whose pad was absent (0x5E38E0), and the next save kept that. */
static inline unsigned int pad_map_relink(unsigned char *map, unsigned int joy)
{
    unsigned int i, relinked = 0;
    if (joy >= 8)
        return 0;
    for (i = 0; i < PAD_MAP_ACTIONS; i++)
        if (PAD_MAP_DEVICE(map, i) == joy)
            return 0;
    for (i = 0; i < PAD_MAP_ACTIONS; i++) {
        const struct pad_binding *binding = PAD_BINDING(map, i);
        if (PAD_MAP_DEVICE(map, i) == 10 && !PAD_BINDING_UNBOUND_BY_DEFAULT(i, binding))
            PAD_MAP_DEVICE(map, i) = joy, relinked++;
    }
    return relinked;
}

#endif
