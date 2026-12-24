/** The two motions a character changes between. The game holds both at one frame until the change is over (0x40D3A0), so
    their two poses are sampled once and only mixed at each step. The copy of the skeleton tells of a new model at an old
    address, and of lips that move in its rest pose. Only the game's thread may use them, like the decoded motions. */
enum { CHANGE_SLOTS = 64, CHANGE_BONES = 0x1800 / 0x30, CHANGE_IDS = 256 };
/** moved: how many bones the second motion moves, listed in bone, or -1 when the game must mix the change: two tracks of
    the second motion move one bone, or a motion turns a bone by angles, where 0x621110 reads a number that nothing set. */
struct kept_change {
    const u8 *clip[2];
    float frame[2], root[2][4];
    u32 character, loads, used;
    int moved;
    u8 bone[CHANGE_BONES];
    short header[6 + CHANGE_IDS];
    float rest[CHANGE_BONES][3][4], from[CHANGE_BONES][3][4], to[CHANGE_BONES][3][4];
};
static struct kept_change kept_changes[CHANGE_SLOTS];
/** The scale, turn and place of each bone, as 0x620FE0 fills them for the skeleton of a pose. */
struct pose_rows {
    const void *pose;
    float (*rows)[3][4];
};

/** Samples both ends into kept with the game's own functions. */
static void sample_change(struct kept_change *kept, const u8 *pose, const u8 *const clip[2], const float frame[2])
{
    const struct skeleton *skeleton = skeleton_of(pose);
    const int bones = skeleton->header->bones, ids = skeleton->header->ids;
    memcpy(kept->header, skeleton->header, 12 + 2 * ids);
    memcpy(kept->rest, skeleton->rest, bones * sizeof *kept->rest);
    memcpy(kept->from, kept->rest, bones * sizeof *kept->rest);
    static float all[CHANGE_BONES][3][4];
    float(*const rows[2])[3][4] = {kept->from, all};
    for (int end = 0; end < 2; end++) {
        const float time = ((float (*)(float))0x4BE0E0)(frame[end]);
        const struct pose_rows into = {pose + 4, rows[end]};
        ((void(__attribute__((thiscall)) *)(const void *, int, const u8 *, float))0x620FE0)(&into, 0, clip[end], time);
        ((void (*)(const u8 *, int, int, float, float *))0x4BF2D0)(clip[end], 0, 1, time, kept->root[end]);
        kept->clip[end] = clip[end], kept->frame[end] = frame[end];
    }
    kept->loads = motion_loads, kept->moved = 0;
    for (int end = 0; end < 2; end++) {
        const u8 *motion = RP(clip[end], 0xc), *list = motion + 16 * (*(const int *)(motion + 0x20) + 2);
        u8 seen[CHANGE_BONES] = {0};
        for (int i = 0; i < *(const u16 *)list; i++) {
            const int id = *(const int *)(list + 4 + 8 * i), b = id < ids ? skeleton->header->bone_of_id[id] : -1;
            if (b < 0)
                continue;
            if (*(list + 16 * *(const int *)(list + 8 + 8 * i)) & 1 || (end && seen[b]++)) {
                kept->moved = -1;
                return;
            }
            if (end)
                memcpy(kept->to[kept->moved], all[b], sizeof *all), kept->bone[kept->moved++] = b;
        }
    }
}
/** Both ends of the change that a character is in, sampled again only when one of the numbers they come from is new. NULL
    when the game must mix them. */
static const struct kept_change *change_ends(const u8 *character, const u8 *pose, const u8 *const clip[2],
                                             const float frame[2])
{
    static u32 clock;
    struct kept_change *kept = kept_changes;
    for (int i = 0; i < CHANGE_SLOTS && kept->character != (u32)character; i++)
        if (kept_changes[i].character == (u32)character || kept_changes[i].used < kept->used)
            kept = &kept_changes[i];
    kept->character = (u32)character, kept->used = ++clock;
    const struct skeleton *skeleton = skeleton_of(pose);
    const int bones = skeleton->header->bones, ids = skeleton->header->ids;
    if (bones > CHANGE_BONES || (u32)ids > CHANGE_IDS || RWORD(pose, 4))
        return NULL;
    if (kept->loads != motion_loads || memcmp(kept->clip, clip, sizeof kept->clip) ||
        memcmp(kept->frame, frame, sizeof kept->frame) || memcmp(kept->header, skeleton->header, 12 + 2 * ids) ||
        memcmp(kept->rest, skeleton->rest, bones * sizeof *kept->rest))
        sample_change(kept, pose, clip, frame);
    return kept->moved < 0 ? NULL : kept;
}
/** Mixes the two ends as 0x41C9F0 does, into the character's pose and the place of its root. Returns 0 with nothing
    written when the game must do it. */
SSE_FLOATS __attribute__((used, force_align_arg_pointer)) static int
mix_change(u8 *character, const u8 *pose, const u8 *new_clip, const u8 *old_clip, float old_frame, float new_frame,
           float left, float total)
{
    const u8 *const clip[2] = {old_clip, new_clip};
    const float frame[2] = {old_frame, new_frame};
    const struct kept_change *kept = change_ends(character, pose, clip, frame);
    if (!kept)
        return 0;
    const float in = (total - left) / total, out = 1 - in;
    const int bones = kept->header[5];
    static float mixed[CHANGE_BONES][3][4];
    memcpy(mixed, kept->from, bones * sizeof *mixed);
    *(float *)(character + 0xe80) = kept->root[1][0], *(float *)(character + 0xe88) = kept->root[1][2];
    *(float *)(character + 0xe84) = out * kept->root[0][1] + kept->root[1][1] * in;
    character[0xe90] = 1;
    for (int i = 0; i < kept->moved; i++) {
        float(*row)[4] = mixed[kept->bone[i]];
        const float(*to)[4] = kept->to[i];
        for (int part = 0; part < 3; part += 2)
            for (int axis = 0; axis < 3; axis++)
                row[part][axis] = to[part][axis] * in + out * row[part][axis];
        ((void (*)(float *, const float *, const float *, float))0x4BD780)(row[1], row[1], to[1], in);
    }
    float(*matrices)[16] = (float(*)[16])RP(pose, 0x10);
    for (int at = 0; at < bones; at += 4) {
        struct bone_parts bone[4];
        int n = 0;
        for (; n < 4 && at + n < bones; n++)
            bone[n] = (struct bone_parts){matrices[at + n], mixed[at + n][0], mixed[at + n][1], mixed[at + n][2]};
        build_some(bone, n, kept->header[0] & SKELETON_SCALED);
    }
    return 1;
}
/** Takes the place of 0x41C9F0 where 0x41CB40 calls it, with the character in esi, its pose in edi and the new motion in
    ebx, and leaves the change to 0x41C9F0 when mix_change does. */
__attribute__((naked)) static void change_character(void)
{
    __asm__("pushl 20(%esp)\n\tpushl 20(%esp)\n\tpushl 20(%esp)\n\tpushl 20(%esp)\n\tpushl 20(%esp)\n\t"
            "pushl %ebx\n\tpushl %edi\n\tpushl %esi\n\tcall _mix_change\n\taddl $32, %esp\n\t"
            "testl %eax, %eax\n\tje 1f\n\tret\n1:\tmovl $0x41C9F0, %eax\n\tjmp *%eax");
}
