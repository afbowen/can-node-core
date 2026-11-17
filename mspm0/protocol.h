#ifndef AMIGA_UPDATE_PROTOCOL_H
#define AMIGA_UPDATE_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "protocol_constants.h"

enum fw_state { FW_READY, FW_RECEIVING, FW_REBOOTING, FW_PENDING, FW_ROLLBACK };

struct fw_update {
    enum fw_state state;
    uint32_t boot_id;
    uint32_t boot_started_ms;
    uint32_t expected;
    uint32_t committed;
    uint32_t crc;
    uint32_t last_activity_ms;
    uint32_t reboot_at_ms;
    uint16_t block_length;
    uint16_t block_used;
    uint8_t next_sequence;
    uint8_t node;
    bool receiving_block;
    uint8_t block[FW_BLOCK_SIZE];
};

bool fw_init(struct fw_update *update, uint8_t node, uint32_t boot_id,
    bool pending, uint32_t boot_started_ms);
void fw_poll(struct fw_update *update, uint32_t now_ms);
bool fw_handle(struct fw_update *update, uint16_t id, const uint8_t *data,
    uint8_t length, bool extended, bool remote, bool fd, uint32_t now_ms);
uint32_t fw_crc32_update(uint32_t crc, const uint8_t *data, size_t length);

/* Implement these in the platform backend. No peripheral types cross this API.
 * begin: invalidate/erase only the inactive image, preserving the fallback.
 * write: return success only after durable write and readback.
 * finish: read back CRC, validate vectors/header, then publish a trial image.
 * confirm: durably confirm this boot. CRC alone must never confirm a boot.
 * abort: abandon staging; never alter the selected confirmed image.
 * reboot(true): request fallback; boot code must also handle crashes/hangs.
 */
bool fw_platform_begin(uint32_t size);
bool fw_platform_write(uint32_t offset, const uint8_t *data, uint16_t length);
bool fw_platform_finish(uint32_t size, uint32_t crc);
void fw_platform_abort(void);
bool fw_platform_confirm(uint32_t boot_id);
void fw_platform_reboot(bool rollback);
void fw_platform_watchdog_feed(void);
void fw_platform_send(uint16_t id, const uint8_t *data, uint8_t length);

#endif
