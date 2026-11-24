#ifndef FW_HEARTBEAT_H
#define FW_HEARTBEAT_H

#include <stdbool.h>
#include <stdint.h>

#define FW_HEARTBEAT_ID_BASE 0x6c0U
#define FW_HEARTBEAT_INTERVAL_MS 1000U
#define FW_HEARTBEAT_DIRTY 1U
#define FW_HEARTBEAT_RECOVERY 2U
#define FW_HEARTBEAT_PENDING 4U

/* Consume each due interval even when CAN is busy. No catch-up or TX queue. */
bool fw_heartbeat_due(uint32_t *last_ms, uint32_t now_ms);
void fw_heartbeat_encode(uint8_t data[8], uint16_t node_type,
    uint32_t git_hash, uint8_t flags, uint8_t counter);

#endif
