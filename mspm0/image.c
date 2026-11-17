#include "boot_state.h"
#include "hardware.h"
#include "protocol.h"

uint32_t image_address(unsigned slot)
{
    return ((slot ^ hw_current_bank()) * FW_BANK_SIZE) + FW_BOOT_SIZE;
}

bool image_validate(unsigned slot, uint32_t size, uint32_t expected_crc)
{
    uint32_t vectors[2], header[8];
    if (slot > 1 || size < 0x120 || size > FW_IMAGE_SIZE) { return false; }
    uint32_t base = image_address(slot);
    if (!hw_read(base, vectors, sizeof(vectors)) ||
        !hw_read(base + FW_IMAGE_HEADER_OFFSET, header, sizeof(header))) {
        return false;
    }
    uint32_t reset = vectors[1] & ~1U;
    if (vectors[0] <= FW_RAM_START || vectors[0] > FW_RAM_END ||
        (vectors[0] & 7) || !(vectors[1] & 1) ||
        reset < FW_BOOT_SIZE + 0x120 || reset >= FW_BOOT_SIZE + size ||
        header[0] != FW_IMAGE_MAGIC || header[1] != 1 ||
        header[2] != FW_BOOT_SIZE || header[3] != FW_NODE ||
        header[5] != 0 || header[6] != 0 || header[7] != 0) {
        return false;
    }
    uint32_t crc = UINT32_MAX;
    for (uint32_t offset = 0; offset < size;) {
        uint8_t data[128];
        uint32_t length = size - offset;
        if (length > sizeof(data)) { length = sizeof(data); }
        if (!hw_read(base + offset, data, length)) { return false; }
        crc = fw_crc32_update(crc, data, length);
        offset += length;
        hw_watchdog_feed();
    }
    return (crc ^ UINT32_MAX) == expected_crc;
}
