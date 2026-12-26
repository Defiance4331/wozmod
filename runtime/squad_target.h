#define SQUAD_FIELD(s, type, at) (*(const type *)((s) + (at)))
/** The bits of SQUAD_FLAGS, and of the word after it, of a squad that is no target (0x43CD46 to 0x43CD86). */
#define NO_TARGET 0xD40002
#define NO_TARGET_2 2
/** On the word after SQUAD_FLAGS: a squad with a post fights in the area of its post (0x43C85E), and within its reach
    (0x43C88C). */
#define FIGHTS_IN_AREA 0x80000
#define FIGHTS_IN_REACH 0x100000
/** In a cell's record at 0x14: no squad fights there (0x43C720), and it is part of an area (0x43B610). */
#define CELL_CLOSED 2
#define CELL_IN_AREA 0x20

/** The map at 0x89AC70: 32 cells of 5000 each way, and the steps from one cell to another for each kind of route. */
struct cell_map {
    u32 unknown;
    const u8 *const *cells;
    const u16 *steps[19];
    const u8 *first;
    u8 width;
};
_Static_assert(__builtin_offsetof(struct cell_map, first) == 0x54, "the map of cells");
struct cell {
    u8 x, z;
};
/** The cell of a place, as 0x439A70 and 0x439AB0 find it for a size of 5000 and 1000. */
SSE_VECTORS static inline struct cell cell_at(const float *place, int size)
{
    return (struct cell){_mm_cvttss_si32(_mm_load_ss(place)) / size, _mm_cvttss_si32(_mm_load_ss(place + 1)) / size};
}
static inline const u8 *cell_record(const struct cell_map *map, struct cell c)
{
    return c.x < 32 && c.z < 32 ? map->cells[c.z * 32 + c.x] : 0;
}
static inline u32 cell_flags(const u8 *record)
{
    return record ? SQUAD_FIELD(record, u32, 0x14) : 0;
}
static inline const float *squad_place(const u8 *s)
{
    return (const float *)(s + (SQUAD_FLAGS(s) & SQUAD_ON_FIELD ? 0x30 : 0x28));
}
static inline int cell_gap(struct cell a, struct cell b)
{
    int x = a.x > b.x ? a.x - b.x : b.x - a.x, z = a.z > b.z ? a.z - b.z : b.z - a.z;
    return x > z ? x : z;
}

/** Takes the place of 0x43CCB0: the first enemy in reach that is an officer's or a post's squad, or else the nearest one,
    or 0. 0x43C680 tells whether an enemy is in reach. It works out this squad's side of the question again for each of
    them, so here that is done once, and it is asked only about the few that are near enough. Those are found by
    holding both of a squad's places, only one of which counts, against the square round this squad's reach. */
SSE_VECTORS __attribute__((force_align_arg_pointer)) static const u8 *squad_to_fight(const u8 *s)
{
    const struct cell_map *map = *(const struct cell_map *const *)0x89AC70;
    const u32 flags = SQUAD_FLAGS(s), more = SQUAD_FIELD(s, u32, 0x84);
    const u8 order = s[0x79], side = s[0x77] == 2 ? 0 : s[0x77];
    const int post = order == 3 || order == 4;
    const float *from = post ? (const float *)(s + 0x38) : squad_place(s), *place = squad_place(s);
    const struct cell mine = cell_at(place, 5000), centre = cell_at(from, 1000);
    const u8 *here = cell_record(map, cell_at(from, 5000)), *best = 0;
    const u32 own_flags = cell_flags(cell_record(map, mine));
    const int in_area = post && more & FIGHTS_IN_AREA && cell_flags(here) & own_flags & CELL_IN_AREA;
    if (!here || (!in_area && ((post && !(more & FIGHTS_IN_REACH)) || own_flags & CELL_CLOSED)))
        return 0;
    /* 0x43B658 and 0x43C8B3 to 0x43C8DA. */
    const int steps = order == 3 ? 4 : order == 4 ? 3 : 8;
    /* 0x442670. On the field a squad farther off can be in reach too, and in an area every one is. */
    const int reach = flags & SQUAD_ON_FIELD || in_area ? 255
                      : order == 2                      ? 8
                      : order == 4 || order == 6        ? 2
                                                        : 4;
    const u16 *steps_to = map->steps[SQUAD_FIELD(s, u16, 0x70)] + ((here - map->first) >> 7 & 0xff) * map->width;
    float nearest = *(const float *)0x6CFC34;
    if (reach == 255) {
        for (const u8 *t = SQUAD(0); t < SQUAD(SQUADS); t += 0x88) {
            const u32 its = SQUAD_FLAGS(t);
            if (!(its & 1) || its & NO_TARGET || (t[0x77] == 2 ? 0 : t[0x77]) == side || t[0x84] & NO_TARGET_2 ||
                t[0x78] == 3)
                continue;
            const struct cell c = cell_at(squad_place(t), 5000);
            const u8 *there = cell_record(map, c);
            if (!there || (steps_to[(there - map->first) >> 7 & 0xff] & 0xfff) > steps ||
                !((int (*)(const u8 *, const u8 *))0x43C680)(s, t))
                continue;
            if (its & 0x8030)
                return t;
            if ((flags ^ its) & SQUAD_ON_FIELD ||
                ((c.x != mine.x || c.z != mine.z) && !((int (*)(const struct cell *, const u8 *))0x4A7950)(&c, s)))
                continue;
            const float away = ((float (*)(const float *, const float *))0x4A73B0)(place, squad_place(t));
            if (away < nearest)
                nearest = away, best = t;
        }
        return best;
    }
    /* 0x439AB0 puts a place left of the map in the last of 256 cells, far from every place in reach. */
    const int interior = centre.x > reach && centre.z > reach && centre.x < 160 && centre.z < 160;
    const __m128 middle = _mm_cvtepi32_ps(_mm_set_epi32(centre.z * 1000, centre.x * 1000, centre.z * 1000, centre.x * 1000));
    const __m128 edge_s = centre.x >= 160 || centre.z >= 160 ? _mm_castsi128_ps(_mm_set1_epi32(0x4e6e6b28))
                                                             : _mm_cvtsi32_ss(_mm_setzero_ps(), (reach + 1) * 1000);
    const __m128 edge = _mm_shuffle_ps(edge_s, edge_s, 0);
    const __m128 low = _mm_sub_ps(middle, interior ? _mm_shuffle_ps(_mm_cvtsi32_ss(_mm_setzero_ps(), reach * 1000),
                                                                    _mm_cvtsi32_ss(_mm_setzero_ps(), reach * 1000), 0)
                                                   : edge);
    const __m128 high = _mm_add_ps(middle, edge);
    for (const u8 *t = SQUAD(0); t < SQUAD(SQUADS); t += 0x88) {
        const u32 its = SQUAD_FLAGS(t);
        if ((its & (1u | NO_TARGET)) != 1u)
            continue;
        const __m128 places = _mm_loadu_ps((const float *)(t + 0x28));
        const __m128 upper = interior ? _mm_cmplt_ps(places, high) : _mm_cmple_ps(places, high);
        const int inside = _mm_movemask_ps(_mm_and_ps(_mm_cmpge_ps(places, low), upper));
        const int want = (its & SQUAD_ON_FIELD) ? 12 : 3;
        if ((inside & want) != want)
            continue;
        if ((t[0x77] == 2 ? 0 : t[0x77]) == side || t[0x84] & NO_TARGET_2 || t[0x78] == 3
            || (!interior && cell_gap(centre, cell_at(squad_place(t), 1000)) > reach))
            continue;
        const struct cell c = cell_at(squad_place(t), 5000);
        const u8 *there = cell_record(map, c);
        if (!there || (steps_to[(there - map->first) >> 7 & 0xff] & 0xfff) > steps ||
            !((int (*)(const u8 *, const u8 *))0x43C680)(s, t))
            continue;
        if (its & 0x8030)
            return t;
        if ((flags ^ its) & SQUAD_ON_FIELD ||
            ((c.x != mine.x || c.z != mine.z) && !((int (*)(const struct cell *, const u8 *))0x4A7950)(&c, s)))
            continue;
        const float away = ((float (*)(const float *, const float *))0x4A73B0)(place, squad_place(t));
        if (away < nearest)
            nearest = away, best = t;
    }
    return best;
}
