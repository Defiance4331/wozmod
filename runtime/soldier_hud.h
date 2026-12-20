/* 0x577B77 checks the cast id and name flag before drawing the officer label. */
static int soldier_bar_is_nameless(const u8 *cast)
{
    return cast && (*(const u16 *)cast >= 0x37au || !(cast[0x20] & 2));
}

/* 0x576D50 projects a point 60 world units above the head. Keep the stock
   layout while it fits. Reserve the lower half of that space for the head
   and helmet, letting an unnamed bar use the vacant name row as it recedes.
   The camera matrix is column-major. Its W row gives the body's depth. */
static int soldier_bar_anchor(int anchor, unsigned height, const float *body, const float *view)
{
    float w = body[0] * view[3] + body[1] * view[7] + body[2] * view[11] + view[15];
    if (w <= 0 || !height)
        return anchor;
    float room = 30.f * view[5] * 360.f / w;
    /* 0x576FC0 truncates the layout coordinate before scaling, then adds
       the name gap and the bar in physical pixels. Invert that rounding
       once at the anchor, before stock builds the shell and both fills. */
    int bar = 4 + height / 240;
    int below = height / 72 + (bar < 7 ? 7 : bar);
    int limit = (int)((anchor + room) * height / 720.f) - below;
    if ((int)(anchor * (int)height / 720) <= limit)
        return anchor;
    return ((limit + 1) * 720 - 1) / (int)height;
}
