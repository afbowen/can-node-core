/* Real service/backend/policy with the existing flash model. No RTOS emulation.
 * Wrap its no-op watchdog to observe the application's progress gate.
 */
#include "service.h"
#include "boot_state.h"
#include "mspm0.h"

static uint32_t clock_ms, feeds;

void __wrap_hw_watchdog_feed(void)
{
    if (fw_service_watchdog_allowed(clock_ms)) { feeds++; }
}

void service_model_reset(void)
{
    fw_service_fail();
    clock_ms = feeds = 0;
}

bool service_model_start(unsigned slot, uint32_t now_ms)
{
    struct boot_state state;
    if (!journal_load(&state)) { return false; }
    struct boot_handoff handoff = {
        HANDOFF_MAGIC, state.boot_id, ~state.boot_id, slot, 2
    };
    clock_ms = now_ms;
    return fw_service_init(&handoff, now_ms);
}

void service_model_time(uint32_t now_ms)
{
    clock_ms = now_ms;
    fw_service_poll(now_ms);
}

uint32_t service_model_feeds(void) { return feeds; }
