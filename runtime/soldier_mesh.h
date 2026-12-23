/** A part of one of the game's models, as its list at model+0x54 points to them. */
struct model_part {
    u32 type, vertex_buffer, palette, material, unread[3], index_buffer, unread_too[2];
    u32 first_corner, corners, first_index, indices;
};
enum { PART_LEFT_OUT, PART_RIGID, PART_SKINNED };
enum { RIGID_STRIDE = 36, PART_BONES = 32 };
/** How a part of this type, with vertices this wide, is laid out. Left out are cloth, 108 wide, which 0x627540
    simulates, and the formats only the animated weapons of a few officers have. */
static inline int part_format(u32 type, u32 stride)
{
    if (type == 55 || type == 63)
        return stride == RIGID_STRIDE ? PART_RIGID : PART_LEFT_OUT;
    if (type == 53 || type == 61)
        return stride == 44 || stride == 48 || stride == 52 ? PART_SKINNED : PART_LEFT_OUT;
    return PART_LEFT_OUT;
}
/** Whether the game draws a part of this type blended, after all the others (0x5B9E20): hair, plumes, manes. */
static inline int part_blends(u32 type)
{
    return type == 61 || type == 63;
}
/** Finds the inverse bind and the joint of row j in a part's palette. Hair hangs on bones numbered past the skeleton's,
    which the game moves on its own (0x62C120). Such a row gives those of the bone the strand grows from, so the hair
    stays as it was modelled. */
static void palette_row(const u32 *palette, u32 j, u32 skeleton_bones, u32 *inverse, u32 *joint)
{
    const u32 *rows = palette + 1, *row = rows + 3 * j;
    for (u32 i = 0; (row[2] & 65535) >= skeleton_bones && i < palette[0]; i++)
        if ((rows[3 * i + 2] & 65535) == (rows[3 * j + 1] & 65535))
            row = rows + 3 * i;
    *inverse = row[0], *joint = row[2] & 65535;
}
/** Writes the triangles of a part's strip to idx, their vertices moved by shift, and returns how many indices that
    took, or -1 when the strip leaves the part. */
static int copy_strip(const struct model_part *part, const u16 *strip, int shift, u16 *idx)
{
    int added = 0;
    for (u32 j = 2; j < part->indices; j++) {
        const u16 *z = strip + part->first_index + j - 2;
        if (z[0] == z[1] || z[1] == z[2] || z[0] == z[2])
            continue;
        for (int i = 0; i < 3; i++)
            if (z[i] < part->first_corner || z[i] >= part->first_corner + part->corners)
                return -1;
        idx[added++] = z[j & 1] + shift;
        idx[added++] = z[1 - (j & 1)] + shift;
        idx[added++] = z[2] + shift;
    }
    return added;
}
/** Copies a part's vertices from src to out. entry holds the pose-row entry of each of its bones. Returns 0, or an
    error number when a vertex names a bone that is not there. */
static int copy_corners(const struct model_part *part, const u8 *src, u32 stride, const int *entry, u32 bone_count,
                        struct pe_vertex *out)
{
    const int weights = stride == RIGID_STRIDE ? 0 : (stride - 40) / 4;
    for (u32 j = 0; j < part->corners; j++) {
        const float *s = (const float *)(src + (part->first_corner + j) * stride);
        const u8 *bones = stride == RIGID_STRIDE ? NULL : (const u8 *)(s + 3 + weights);
        const float *n = bones ? (const float *)(bones + 4) : s + 3;
        float rest = 1;
        struct pe_vertex *o = out + j;
        *o = (struct pe_vertex){s[0], s[1], s[2], n[4], n[5], RWORD(n, 12), {n[0], n[1], n[2]}};
        for (int m = 0; m < 4; m++)
            o->at[m] = .5f / PE_W;
        for (int m = 0; m <= weights; m++) {
            float weight = m == weights ? rest : s[3 + m];
            rest -= weight;
            if (weight <= 0)
                continue;
            if (bones && (bones[m] % 3 || bones[m] / 3 >= bone_count))
                return 17;
            int en = entry[bones ? bones[m] / 3 : 0];
            o->at[m] = (3 * (en % PE_LINE) + .5f) / PE_W, o->dv[m] = (float)(en / PE_LINE) / PE_H;
            o->weight[m] = weight;
        }
    }
    return 0;
}
