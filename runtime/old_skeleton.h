/** The game builds two skeletons for each man in a battle: the one it animates and draws (chr+0x160), and an older one
    (the nodes at model+0x174). A battle reads two nodes of the older one, so these two calls in the loop over the men
    (0x468DC0) build only those, and the node a held man hangs on when he reads it. */

enum { OLD_NODE = 0x70, OLD_NODE_MATRICES = 0x64, OLD_NODE_PARENT = 0x60, OLD_NODE_LOCAL = 0x20, OLD_CHAIN_MAX = 40 };
enum { MODEL_MEN_END = 0x92, WEAPON_ON_NODES = 0xBC, WEAPON_ON_NODES_LAST = 0xBF, SCENE_SHOWN = 0x10000 };

static int hangs_on_old_nodes(const u8 *weapon_slot)
{
    u32 id = *(const u16 *)(weapon_slot + 0x48);
    return id >= WEAPON_ON_NODES && id <= WEAPON_ON_NODES_LAST;
}

static int is_a_man(const u8 *character)
{
    return RWORD(character, 0xEA0) < MODEL_MEN_END && !character[0xEF5];
}

/** Whether a battle reads only nodes 0 and 1 of a man's older skeleton (0x40C58C, for a shot that leaves from him),
    beside the one that build_node_held_on gives to a man he holds. The others are read for weapons 0xBC to 0xBF
    (0x46964F, 0x471AA8) and for every weapon in a scene (0x4BC332). A model that hangs on another needs the stock code
    to find what it hangs on. */
static int reads_two_old_nodes(const u8 *man, const u8 *model)
{
    const u8 *nodes = RP(model, 0x174);
    int second_set = !!(RWORD(model, 0x178) & 2);
    return is_a_man(man) && !RWORD(model, 0x164)
        && !hangs_on_old_nodes(man + 0x194C) && !hangs_on_old_nodes(man + 0x194C + 0xC0)
        && !(*(const u32 *)0x801AA8 & SCENE_SHOWN)
        && nodes == RP(model, second_set ? 0x15C : 0x158)
        && !RP(nodes, OLD_NODE_PARENT) && RP(nodes, OLD_NODE + OLD_NODE_PARENT) == nodes;
}

static float *old_node_matrix(const u8 *model, int node, u32 buffer)
{
    return ((float **)RP(RP(model, 0x174), node * OLD_NODE + OLD_NODE_MATRICES))[buffer];
}

static void build_old_node(const u8 *model, int node, u32 buffer, const float *parent)
{
    void(__stdcall *const multiply)(float *, const void *, const void *) = (void *)0x5EB38E;
    float *matrix = old_node_matrix(model, node, buffer);
    multiply(matrix, RP(model, 0x174) + node * OLD_NODE + OLD_NODE_LOCAL, parent);
    matrix[15] = 1;
}

/** Builds the node of the holder that a held man hangs on (0x468FEB), for 0x4BC368 to read. It starts from the holder's
    nodes 0 and 1 in the same buffer: the loop may place the held man before his holder, and he then reads the pose of
    two ticks ago. Does nothing for a model that hangs on a horse or a weapon, whose nodes the game builds. */
static void build_node_held_on(const u8 *man, const u8 *model, u32 buffer)
{
    const u8 *holder = RP(man, 0x1940), *holding = RP(model, 0x164), *nodes;
    int chain[OLD_CHAIN_MAX], length = 0, node = model[0x16E];
    if (!holder || !holding || RP(holder, 0xEA4) != holding || !is_a_man(holder))
        return;
    nodes = RP(holding, 0x174);
    if (node >= *(const u16 *)(RP(holding, RWORD(holding, 0x178) & 2 ? 0x154 : 0x150) + 0x1E))
        return;
    for (; node > 1; node = (int)(RP(nodes, node * OLD_NODE + OLD_NODE_PARENT) - nodes) / OLD_NODE) {
        if (length == OLD_CHAIN_MAX || !RP(nodes, node * OLD_NODE + OLD_NODE_PARENT))
            return;
        chain[length++] = node;
    }
    for (int above = node; length; above = node) {
        node = chain[--length];
        build_old_node(holding, node, buffer, old_node_matrix(holding, above, buffer));
    }
}

/** Builds nodes 0 and 1 with the products of 0x4BC2B0 and 0x4BC1F0. Returns 0, for the stock code to build them all,
    for a man whose other nodes are read or who hangs on another model. */
__attribute__((used, cdecl, force_align_arg_pointer)) static int build_two_old_nodes(const u8 *man, const u8 *model)
{
    void(__stdcall *const multiply)(float *, const void *, const void *) = (void *)0x5EB38E;
    u32 buffer = *(const u32 *)0x140A290;
    build_node_held_on(man, model, buffer);
    if (!reads_two_old_nodes(man, model))
        return 0;
    float world[16];
    multiply(world, (const void *)0x140A2F0, model + 0x100);
    build_old_node(model, 0, buffer, world);
    build_old_node(model, 1, buffer, old_node_matrix(model, 0, buffer));
    return 1;
}

/** Copies nodes 0 and 1 from the other buffer, as 0x4BC6A0 does on a tick that does not build them. Returns 0, having
    done nothing, for a man whose other nodes are read. */
__attribute__((used, cdecl)) static int copy_two_old_nodes(const u8 *man, const u8 *model)
{
    const u8 *shape = RP(model, RWORD(model, 0x178) & 2 ? 0x154 : 0x150);
    if (!reads_two_old_nodes(man, model) || shape[0x20] || shape[0x21] < 2)
        return 0;
    u32 buffer = *(const u32 *)0x140A290;
    for (int node = 0; node < 2; node++)
        memcpy(old_node_matrix(model, node, buffer), old_node_matrix(model, node, buffer ^ 1), 64);
    return 1;
}

/** Takes the place of 0x4BC680 at 0x4690E6, where ebp is the man. It leaves through the end of 0x4BC2B0, which counts
    the builds: the frame rate's gate sits there, at 0x4BC66E. */
__attribute__((naked)) static void old_skeleton_build(void)
{
    __asm__("pushl 4(%esp)\n\tpushl %ebp\n\tcall _build_two_old_nodes\n\taddl $8, %esp\n\ttestl %eax, %eax\n\tjz 1f\n\t"
            "movl 4(%esp), %eax\n\tsubl $0x48, %esp\n\tpushl %ebx\n\tpushl %ebp\n\tpushl %esi\n\tpushl %edi\n\t"
            "movl %eax, %esi\n\tmovl $0x4BC662, %eax\n\tjmp *%eax\n"
            "1:\tmovl $0x4BC680, %eax\n\tjmp *%eax");
}

/** Takes the place of 0x4BC6A0 at 0x4690F7, where ebp is the man. */
__attribute__((naked)) static void old_skeleton_copy(void)
{
    __asm__("pushl 4(%esp)\n\tpushl %ebp\n\tcall _copy_two_old_nodes\n\taddl $8, %esp\n\ttestl %eax, %eax\n\tjz 1f\n\t"
            "ret\n"
            "1:\tmovl $0x4BC6A0, %eax\n\tjmp *%eax");
}

static int old_skeleton_install(void)
{
    const struct {
        u32 call;
        void (*instead)(void);
    } site[2] = {{0x4690E6, old_skeleton_build}, {0x4690F7, old_skeleton_copy}};
    for (int i = 0; i < 2; i++) {
        u8 distance[4];
        put32(distance, (u32)site[i].instead - (site[i].call + 5));
        if (!write_at(site[i].call + 1, distance, 4))
            return note_value("failed: could not write", site[i].call), 0;
    }
    return 1;
}
