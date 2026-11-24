#include "service.h"
#include "backend.h"
#include "hardware.h"
#include "mspm0.h"

#if FW_NODE != FW_NODE_ID
#error "Compile all updater objects with FW_NODE=FW_NODE_ID"
#endif

__attribute__((section(".image_header"), used))
const uint32_t image_header[8] = {
    FW_IMAGE_MAGIC, 1, FW_BOOT_SIZE, FW_NODE, FW_BUILD_ID, 0, 0, 0
};
const uint16_t fw_node_type = FW_NODE_TYPE;

static struct fw_update update;
static volatile uint32_t last_progress;
static volatile bool initialized, progress_seen, failed;

bool fw_service_init(const struct boot_handoff *handoff, uint32_t now_ms)
{
    initialized = progress_seen = failed = false;
    last_progress = now_ms;
    if (!handoff || handoff->magic != HANDOFF_MAGIC ||
        handoff->inverse_id != ~handoff->boot_id || handoff->stage != 2 ||
        handoff->slot > 1 || handoff->slot != hw_current_bank()) {
        return false;
    }
    initialized = backend_start(&update, handoff->slot, handoff->boot_id, now_ms);
    return initialized;
}

bool fw_service_watchdog_allowed(uint32_t now_ms)
{
    if (!initialized || failed || !progress_seen) { return false; }
    if (now_ms - last_progress >= FW_APP_PROGRESS_TIMEOUT_MS) {
        failed = true;
        return false;
    }
    return true;
}

void fw_service_app_progress(uint32_t now_ms)
{
    if (!initialized || failed) { return; }
    if (progress_seen && !fw_service_watchdog_allowed(now_ms)) { return; }
    last_progress = now_ms;
    progress_seen = true;
}

void fw_service_fail(void) { failed = true; }

bool fw_service_reserved_id(uint16_t id)
{
    return (id >= FW_CMD_ID_BASE && id <= FW_CMD_ID_BASE + 31) ||
        (id >= FW_DATA_ID_BASE && id <= FW_DATA_ID_BASE + 31) ||
        (id >= FW_STATUS_ID_BASE && id <= FW_STATUS_ID_BASE + 31);
}

void fw_service_poll(uint32_t now_ms)
{
    if (!fw_service_watchdog_allowed(now_ms)) { return; }
    fw_poll(&update, now_ms);
    backend_healthy(now_ms - update.boot_started_ms);
}

bool fw_service_handle(const struct fw_can_frame *frame, uint32_t now_ms)
{
    if (!frame || frame->id > 0x7ff || frame->length > 8 ||
        !fw_service_watchdog_allowed(now_ms)) {
        return true;
    }
    if (fw_service_reserved_id(frame->id)) {
        fw_handle(&update, frame->id, frame->data, frame->length,
            false, false, false, now_ms);
        return true; /* Other nodes' update traffic never enters the app queue. */
    }
    return false;
}
