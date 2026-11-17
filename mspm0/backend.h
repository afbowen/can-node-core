#ifndef AMIGA_UPDATE_BACKEND_H
#define AMIGA_UPDATE_BACKEND_H
#include "protocol.h"
bool backend_start(struct fw_update *update, unsigned active_slot, uint32_t boot_id,
    uint32_t boot_started_ms);
void backend_healthy(uint32_t uptime_ms);
#endif
