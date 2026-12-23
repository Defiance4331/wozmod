/** A part of one of the game's models, as its list at model+0x54 points to them. */
struct model_part {
    u32 type, vertex_buffer, palette, material, unread[3], index_buffer, unread_too[2];
    u32 first_corner, corners, first_index, indices;
};
enum { PART_LEFT_OUT, PART_RIGID, PART_SKINNED, PART_CLOTH };
enum { RIGID_STRIDE = 36, PART_BONES = 32, CLOTH_BONES = 4 };
/** A corner of cloth. It lies in a patch of 4 by 4 points of the cloth's grid, by one weight for each row of the patch,
    across, and one for each place in a row, along. The slopes are the weights' derivatives, and normal is in their
    frame, its last number the height above the patch. A corner whose second row names only point 0 is no cloth: along
    is then its place, across its weights, and the first row its bones. */
struct cloth_corner {
    float along[4], across[4];
    u32 color;
    float along_slope[4], across_slope[4];
    u8 point[4][4];
    float normal[4], u, v;
};
/** The bones a point of the grid moves with, by their rows in the cloth's palette. weight counts from two bones up. */
struct cloth_hold {
    float unread[4], weight[4];
    u32 count;
    u8 row[4];
    u32 unread_too[2];
};
/** The grid of a cloth, from a model's list at +0x60. The first driven points have a cloth_hold at holds, and the game
    moves the others on its own (0x62EFF0). rest has all of them as modelled, seen from the bone in the palette's first
    row. */
struct cloth {
    u32 root, points, driven, unread[5], palette, unread_too[16], rest, unread_three, holds, unread_four[2];
};
/** A cloth part at rest: the cloth, what it points to, and the row in the part's palette of each row in the cloth's. */
struct hung_cloth {
    const struct cloth *cloth;
    const float (*rest)[4];
    const struct cloth_hold *holds;
    int row[CLOTH_BONES];
};
/** How a part of this type, with vertices this wide, is laid out. Left out are the formats only the animated weapons of
    a few officers have. */
static inline int part_format(u32 type, u32 stride)
{
    if ((type == 53 || type == 61) && stride == sizeof(struct cloth_corner))
        return PART_CLOTH;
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
static void hang_corner(struct pe_vertex *corner, int m, int entry, float weight)
{
    corner->at[m] = (3 * (entry % PE_LINE) + .5f) / PE_W, corner->dv[m] = (float)(entry / PE_LINE) / PE_H;
    corner->weight[m] = weight;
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
            hang_corner(o, m, entry[bones ? bones[m] / 3 : 0], weight);
        }
    }
    return 0;
}
/** Copies a cloth part's vertices from src to out as the cloth hangs at rest: a point the game moves on its own stays
    with the part's first bone. entry holds the pose-row entry of each of the part's bones, up to CLOTH_BONES of them.
    Returns 0, or an error number when a vertex names a point or a bone that is not there. */
static int copy_cloth(const struct model_part *part, const struct cloth_corner *src, const struct hung_cloth *hung,
                      const int *entry, u32 bone_count, struct pe_vertex *out)
{
    const float(*rest)[4] = hung->rest;
    for (u32 j = 0; j < part->corners; j++) {
        const struct cloth_corner *c = src + part->first_corner + j;
        float place[3] = {0}, along[3] = {0}, across[3] = {0}, normal[3], weight[CLOTH_BONES] = {0};
        if (!(c->point[1][0] | c->point[1][1] | c->point[1][2] | c->point[1][3])) {
            memcpy(place, c->along, sizeof place), memcpy(normal, c->normal, sizeof normal);
            for (int m = 0; m < 4; m++) {
                if (c->across[m] <= 0)
                    continue;
                if (c->point[0][m] % 3 || c->point[0][m] / 3 >= bone_count)
                    return 17;
                weight[c->point[0][m] / 3] += c->across[m];
            }
        } else {
            for (int i = 0; i < 16; i++) {
                const int r = i / 4, k = i % 4;
                const u32 p = c->point[r][k];
                const float share = c->across[r] * c->along[k];
                if (p >= hung->cloth->points)
                    return 18;
                for (int x = 0; x < 3; x++) {
                    place[x] += share * rest[p][x];
                    along[x] += c->across[r] * c->along_slope[k] * rest[p][x];
                    across[x] += c->across_slope[r] * c->along[k] * rest[p][x];
                }
                if (p >= hung->cloth->driven) {
                    weight[0] += share;
                    continue;
                }
                const struct cloth_hold *hold = hung->holds + p;
                if (hold->count < 2)
                    weight[hung->row[hold->row[0]]] += share;
                else
                    for (u32 m = 0; m < hold->count; m++)
                        weight[hung->row[hold->row[m]]] += share * hold->weight[m];
            }
            const float up[3] = {across[1] * along[2] - across[2] * along[1],
                                 across[2] * along[0] - across[0] * along[2],
                                 across[0] * along[1] - across[1] * along[0]};
            for (int x = 0; x < 3; x++) {
                place[x] += c->normal[3] * up[x];
                normal[x] = c->normal[0] * along[x] + c->normal[1] * across[x] + c->normal[2] * up[x];
            }
        }
        const float length = __builtin_sqrtf(normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]);
        out[j] = (struct pe_vertex){place[0], place[1], place[2], c->u, c->v, c->color,
                                    {normal[0] / length, normal[1] / length, normal[2] / length}};
        for (u32 m = 0; m < CLOTH_BONES; m++)
            hang_corner(out + j, m, entry[m < bone_count ? m : 0], weight[m]);
    }
    return 0;
}
