#ifndef WOZMOD_SE_RESIDENT_H
#define WOZMOD_SE_RESIDENT_H

#define SE_BANK_COUNT 0x7Eu  /* the loader refuses a bank above 0x7D (0x5D60B7) */
#define SE_BANK_RECORDS ((const unsigned int *)0x79858C)
#define SE_BANK_RECORD_WORDS 13u
#define SE_MANAGER (*(unsigned char *volatile *)0xE003DC)
#define SE_HELD(m) ((const unsigned int *)((m) + 0xC))
#define SE_NO_SLOT 0xFu

/** The language each bank last loaded in, a bit a bank: 1 English. */
struct se_held {
    unsigned int english[(SE_BANK_COUNT + 31) / 32];
};

static inline void se_held_note(struct se_held *h, unsigned int bank, int english)
{
    if (bank >= SE_BANK_COUNT)
        return;
    if (english)
        h->english[bank >> 5] |= 1u << (bank & 31);
    else
        h->english[bank >> 5] &= ~(1u << (bank & 31));
}

/** Loads again, through load(channel, slot, bank), every bank that has an English version (english_has) and that
    held, the manager's table, holds in the language other than english (1: English). Returns how many it loaded.
    Call it once the battle setup has freed the officers' banks: load pools the new bank before it drops the old one
    (0x5D62AE). */
static inline unsigned int se_reload_other_language(const struct se_held *h, const unsigned int *records,
                                                    const unsigned int *held, int (*english_has)(unsigned int bank),
                                                    int english, int (*load)(unsigned int, unsigned int, unsigned int))
{
    unsigned int bank, channel, slot, count = 0;
    for (bank = 0; bank < SE_BANK_COUNT; bank++) {
        channel = records[SE_BANK_RECORD_WORDS * bank], slot = records[SE_BANK_RECORD_WORDS * bank + 1];
        if (channel > 0xF || slot >= SE_NO_SLOT || held[channel * 16 + slot] != bank || !english_has(bank))
            continue;
        if (!(h->english[bank >> 5] >> (bank & 31) & 1) != !english && load(channel, slot, bank))
            count++;
    }
    return count;
}

#endif
