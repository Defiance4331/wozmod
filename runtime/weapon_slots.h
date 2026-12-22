#ifndef WOZMOD_WEAPON_SLOTS_H
#define WOZMOD_WEAPON_SLOTS_H

/* The game writes through the slot 0x4B6940 finds without a check (0x4B86DF), and a full table gives null. So the
   table holds every key a battle can ask for: the 413 distinct ones in the model table at 0x793930 (580 records). */
#define WEAPON_SLOTS_STOCK 0x8C07A0u
#define WEAPON_SLOTS_STOCK_COUNT 36u
#define WEAPON_SLOT_BYTES 20u
#define WEAPON_SLOT_COUNT 413u

/** Where stock, an address in the 36-slot table or past its end, falls in the table of WEAPON_SLOT_COUNT slots at
    table. A scan's end stays as far past the last slot. */
static unsigned int weapon_slot_moved(unsigned int stock, unsigned int table)
{
    unsigned int offset = stock - WEAPON_SLOTS_STOCK;
    if (offset >= WEAPON_SLOTS_STOCK_COUNT * WEAPON_SLOT_BYTES)
        offset += (WEAPON_SLOT_COUNT - WEAPON_SLOTS_STOCK_COUNT) * WEAPON_SLOT_BYTES;
    return table + offset;
}

#endif
