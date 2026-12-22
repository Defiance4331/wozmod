/** Stream 0, a corner of a soldier's mesh. */
struct pe_vertex {
    float x, y, z, u, v;
    u32 color;
    float normal[3], at[4], weight[4], dv[4];
};
/** Stream 1, one drawn figure. */
struct res_item {
    float x, y, z, s, c, alpha, padding;
    float row;
};
#define VERTEX(field) 0, __builtin_offsetof(struct pe_vertex, field)
#define ITEM(field) 1, __builtin_offsetof(struct res_item, field)
enum { D3DDECLTYPE_FLOAT2 = 1, D3DDECLTYPE_FLOAT3 = 2, D3DDECLTYPE_FLOAT4 = 3, D3DDECLTYPE_D3DCOLOR = 4,
       D3DDECLTYPE_UNUSED = 17 };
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
                        {VERTEX(at), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 3},
                        {VERTEX(weight), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 4},
                        {VERTEX(dv), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 5},
                        {ITEM(x), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 1},
                        {ITEM(c), D3DDECLTYPE_FLOAT4, D3DDECLMETHOD_DEFAULT, D3DDECLUSAGE_TEXCOORD, 2},
                        {255, 0, D3DDECLTYPE_UNUSED, 0, 0, 0}};
#undef VERTEX
#undef ITEM
