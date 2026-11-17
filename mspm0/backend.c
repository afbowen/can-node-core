#include "backend.h"
#include "boot_state.h"
#include "hardware.h"
#include <string.h>

static struct boot_state state;
static unsigned running_slot, staging_slot = FW_NO_SLOT;
static uint32_t staging_size, staged;

bool backend_start(struct fw_update *update, unsigned active_slot, uint32_t boot_id,
    uint32_t boot_started_ms)
{
    bool loaded = journal_load(&state);
    if (active_slot < 2 && (!loaded || state.boot_id != boot_id ||
        !(state.valid_mask & (1U << active_slot)) ||
        !((state.phase == BOOT_TRIAL && state.candidate == active_slot) ||
          (state.phase == BOOT_IDLE && state.confirmed == active_slot)))) {
        return false;
    }
    running_slot = active_slot;
    staging_slot = FW_NO_SLOT;
    bool pending = state.phase == BOOT_TRIAL && state.candidate == active_slot;
    return fw_init(update, FW_NODE, boot_id, pending, boot_started_ms);
}

bool fw_platform_begin(uint32_t size)
{
    if (size < 0x120 || size > FW_IMAGE_SIZE || state.phase == BOOT_TRIAL) {
        return false;
    }
    staging_slot = 1U - hw_current_bank();
    if (staging_slot == running_slot || staging_slot == state.confirmed) { return false; }
    staging_size = size;
    staged = 0;
    state.valid_mask &= ~(1U << staging_slot);
    state.size[staging_slot] = state.crc[staging_slot] = 0;
    if (state.previous == staging_slot) { state.previous = FW_NO_SLOT; }
    state.candidate = FW_NO_SLOT;
    state.phase = BOOT_IDLE;
    if (!journal_store(&state)) { return false; }
    uint32_t base = image_address(staging_slot);
    for (uint32_t offset = 0; offset < size; offset += FW_SECTOR_SIZE) {
        if (!hw_erase_sector(base + offset)) { return false; }
        hw_watchdog_feed();
    }
    return true;
}

bool fw_platform_write(uint32_t offset, const uint8_t *data, uint16_t length)
{
    if (staging_slot > 1 || offset != staged || offset > staging_size ||
        !length || length > FW_BLOCK_SIZE || length > staging_size - offset ||
        (offset & 7) || ((length & 7) && offset + length != staging_size)) {
        return false;
    }
    for (unsigned i = 0; i < length; i += 8) {
        uint32_t words[2] = {UINT32_MAX, UINT32_MAX}, readback[2];
        unsigned bytes = length - i;
        if (bytes > 8) { bytes = 8; }
        memcpy(words, data + i, bytes);
        uint32_t address = image_address(staging_slot) + offset + i;
        if (!hw_program8(address, words) || !hw_read(address, readback, 8) ||
            memcmp(words, readback, 8) != 0) {
            return false;
        }
    }
    staged += length;
    return true;
}

bool fw_platform_finish(uint32_t size, uint32_t crc)
{
    if (staging_slot > 1 || size != staging_size || staged != size ||
        !image_validate(staging_slot, size, crc)) {
        return false;
    }
    state.size[staging_slot] = size;
    state.crc[staging_slot] = crc;
    state.valid_mask |= 1U << staging_slot;
    state.attempts[staging_slot] = 0;
    state.candidate = staging_slot;
    state.phase = BOOT_VERIFIED;
    return journal_store(&state);
}

void fw_platform_abort(void)
{
    if (staging_slot < 2) {
        journal_load(&state);
        if (state.phase != BOOT_TRIAL && state.confirmed != staging_slot) {
            state.valid_mask &= ~(1U << staging_slot);
            state.candidate = FW_NO_SLOT;
            state.phase = BOOT_IDLE;
            journal_store(&state);
        }
    }
    staging_slot = FW_NO_SLOT;
    staging_size = staged = 0;
}

bool fw_platform_confirm(uint32_t boot_id)
{
    if (!journal_load(&state) || state.boot_id != boot_id) {
        return false;
    }
    if (state.phase == BOOT_IDLE && state.confirmed == running_slot) { return true; }
    if (state.phase != BOOT_TRIAL || state.candidate != running_slot) { return false; }
    struct boot_state next = state;
    next.previous = state.confirmed;
    next.confirmed = running_slot;
    next.candidate = FW_NO_SLOT;
    next.phase = BOOT_IDLE;
    next.attempts[running_slot] = 0;
    if (!journal_store(&next)) { return false; }
    state = next;
    return true;
}

void backend_healthy(uint32_t uptime_ms)
{
    if (uptime_ms >= 10000 && state.phase == BOOT_IDLE && running_slot < 2 &&
        state.confirmed == running_slot && state.attempts[running_slot] != 0) {
        uint32_t attempts = state.attempts[running_slot];
        state.attempts[running_slot] = 0;
        if (!journal_store(&state)) { state.attempts[running_slot] = attempts; }
    }
}

void fw_platform_reboot(bool rollback) { (void)rollback; hw_reboot(); }
void fw_platform_watchdog_feed(void) { hw_watchdog_feed(); }
void fw_platform_send(uint16_t id, const uint8_t *data, uint8_t length)
{ hw_send(id, data, length); }
