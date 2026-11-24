#include "heartbeat.h"

bool fw_heartbeat_due(uint32_t *last_ms, uint32_t now_ms)
{
    if (now_ms - *last_ms < FW_HEARTBEAT_INTERVAL_MS) { return false; }
    *last_ms = now_ms;
    return true;
}

void fw_heartbeat_encode(uint8_t data[8], uint16_t node_type,
    uint32_t git_hash, uint8_t flags, uint8_t counter)
{
    data[0] = (uint8_t)node_type;
    data[1] = (uint8_t)(node_type >> 8);
    for (unsigned i = 0; i < 4; ++i) {
        data[2 + i] = (uint8_t)(git_hash >> (8 * i));
    }
    data[6] = flags & 7U;
    data[7] = counter;
}
