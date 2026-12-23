/** Which squads the game brings onto the field. In every tick 0x4371B0 ranks squads by distance, nearest first, and
    ends the list where their men pass the soldier budget. Of the squads off the field it ranks only a tenth at a time
    (0x4375F2), so one that fits now is sent off again as soon as another tenth has a nearer squad. */
#define SOLDIER_BUDGET (*(const u32 *)0x140A340)
#define CASTS (*(const u32 *)0x9C8FD0)
/** In SQUAD_FLAGS, a squad that is not ranked (0x4375AF), and the same in the word after it (0x4375BB). */
#define SQUAD_UNRANKED 0xC40002
#define SQUAD_UNRANKED_2 0x20000

/** The local variables of 0x4371B0 from its esp on. */
struct squad_ranking {
    u8 a[0x28];
    u32 count, paths[2];
    u8 b[4];
    u32 areas[2];
    const u8 *of_player[4];
    float player[8], score[SQUADS];
    u8 *squad[SQUADS];
    u8 c[4], rooms[32];
};
_Static_assert(__builtin_offsetof(struct squad_ranking, count) == 0x28 &&
                   __builtin_offsetof(struct squad_ranking, areas) == 0x38 &&
                   __builtin_offsetof(struct squad_ranking, score) == 0x70 &&
                   __builtin_offsetof(struct squad_ranking, squad) == 0x680 &&
                   __builtin_offsetof(struct squad_ranking, rooms) == 0xC94,
               "the squad manager's stack");

#define SQUAD_IN_REACH                                                                                                 \
    ((u32 (__attribute__((regparm(1))) *)(const u8 *, u8 *, float *, const float *, const u32 *, const u32 *,          \
                                          u32))0x436E60)

/** Puts the score 0x4371B0 gives a squad off the field in *score. Returns 0 for one it does not rank. */
static int score_off_field(const struct squad_ranking *r, u8 *s, float *score)
{
    u32 i, bits;
    if (!(SQUAD_FLAGS(s) & 1) || SQUAD_FLAGS(s) & (SQUAD_UNRANKED | SQUAD_ON_FIELD) ||
        *(const u32 *)(s + 0x84) & SQUAD_UNRANKED_2)
        return 0;
    for (i = 0; i < 4; i++)
        if (r->of_player[i] == s)
            return 0;
    /* 0x434ED3: a squad in mode 3 is ranked only on the field. */
    if (s[0x78] == 3 || !SQUAD_IN_REACH(r->rooms, s, score, r->player, r->paths, r->areas, 1))
        return 0;
    memcpy(&bits, score, 4);
    __asm__ volatile("push %1\n\tcall *%2\n\tadd $4, %%esp"
                     : "=t"(*score)
                     : "r"(bits), "r"(0x436D60), "S"(s)
                     : "eax", "ecx", "edx", "cc", "memory");
    return 1;
}

/** The most the field lowers a squad's score (0x436D60): the four casts there by half, any other one by 0.95 for being
    on it, and by 0.8 once its leader has a model. */
static float field_advantage(const u8 *s)
{
    u32 cast = (*(const u32 *)(s + 8) - CASTS) / 36;
    return cast == 0xC || cast == 0x41 || cast == 0x4D || cast == 0x5B ? 0.5f : 0.95f * 0.8f;
}

/** Whether the squad ranked at place n would keep its place on the field once every tenth has been ranked. */
static int squad_would_stay(const struct squad_ranking *r, u32 n)
{
    const u8 *me = r->squad[n];
    float mine = r->score[n] * field_advantage(me), score;
    u32 i, men = me[0x74] + 1u;
    for (i = 0; i < r->count; i++)
        if (SQUAD_FLAGS(r->squad[i]) & SQUAD_ON_FIELD && r->score[i] < mine)
            men += r->squad[i][0x74] + 1u;
    for (i = 2; i < SQUADS && men <= SOLDIER_BUDGET; i++)
        if (SQUAD(i) != me && score_off_field(r, SQUAD(i), &score) && score < mine)
            men += SQUAD(i)[0x74] + 1u;
    return men <= SOLDIER_BUDGET;
}
