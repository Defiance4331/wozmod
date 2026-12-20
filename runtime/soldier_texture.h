/* Stock soldier texture variant selection (0x4405BD..0x4405E9, 0x4699C3..0x469B4B, 0x46C3C0).

   Character texture lists (0x8B6B24 + 188 * model) can hold multiple faction/color
   variants at stride [0x8B6B40 + 188 * model]. At spawn, 0x4405BD selects squad[0x7D]
   for cast indices in [0x6E, 0x346) (stored at chr+0xEEF) and 0 otherwise. At draw,
   0x46C3C0 selects offset = variant * stride when (variant + 1) * stride <= tex_count,
   falling back to 0 otherwise. */
static unsigned soldier_texture_variant(unsigned cast_addr, unsigned cast_base, unsigned squad_variant)
{
    if (!cast_base || cast_addr < cast_base)
        return 0;
    unsigned diff = cast_addr - cast_base;
    if (diff % 0x24u)
        return 0;
    unsigned cast_idx = diff / 0x24u;
    return (cast_idx >= 0x6eu && cast_idx < 0x346u) ? squad_variant : 0;
}

static unsigned soldier_texture_offset(unsigned variant, unsigned stride, unsigned tex_count)
{
    if (!stride || !tex_count || variant >= tex_count / stride)
        return 0;
    return variant * stride;
}
