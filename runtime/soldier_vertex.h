/** Stream 0, a corner of a soldier's mesh (64 bytes, cache-line aligned). */
struct pe_vertex {
    float x, y, z, u, v;
    u32 color;
    float normal[3], weight[4];
    u8 at[4], dv[4];
    u32 pad;
};
_Static_assert(sizeof(struct pe_vertex) == 64, "pe_vertex must be 64 bytes");
/** Stream 1, one drawn figure. world has the rows of the matrix from its model to the world, and row the texture
    coordinates of its two poses. */
struct res_item {
    float world[3][4];
    float alpha, row[2], part;
};
/** A body, a weapon or a piece of a horse at x, y, z. It faces the angle whose sine and cosine are s and c. */
struct figure {
    float x, y, z, s, c, alpha;
};
static void stand_on_ground(struct res_item *item, const struct figure *f)
{
    const float world[3][4] = {{f->c, 0, f->s, f->x}, {0, 1, 0, f->y}, {-f->s, 0, f->c, f->z}};
    memcpy(item->world, world, sizeof world);
}
/** Places a rider, whose horse stands at f. His saddle is part of the way from one matrix to another; both have a row
    for each axis, as the game's do. */
static void stand_in_saddle(struct res_item *item, const struct figure *f, const float *from, const float *to,
                            float part)
{
    for (int axis = 0; axis < 4; axis++) {
        float at[3];
        for (int i = 0; i < 3; i++)
            at[i] = from[4 * axis + i] + part * (to[4 * axis + i] - from[4 * axis + i]);
        item->world[0][axis] = f->c * at[0] + f->s * at[2];
        item->world[1][axis] = at[1];
        item->world[2][axis] = f->c * at[2] - f->s * at[0];
    }
    item->world[0][3] += f->x, item->world[1][3] += f->y, item->world[2][3] += f->z;
}
#define VERTEX(field) 0, __builtin_offsetof(struct pe_vertex, field)
#define ITEM(field) 1, __builtin_offsetof(struct res_item, field)
enum { D3DDECLTYPE_FLOAT2 = 1, D3DDECLTYPE_FLOAT3 = 2, D3DDECLTYPE_FLOAT4 = 3, D3DDECLTYPE_D3DCOLOR = 4,
       D3DDECLTYPE_UBYTE4 = 5, D3DDECLTYPE_UNUSED = 17 };
enum { D3DDECLMETHOD_DEFAULT = 0 };
enum { D3DDECLUSAGE_POSITION = 0, D3DDECLUSAGE_NORMAL = 3, D3DDECLUSAGE_TEXCOORD = 5, D3DDECLUSAGE_COLOR = 10 };
/** What CreateVertexDeclaration takes, in the order Windows' own Direct3D 9 needs: by stream, then by offset. */
static const struct soldier_element {
    u16 stream, off;
    u8 type, method, usage, id;
} soldier_elements[] = {{VERTEX(x), D3DDECLTYPE_FLOAT3, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_POSITION, 0},
                        {VERTEX(u), D3DDECLTYPE_FLOAT2, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 0},
                        {VERTEX(color), D3DDECLTYPE_D3DCOLOR, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_COLOR, 0},
                        {VERTEX(normal), D3DDECLTYPE_FLOAT3, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_NORMAL, 0},
                        {VERTEX(weight), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 4},
                        {VERTEX(at), D3DDECLTYPE_UBYTE4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 3},
                        {VERTEX(dv), D3DDECLTYPE_UBYTE4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 5},
                        {ITEM(world[0]), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 1},
                        {ITEM(world[1]), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 2},
                        {ITEM(world[2]), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 6},
                        {ITEM(alpha), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 7},
                        {255, 0, D3DDECLTYPE_UNUSED, 0, 0, 0}};
#undef VERTEX
#undef ITEM
