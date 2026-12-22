/** Whether 0x577B77 leaves the officer label off for this cast record. */
static int soldier_bar_is_nameless(const u8 *cast)
{
    return cast && (*(const u16 *)cast >= 0x37au || !(cast[0x20] & 2));
}

/** The layout y (720 high) for a nameless bar over body: anchor, the game's own, or higher when the bar would cover the
    head. view is column-major, and height is the back buffer's. */
static int soldier_bar_anchor(int anchor, unsigned height, const float *body, const float *view)
{
    float w = body[0] * view[3] + body[1] * view[7] + body[2] * view[11] + view[15];
    if (w <= 0 || !height)
        return anchor;
    float room = 30.f * view[5] * 360.f / w;
    /* 0x576D50 puts the anchor 60 units above the head. 0x576FC0 truncates the layout y before it scales it, then adds
       the name gap and the bar in physical px. */
    int bar = 4 + height / 240;
    int below = height / 72 + (bar < 7 ? 7 : bar);
    int limit = (int)((anchor + room) * height / 720.f) - below;
    if ((int)(anchor * (int)height / 720) <= limit)
        return anchor;
    return ((limit + 1) * 720 - 1) / (int)height;
}
