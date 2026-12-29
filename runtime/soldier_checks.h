/** What the stage script can tell of a squad's place. Its area checks go by cells of 5,000 (condition types 20 to 22,
    0x4EA6B0; commands 0x17, 0x1D and 30). Finer ones name the squad: 23 by cells of 1,000, and 24 by a distance
    (0x4EB8C0). Command 31 goes by cells of 1,000 for whoever is there. */
enum { CHECK_FINE_AREA = 23, CHECK_DISTANCE = 24, COMMAND_FINE_AREA = 31, FINE_AREAS = 16 };
/** The squads that a finer check names, and the areas of command 31: x, z of the first cell and of the last. */
static u8 checked_squads[SQUADS];
static u16 fine_areas[FINE_AREAS][4];
static unsigned fine_area_count;

/** The squad of a placement of the stage (0x4F53B0), or 0 for a player. places are the placements, 32 bytes each. */
static unsigned placed_squad(const u8 *places, unsigned count, unsigned place)
{
    if (place + 2 >= count)
        return 0;
    unsigned squad = *(const u16 *)(places + 32 * place + 0x18);
    squad = squad == 0x184 ? place : squad;
    return squad < SQUADS ? squad : 0;
}
/** Notes the squad of a placement as checked, with its army (0x4EA770) when army is set. */
static void check_squad(const u8 *places, unsigned count, unsigned place, int army)
{
    unsigned i = placed_squad(places, count, place);
    checked_squads[i] = 1;
    unsigned of = RWORD(SQUAD(i), 0x10);
    for (unsigned n = 0; army && i && of < 0x70 && n < 13; n++) {
        unsigned offset = (unsigned)(RP(0x7dacf0 + 0x6c * of, 4 * n) - SQUAD(0));
        if (offset % 0x88 == 0 && offset / 0x88 < SQUADS)
            checked_squads[offset / 0x88] = 1;
    }
}
/** Reads the finer checks of a stage script. script is its events: their count, two words, and where each is; an event is
    four bytes, how many conditions of 18 bytes and commands of 16 it has, and those (0x4F58E0). */
static void read_checks(const u8 *script, const u8 *places, unsigned count)
{
    memset(checked_squads, 0, sizeof checked_squads), fine_area_count = 0;
    if (!script || !places)
        return;
    for (unsigned e = 0; e < RWORD(script, 0); e++) {
        const u8 *event = script + RWORD(script, 12 + 4 * e), *at = event + 6;
        for (unsigned n = 0; n < event[4]; n++, at += 18) {
            const u16 *word = (const u16 *)(at + 2);
            if (*at == CHECK_FINE_AREA)
                check_squad(places, count, word[1], !word[0]);
            else if (*at == CHECK_DISTANCE)
                check_squad(places, count, word[0], 0), check_squad(places, count, word[1], 0);
        }
        for (unsigned n = 0; n < event[5]; n++, at += 16)
            if (*(const u16 *)at == COMMAND_FINE_AREA && fine_area_count < FINE_AREAS)
                memcpy(fine_areas[fine_area_count++], at + 2, sizeof *fine_areas);
    }
}
/** Brings the checks up to date with the stage and with the squads its script has placed since. */
static void update_checks(void)
{
    const u32 *count = (const u32 *)RP(0x9c9194, 0);
    read_checks(RP(0x9c919c, 0), RP(0x9c9198, 0), count ? *count : 0);
}
static int in_fine_area(const u16 *area, const float *at)
{
    int x = (int)at[0] / 1000, z = (int)at[1] / 1000;
    return x >= area[0] && x <= area[2] && z >= area[1] && z <= area[3];
}
/** Whether the script can tell a squad at map at from one at record: by the 5,000 cell, or by an area of command 31. */
static int told_apart(const float record[2], const float at[2])
{
    int apart = (int)record[0] / 5000 != (int)at[0] / 5000 || (int)record[1] / 5000 != (int)at[1] / 5000;
    for (unsigned n = 0; n < fine_area_count; n++)
        apart |= in_fine_area(fine_areas[n], at) != in_fine_area(fine_areas[n], record);
    return apart;
}
/** Keeps a squad that is drawn away from its map record, and would go to to, in the 5,000 cell of its record, and on the
    same side of the edge of every area of command 31. Where that cannot be it stays at back. */
static void keep_in_checks(const float record[2], const float back[2], float to[2])
{
    for (unsigned d = 0; d < 2; d++) {
        float low = 5000.f * (float)((int)record[d] / 5000);
        to[d] = to[d] < low + 1 ? low + 1 : to[d] > low + 4999 ? low + 4999 : to[d];
    }
    if (told_apart(record, to))
        to[0] = back[0], to[1] = back[1];
}
