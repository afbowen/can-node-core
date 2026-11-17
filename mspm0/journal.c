#include "boot_state.h"
#include "hardware.h"
#include "protocol.h"
#include <string.h>

#define RECORD_MAGIC 0x414d4a31U
struct record { struct boot_state state; uint32_t crc; uint32_t commit; };
typedef char record_size_check[sizeof(struct record) == 64 ? 1 : -1];

void boot_empty(struct boot_state *state)
{
    memset(state, 0, sizeof(*state));
    state->confirmed = state->previous = state->candidate = FW_NO_SLOT;
}

static bool slot_valid(uint32_t slot)
{
    return slot < 2 || slot == FW_NO_SLOT;
}

static bool valid_record(const struct record *record)
{
    const struct boot_state *state = &record->state;
    if (record->commit != RECORD_MAGIC || state->reserved != 0 ||
        state->valid_mask > 3 || state->phase > BOOT_TRIAL ||
        !slot_valid(state->confirmed) || !slot_valid(state->previous) ||
        !slot_valid(state->candidate)) {
        return false;
    }
    if ((state->phase == BOOT_IDLE) != (state->candidate == FW_NO_SLOT)) {
        return false;
    }
    for (unsigned i = 0; i < 2; ++i) {
        if ((state->valid_mask & (1U << i)) &&
            (state->size[i] < 0x120 || state->size[i] > FW_IMAGE_SIZE)) {
            return false;
        }
    }
    return (fw_crc32_update(UINT32_MAX, (const uint8_t *)state,
        sizeof(*state)) ^ UINT32_MAX) == record->crc;
}

static bool latest_record(struct record *latest, uint32_t *address)
{
    bool found = false;
    for (uint32_t offset = 0; offset < FW_JOURNAL_SIZE; offset += sizeof(*latest)) {
        struct record candidate;
        if (!hw_read(FW_JOURNAL_BASE + offset, &candidate, sizeof(candidate)) ||
            !valid_record(&candidate)) {
            continue;
        }
        if (!found || (int32_t)(candidate.state.generation - latest->state.generation) > 0) {
            *latest = candidate;
            *address = FW_JOURNAL_BASE + offset;
            found = true;
        }
    }
    return found;
}

bool journal_load(struct boot_state *state)
{
    struct record record;
    uint32_t address;
    if (!latest_record(&record, &address)) {
        boot_empty(state);
        return false;
    }
    *state = record.state;
    return true;
}

static bool erased(uint32_t address)
{
    /* All-ones data may already have programmed ECC; test actual blank words. */
    for (unsigned offset = 0; offset < sizeof(struct record); offset += 8) {
        if (!hw_is_erased8(address + offset)) { return false; }
    }
    return true;
}

bool journal_store(struct boot_state *state)
{
    struct record record, previous;
    uint32_t latest_address = FW_JOURNAL_BASE;
    bool found = latest_record(&previous, &latest_address);
    uint32_t page = latest_address & ~(FW_SECTOR_SIZE - 1U);
    uint32_t destination = found ? latest_address + sizeof(record) : page;
    while (destination < page + FW_SECTOR_SIZE && !erased(destination)) {
        destination += sizeof(record);
    }
    if (destination == page + FW_SECTOR_SIZE) {
        page = FW_JOURNAL_BASE + ((page == FW_JOURNAL_BASE) ? FW_SECTOR_SIZE : 0);
        if (!hw_erase_sector(page)) { return false; }
        destination = page;
    }
    record.state = *state;
    record.state.generation = found ? previous.state.generation + 1 : 1;
    record.crc = fw_crc32_update(UINT32_MAX, (const uint8_t *)&record.state,
        sizeof(record.state)) ^ UINT32_MAX;
    record.commit = RECORD_MAGIC;
    if (!valid_record(&record)) { return false; }
    const uint32_t *words = (const uint32_t *)&record;
    /* The final 8-byte word is a CRC + commit seal; never rewrite a word. */
    for (unsigned offset = 0; offset < sizeof(record); offset += 8) {
        if (!hw_program8(destination + offset, words + offset / 4)) { return false; }
    }
    struct record readback;
    if (!hw_read(destination, &readback, sizeof(readback)) ||
        memcmp(&record, &readback, sizeof(record)) != 0) {
        return false;
    }
    *state = record.state;
    return true;
}
