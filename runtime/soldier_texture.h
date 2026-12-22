/** The faction variant the spawn gives a soldier (0x4405BD): the squad's (squad+0x7D) for cast records 0x6E to 0x345,
    else 0. */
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

/** The first texture of variant in a model's list of tex_count, stride textures a variant, as 0x46C3C0 picks it: 0 when
    the list is too short. */
static unsigned soldier_texture_offset(unsigned variant, unsigned stride, unsigned tex_count)
{
    if (!stride || !tex_count || variant >= tex_count / stride)
        return 0;
    return variant * stride;
}

/** The first texture of variant in a model's texture set, stride textures a variant, or NULL. */
static void *soldier_texture(const u8 *textures, unsigned variant, unsigned stride)
{
    u8 **list = (u8 **)RP(textures, 16);
    unsigned offset = soldier_texture_offset(variant, stride, RWORD(textures, 8));
    return list && list[offset] ? RP(list[offset], 0) : 0;
}
