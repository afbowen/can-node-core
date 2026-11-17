#ifndef AMIGA_BOOT_STATE_H
#define AMIGA_BOOT_STATE_H
#include <stdbool.h>
#include <stdint.h>
#include "layout.h"

enum boot_phase { BOOT_IDLE, BOOT_VERIFIED, BOOT_TRIAL };

/* Fourteen words: 56-byte body, followed by CRC and commit magic on flash. */
struct boot_state {
    uint32_t generation;
    uint32_t boot_id;
    uint32_t size[2];
    uint32_t crc[2];
    uint32_t valid_mask;
    uint32_t confirmed;
    uint32_t previous;
    uint32_t candidate;
    uint32_t phase;
    uint32_t attempts[2];
    uint32_t reserved;
};

void boot_empty(struct boot_state *state);
bool journal_load(struct boot_state *state);
bool journal_store(struct boot_state *state);
/* Mutates state; caller MUST persist it before selecting/jumping to slot. */
unsigned boot_choose(struct boot_state *state, const bool image_valid[2]);
bool image_validate(unsigned slot, uint32_t size, uint32_t expected_crc);
uint32_t image_address(unsigned slot);

#endif
