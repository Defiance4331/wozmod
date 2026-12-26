/** Motions decoded once and kept, up to MOTION_BYTES of them. A track that never moves becomes a finished turn matrix,
    and the others keep only the numbers that move. The skeleton is read at every pose, so a decoded motion is good for as
    long as its motion is. Only the game's thread modifies the cache (0x41D050, 0x4BF740); worker threads read
    pre-prepared entries through decoded_pose_from while no eviction can run. */
struct still_track {
    int id;
    float rows[3][4], place[4], scale[3];
    u32 type;
};
/** A number that moves: its knots and cubics, inside the motion, and which of scale, turn and place it is. */
struct moving_part {
    const float *knots, *cubics;
    int count, to;
};
/** parts numbers follow it. still holds those that do not move. */
struct moving_track {
    int id, parts;
    u32 type;
    float still[3][4];
};
/** The still tracks follow it, then the moving ones. end is the first time some track has no number for. */
struct decoded_motion {
    const u8 *motion;
    struct decoded_motion *next;
    u32 size, used;
    float length, end;
    int scaled, stills, movers;
};
/** 255 characters in 255 motions of 16 KB, twice the usual size, fit. */
enum { MOTION_BYTES = 4 << 20, MOTION_BUCKETS = 1024, MOTION_TRACKS = 256, MOTION_BONES = 256 };
static struct decoded_motion *decoded_motions[MOTION_BUCKETS];
static u32 decoded_bytes, decoded_clock, decoded_evictions;
/** Goes up each time the game loads a motion, whose address may be one that a freed motion had. */
static u32 motion_loads;

static struct decoded_motion **decoded_link(const u8 *motion)
{
    struct decoded_motion **link = &decoded_motions[((u32)motion >> 4) * 0x9E3779B1u >> 22];
    while (*link && (*link)->motion != motion)
        link = &(*link)->next;
    return link;
}
static void drop_decoded(struct decoded_motion **link)
{
    struct decoded_motion *gone = *link;
    *link = gone->next, decoded_bytes -= gone->size, decoded_evictions++;
    HeapFree(GetProcessHeap(), 0, gone);
}
static void drop_least_used(void)
{
    struct decoded_motion **oldest = NULL;
    for (int i = 0; i < MOTION_BUCKETS; i++)
        for (struct decoded_motion **link = &decoded_motions[i]; *link; link = &(*link)->next)
            if (!oldest || decoded_clock - (*link)->used > decoded_clock - (*oldest)->used)
                oldest = link;
    drop_decoded(oldest);
}

/** Whether component c of a track is one number at every time, and that number. A zero may differ in its sign alone
    between two stretches, so every cubic must have the same bits. */
static int still_component(const u8 *track, int c, float *value)
{
    const int count = *(const int *)(track + 4 + 8 * c), first = *(const int *)(track + 8 + 8 * c);
    const float *k = (const float *)(track + 16 * first);
    if (k[0] || k[1] || k[2])
        return 0;
    for (int i = 1; i < count; i++)
        if (memcmp(k + 4 * i, k, 16))
            return 0;
    *value = ((0 * k[0] + k[1]) * 0 + k[2]) * 0 + k[3];
    return 1;
}
SSE_FLOATS static void scale_to_unit(float *turn)
{
    float by = 1 / __builtin_sqrtf(turn[0] * turn[0] + turn[1] * turn[1] + turn[2] * turn[2] + turn[3] * turn[3]);
    for (int axis = 0; axis < 4; axis++)
        turn[axis] *= by;
}
/** Decodes layer 0 of a motion. One that sample_motion refuses, or with too many tracks, ends before it starts. */
SSE_FLOATS static struct decoded_motion *decode_motion(const u8 *motion)
{
    static struct still_track stills[MOTION_TRACKS];
    static u8 movers[MOTION_TRACKS * (sizeof(struct moving_track) + 10 * sizeof(struct moving_part))]
        __attribute__((aligned(16)));
    const u8 *list = motion + 16 * (*(const int *)(motion + 0x20) + 2);
    const int tracks = *(const u16 *)list;
    const struct {
        int id, at;
    } *entry = (const void *)(list + 4);
    struct decoded_motion made = {motion, .length = *(const float *)(motion + 0x10), .end = __builtin_inff(),
                                  .scaled = motion[0xd] & MOTION_SCALED};
    u8 *to = movers;
    if (tracks > MOTION_TRACKS)
        made.end = -1;
    for (int i = 0; i < tracks && made.end > 0; i++) {
        const u8 *track = list + 16 * entry[i].at;
        const u32 type = *(const u32 *)track;
        if (type > TRACK_SCALE || type & 1 || entry[i].id < 0) {
            made.end = -1;
            break;
        }
        struct moving_track *moving = (struct moving_track *)to;
        struct moving_part *part = (struct moving_part *)(moving + 1);
        *moving = (struct moving_track){entry[i].id, .type = type};
        if (type >= TRACK_TURN)
            for (int row = type == TRACK_SCALE ? 0 : 1, c = 0; row < (type >= TRACK_PLACE ? 3 : 2); row++)
                for (int axis = 0; axis < (row == 1 ? 4 : 3); axis++, c++) {
                    const int count = *(const int *)(track + 4 + 8 * c), first = *(const int *)(track + 8 + 8 * c);
                    const float *knots = (const float *)(track + 16 * (first + count));
                    if (count < 1 || !(knots[count - 1] >= made.end))
                        made.end = count < 1 ? -1 : knots[count - 1];
                    if (count > 0 && !still_component(track, c, &moving->still[row][axis]))
                        part[moving->parts++] =
                            (struct moving_part){knots, (const float *)(track + 16 * first), count, 4 * row + axis};
                }
        if (moving->parts || type < TRACK_TURN) {
            made.movers++, to = (u8 *)(part + moving->parts);
            continue;
        }
        struct still_track *still = &stills[made.stills++];
        float one[4] = {1, 1, 1, 1}, matrix[16];
        scale_to_unit(moving->still[1]);
        struct bone_parts bone[4] = {{matrix, one, moving->still[1], one}};
        build_some(bone, 1, 0);
        still->id = entry[i].id, still->type = type;
        memcpy(still->rows, matrix, sizeof still->rows);
        memcpy(still->scale, moving->still[0], sizeof still->scale);
        memcpy(still->place, moving->still[2], sizeof still->place);
    }
    if (!(made.end > 0))
        made.stills = made.movers = 0, to = movers;
    const u32 still_size = made.stills * sizeof *stills, moving_size = to - movers;
    made.size = sizeof made + still_size + moving_size;
    while (decoded_bytes && decoded_bytes + made.size > MOTION_BYTES)
        drop_least_used();
    struct decoded_motion *kept = HeapAlloc(GetProcessHeap(), 0, made.size), **link = decoded_link(motion);
    if (!kept)
        return NULL;
    *kept = made, *link = kept, decoded_bytes += made.size;
    memcpy(kept + 1, stills, still_size);
    memcpy((u8 *)(kept + 1) + still_size, movers, moving_size);
    return kept;
}

/** The matrix of a bone whose track never moves, from its finished turn. */
SSE_VECTORS static void place_still(const struct still_track *track, const float rest[3][4], int scaled, float *to)
{
    const __m128 first_three = _mm_castsi128_ps(_mm_set_epi32(0, -1, -1, -1)), last_one = _mm_set_ps(1, 0, 0, 0);
    const float *scale = track->type == TRACK_SCALE ? track->scale : rest[0];
    for (int row = 0; row < 3; row++) {
        __m128 turned = _mm_loadu_ps(track->rows[row]);
        if (scaled)
            turned = _mm_and_ps(_mm_mul_ps(turned, _mm_set1_ps(scale[row])), first_three);
        _mm_storeu_ps(to + 4 * row, turned);
    }
    __m128 place = _mm_loadu_ps(track->type >= TRACK_PLACE ? track->place : rest[2]);
    _mm_storeu_ps(to + 12, _mm_or_ps(_mm_and_ps(place, first_three), last_one));
}
SSE_FLOATS static inline float moving_number(const struct moving_part *p, float time, int *stretch)
{
    const float *knots = p->knots;
    int at = *stretch;
    if (at >= p->count || !(time < knots[at]) || (at && time < knots[at - 1])) {
        int end = p->count;
        at = 0;
        while (at < end) {
            int middle = (at + end) / 2;
            if (time < knots[middle])
                end = middle;
            else
                at = middle + 1;
        }
        *stretch = at;
    }
    const float *k = p->cubics + 4 * at;
    float u = at ? (time - knots[at - 1]) / (knots[at] - knots[at - 1]) : time / knots[at];
    return ((u * k[0] + k[1]) * u + k[2]) * u + k[3];
}
/** Looks up or decodes clip on the game thread and bumps its LRU clock. Returns NULL when the clip cannot be decoded. */
static const struct decoded_motion *decoded_prepare(const u8 *clip)
{
    const u8 *motion = RP(clip, 0xc);
    struct decoded_motion *decoded = *decoded_link(motion);
    if (!decoded && !(decoded = decode_motion(motion)))
        return NULL;
    decoded->used = ++decoded_clock;
    return decoded;
}
/** Evaluates a pre-decoded motion into pose with no shared writes, safe to call from worker threads. Returns 0, perhaps
    with some of pose written, when sample_motion may refuse, for a time of -0, and where two tracks move one bone. */
SSE_FLOATS static int decoded_pose_from(const u8 *pose, const struct decoded_motion *decoded, float time)
{
    if (!decoded)
        return 0;
    if (time < 0)
        time = 0;
    if (time > decoded->length || !(time < decoded->end) || __builtin_signbit(time))
        return 0;
    const struct skeleton *skeleton = skeleton_of(pose);
    const int ids = skeleton->header->ids, bones = skeleton->header->bones,
              rest_scaled = skeleton->header->flags & SKELETON_SCALED, scaled = rest_scaled || decoded->scaled;
    float(*matrices)[16] = (float(*)[16])RP(pose, 0x10);
    u8 done[MOTION_BONES] = {0};
    if (bones > MOTION_BONES)
        return 0;
    const struct still_track *still = (const struct still_track *)(decoded + 1);
    for (int i = 0; i < decoded->stills; i++, still++) {
        const int b = still->id < ids ? skeleton->header->bone_of_id[still->id] : -1;
        if (b < 0)
            continue;
        if (b >= bones || done[b]++)
            return 0;
        place_still(still, skeleton->rest[b], scaled, matrices[b]);
    }
    const struct moving_track *track = (const struct moving_track *)still;
    struct bone_parts bone[4];
    float moved[4][3][4];
    int waiting = 0, stretch = 0;
    for (int i = 0; i < decoded->movers; i++) {
        const struct moving_part *part = (const struct moving_part *)(track + 1);
        const struct moving_track *next = (const struct moving_track *)(part + track->parts);
        const int b = track->id < ids ? skeleton->header->bone_of_id[track->id] : -1;
        if (b >= 0) {
            if (b >= bones || done[b]++)
                return 0;
            const float(*rest)[4] = skeleton->rest[b];
            float(*to)[4] = moved[waiting];
            memcpy(to, track->still, sizeof track->still);
            for (; part < (const struct moving_part *)next; part++)
                ((float *)to)[part->to] = moving_number(part, time, &stretch);
            if (track->type >= TRACK_TURN)
                scale_to_unit(to[1]);
            bone[waiting++] = (struct bone_parts){matrices[b], track->type == TRACK_SCALE ? to[0] : rest[0],
                                                  track->type >= TRACK_TURN ? to[1] : rest[1],
                                                  track->type >= TRACK_PLACE ? to[2] : rest[2]};
            if (waiting == 4)
                build_matrices(bone, scaled), waiting = 0;
        }
        track = next;
    }
    if (waiting)
        build_some(bone, waiting, scaled), waiting = 0;
    for (int b = 0; b < bones; b++) {
        if (done[b])
            continue;
        const float(*rest)[4] = skeleton->rest[b];
        bone[waiting++] = (struct bone_parts){matrices[b], rest[0], rest[1], rest[2]};
        if (waiting == 4)
            build_matrices(bone, rest_scaled), waiting = 0;
    }
    if (waiting)
        build_some(bone, waiting, rest_scaled);
    return 1;
}
/** All of a pose, as pose_at_rest and then sample_motion make it from layer 0. */
SSE_FLOATS static int decoded_pose(const u8 *pose, const u8 *clip, float time)
{
    return decoded_pose_from(pose, decoded_prepare(clip), time);
}
/** Takes the place of the two calls in 0x41CBA0, of 0x6202D0 and then of 0x621580. */
SSE_FLOATS CALLED_BY_GAME static void pose_character(const u8 *pose, int layer, const u8 *clip, float time)
{
    if (decoded_pose(pose, clip, time))
        return;
    pose_at_rest(pose);
    pose_in_motion(pose, layer, clip, time);
}
/** Takes the place of 0x623CC0, the only maker of motions, at its only call (0x4BF811). */
static const u8 *load_motion(void *stream, void *heap)
{
    const u8 *clip = ((const u8 *(*)(void *, void *))0x623CC0)(stream, heap);
    motion_loads++;
    if (clip) {
        struct decoded_motion **stale = decoded_link(RP(clip, 0xc));
        if (*stale)
            drop_decoded(stale);
    }
    return clip;
}
