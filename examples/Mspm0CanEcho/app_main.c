#include "mspm0.h"
#include "hardware.h"
#include "backend.h"

__attribute__((section(".image_header"), used))
const uint32_t image_header[8] = {
    FW_IMAGE_MAGIC, 1, FW_BOOT_SIZE, FW_NODE, FW_BUILD_ID, 0, 0, 0
};

int main(void)
{
    /* The fixed CSC armed WWDT0 before application startup. */
    hw_early_init();
    hw_time_start();
    struct fw_update update;
    if (HANDOFF->magic != HANDOFF_MAGIC || HANDOFF->inverse_id != ~HANDOFF->boot_id ||
        HANDOFF->stage != 2 || HANDOFF->slot != hw_current_bank() ||
        !backend_start(&update, HANDOFF->slot, HANDOFF->boot_id, 0)) {
        hw_reboot();
    }
    hw_run(&update);
    hw_reboot();
}
