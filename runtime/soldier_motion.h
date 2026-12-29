/** The game's motion tables: 36-byte entries by set and motion, and the animation clip an entry names. NULL past the end
    of a set, whose head has the count at +8 (0x4089FE). */
static const u8 *pe_entry_of(unsigned set, unsigned motion)
{
    const u8 *head = set < 256 ? RP(0x8f3048 + set * 0x14d8, 4) : NULL;
    const u8 *table = head ? RP(0x8f3048 + set * 0x14d8, 8) : NULL;
    return table && motion < RWORD(head, 8) ? table + 36 * motion : NULL;
}
/** The number of an entry without a clip. 0x41C0B0 reads past its table with it. */
#define NO_CLIP 0xFFFF
/** The clip of motion entry e, as 0x41C0B0 finds it, or 0. */
static u32 pe_clip_of(unsigned set, const u8 *e)
{
    u32 f = RWORD(e, 0x20), idx = *(const u16 *)(e + 2);
    if (idx == NO_CLIP)
        return 0;
    return (f & 0x40000000)   ? RWORD(0x9abfe8, 4 * idx)
           : (f & 0x80000000) ? RWORD(0x8f40d8, 4 * (set * 0x536 + idx))
                              : RWORD(0x8f30d8, 4 * (set * 0x536 + idx));
}
