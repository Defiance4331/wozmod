#ifndef WOZMOD_SE_RESIDENT_H
#define WOZMOD_SE_RESIDENT_H

/* Shout banks loaded at boot follow the voice language too (issue 27).
   The game keeps a record of 13 words per sound-effect bank at 0x79858C: the bank's channel, then its slot in that
   channel (0xF: none). The sound manager (the pointer at 0xE003DC) keeps, from +0xC, the bank each (channel, slot)
   holds, channel * 16 + slot (0x5D6292). The loader 0x5D65A0 (cdecl: channel, slot, bank; load_se_bank 0x5D6060
   with the manager) reads the bank's header and data through hooks 38-41, which pick English or stock by the voice
   setting at that moment, puts the new bank in the pool and only then unregisters the bank the slot held (0x5D62AE).
   The banks of the generic unit types, 105-121 (base captains among them), take channels 4 and 5 (0x512900) and load
   once, at boot (init_se_channels 0x513880). A battle's sound setup (0x513E80) frees and reloads only the officers'
   banks, in channels 11-15 (0x512F20, then 0x513D20). So a player who changed the voice language in Options kept the
   other language's shouts from every boot-loaded bank until the game restarted.
   The runtime notes the language each bank loads in (hook 40, the data offset, asked once per load), and at each
   battle's sound setup, once the officers' banks are freed, loads again in its own slot every bank the manager holds
   in the other language. A bank with no English version holds stock either way and is left alone. */
#define SE_BANK_COUNT 0x7Eu  /* the loader's bank limit (0x5D60B7: bank <= 0x7D) */
#define SE_BANK_RECORDS ((const unsigned int *)0x79858C)  /* 13 words per bank: channel, slot */
#define SE_BANK_RECORD_WORDS 13u
#define SE_MANAGER (*(unsigned char *volatile *)0xE003DC)
#define SE_HELD(m) ((const unsigned int *)((m) + 0xC))  /* the bank in each (channel, slot): channel * 16 + slot */
#define SE_NO_SLOT 0xFu

struct se_held {
    unsigned int english[(SE_BANK_COUNT + 31) / 32];  /* the language each bank last loaded in: 1 English */
};

/* A load of bank whose data comes from the English bank (english) or the stock one. */
static inline void se_held_note(struct se_held *h, unsigned int bank, int english)
{
    if (bank >= SE_BANK_COUNT)
        return;
    if (english)
        h->english[bank >> 5] |= 1u << (bank & 31);
    else
        h->english[bank >> 5] &= ~(1u << (bank & 31));
}

/* Loads again, through load(channel, slot, bank), every bank that has an English version (english_has(bank)) and
   that the manager holds in the language other than the setting's (english: 1 English voices); records is the game's
   bank records, held the manager's table. Returns how many it loaded. */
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
