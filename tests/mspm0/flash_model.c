/* Flash/power model for the production journal, image, policy and backend C.
 * Models one-write ECC words and unreadable torn words, not analog silicon.
 */
#include "backend.h"
#include "boot_state.h"
#include "hardware.h"
#include <string.h>

static uint8_t main_flash[2 * FW_BANK_SIZE], journal_flash[FW_JOURNAL_SIZE];
static bool main_programmed[2 * FW_BANK_SIZE / 8], journal_programmed[FW_JOURNAL_SIZE / 8];
static struct fw_update update;
static unsigned mapped;
static bool powered, restart_requested;
static int cut_operation, operations;
static unsigned cut_bytes;
static uint32_t fault_address = UINT32_MAX, now;
static uint8_t response[8], response_size;
static uint16_t response_id;
static uint32_t programs, erases;

static uint8_t *memory(uint32_t address, uint32_t length)
{
    if (address < 2 * FW_BANK_SIZE && length <= 2 * FW_BANK_SIZE - address) {
        return main_flash + (address ^ (mapped * FW_BANK_SIZE));
    }
    if (address >= FW_JOURNAL_BASE && length <= FW_JOURNAL_SIZE &&
        address - FW_JOURNAL_BASE <= FW_JOURNAL_SIZE - length) {
        return journal_flash + address - FW_JOURNAL_BASE;
    }
    return 0;
}

bool hw_read(uint32_t address, void *data, uint32_t length)
{
    uint8_t *source = memory(address, length);
    if (!powered || !source ||
        (fault_address != UINT32_MAX && address < fault_address + 8 &&
         address + length > fault_address)) { return false; }
    memcpy(data, source, length);
    return true;
}

static bool allowed(uint32_t address, uint32_t length)
{
    return (address >= FW_BANK_SIZE + FW_BOOT_SIZE &&
            address <= 2 * FW_BANK_SIZE - length) ||
        (address >= FW_JOURNAL_BASE && address <= FW_JOURNAL_BASE + FW_JOURNAL_SIZE - length);
}

static bool *programmed_word(uint32_t address)
{
    if (address < sizeof(main_flash)) {
        return &main_programmed[(address ^ (mapped * FW_BANK_SIZE)) / 8];
    }
    return &journal_programmed[(address - FW_JOURNAL_BASE) / 8];
}

bool hw_is_erased8(uint32_t address)
{
    uint8_t *source = memory(address, 8);
    if (!powered || !source || (address & 7) || !allowed(address, 8) ||
        *programmed_word(address)) { return false; }
    for (unsigned i = 0; i < 8; ++i) {
        if (source[i] != 0xff) { return false; }
    }
    return true;
}

bool hw_program8(uint32_t address, const uint32_t data[2])
{
    uint8_t *destination = memory(address, 8);
    if (!hw_is_erased8(address)) { return false; }
    programs++;
    if (operations++ == cut_operation) {
        unsigned bytes = cut_bytes > 8 ? 8 : cut_bytes;
        memcpy(destination, data, bytes);
        if (bytes) { *programmed_word(address) = true; }
        if (bytes > 0 && bytes < 8) { fault_address = address; }
        powered = false;
        return false;
    }
    memcpy(destination, data, 8);
    *programmed_word(address) = true;
    return true;
}

bool hw_erase_sector(uint32_t address)
{
    uint8_t *destination = memory(address, FW_SECTOR_SIZE);
    if (!powered || !destination || (address & (FW_SECTOR_SIZE - 1)) ||
        !allowed(address, FW_SECTOR_SIZE)) { return false; }
    erases++;
    if (operations++ == cut_operation) {
        unsigned bytes = cut_bytes > FW_SECTOR_SIZE ? FW_SECTOR_SIZE : cut_bytes;
        memset(destination, 0xff, bytes);
        for (unsigned offset = 0; offset + 8 <= bytes; offset += 8) {
            *programmed_word(address + offset) = false;
        }
        if (bytes & 7) { fault_address = address + (bytes & ~7U); }
        powered = false;
        return false;
    }
    memset(destination, 0xff, FW_SECTOR_SIZE);
    for (unsigned offset = 0; offset < FW_SECTOR_SIZE; offset += 8) {
        *programmed_word(address + offset) = false;
    }
    if (fault_address >= address && fault_address < address + FW_SECTOR_SIZE) {
        fault_address = UINT32_MAX;
    }
    return true;
}

unsigned hw_current_bank(void) { return mapped; }
void hw_watchdog_feed(void) { }
void hw_reboot(void) { restart_requested = true; }
uint32_t hw_millis(void) { return now; }
void hw_send(uint16_t id, const uint8_t *data, uint8_t length)
{
    response_id = id;
    response_size = length;
    memcpy(response, data, length);
}

void model_reset(void)
{
    memset(main_flash, 0xff, sizeof(main_flash));
    memset(journal_flash, 0xff, sizeof(journal_flash));
    memset(main_programmed, 0, sizeof(main_programmed));
    memset(journal_programmed, 0, sizeof(journal_programmed));
    mapped = 0;
    powered = true;
    restart_requested = false;
    fault_address = UINT32_MAX;
    cut_operation = -1;
    operations = programs = erases = now = response_size = 0;
}

void model_cut(int operation, unsigned bytes)
{ operations = 0; cut_operation = operation; cut_bytes = bytes; }
void model_restore_power(void) { powered = true; cut_operation = -1; }
void model_fault(uint32_t address) { fault_address = address; }
void model_map(unsigned slot) { mapped = slot; }
uint32_t model_programs(void) { return programs; }
uint32_t model_erases(void) { return erases; }
unsigned model_operations(void) { return operations; }
bool model_restart_requested(void) { return restart_requested; }
uint32_t model_protocol_state(void) { return update.state; }
bool model_start(unsigned slot, uint32_t boot_id)
{ return backend_start(&update, slot, boot_id, now); }

void model_seed(unsigned slot, const uint8_t *image, uint32_t size)
{
    memcpy(main_flash + slot * FW_BANK_SIZE + FW_BOOT_SIZE, image, size);
    for (uint32_t offset = 0; offset < size; offset += 8) {
        main_programmed[(slot * FW_BANK_SIZE + FW_BOOT_SIZE + offset) / 8] = true;
    }
}

void model_seed_journal(const uint8_t *data)
{
    memcpy(journal_flash, data, sizeof(journal_flash));
    for (unsigned offset = 0; offset < sizeof(journal_flash); offset += 8) {
        journal_programmed[offset / 8] = false;
        for (unsigned i = 0; i < 8; ++i) {
            if (data[offset + i] != 0xff) { journal_programmed[offset / 8] = true; }
        }
    }
}

/* Models a debugger programming all-ones padding with generated ECC. */
void model_journal_padding(uint32_t bytes)
{
    for (unsigned offset = 0; offset < bytes && offset < sizeof(journal_flash); offset += 8) {
        journal_programmed[offset / 8] = true;
    }
}

bool model_save(struct boot_state *state) { return journal_store(state); }
bool model_load(struct boot_state *state) { return journal_load(state); }
bool model_image_valid(unsigned slot, uint32_t size, uint32_t crc)
{ return image_validate(slot, size, crc); }

unsigned model_boot(void)
{
    mapped = 0;
    restart_requested = false;
    struct boot_state state;
    journal_load(&state);
    bool valid[2] = {false, false};
    for (unsigned i = 0; i < 2; ++i) {
        if (state.valid_mask & (1U << i)) {
            valid[i] = image_validate(i, state.size[i], state.crc[i]);
        }
    }
    unsigned slot = boot_choose(&state, valid);
    if (!journal_store(&state)) { return FW_NO_SLOT; }
    mapped = slot < 2 ? slot : 0;
    backend_start(&update, slot, state.boot_id, now);
    response_size = 0;
    return slot;
}

void model_time(uint32_t time_ms)
{
    now = time_ms;
    fw_poll(&update, now);
    backend_healthy(now - update.boot_started_ms);
}

void model_frame(uint16_t id, const uint8_t *data, uint8_t length)
{ fw_handle(&update, id, data, length, false, false, false, now); }

uint16_t model_response(uint8_t *data, uint8_t *length)
{
    memcpy(data, response, response_size);
    *length = response_size;
    response_size = 0;
    return response_id;
}

bool model_begin(uint32_t size) { return fw_platform_begin(size); }
bool model_write(uint32_t offset, const uint8_t *data, uint16_t size)
{ return fw_platform_write(offset, data, size); }
bool model_finish(uint32_t size, uint32_t crc) { return fw_platform_finish(size, crc); }
void model_abort(void) { fw_platform_abort(); }
bool model_confirm(uint32_t boot_id) { return fw_platform_confirm(boot_id); }
void model_healthy(uint32_t uptime) { backend_healthy(uptime); }

/* Raw model inspection only, independent of the runtime logical mapping. */
void model_physical(unsigned slot, uint32_t offset, uint8_t *data, uint32_t size)
{ memcpy(data, main_flash + slot * FW_BANK_SIZE + offset, size); }
