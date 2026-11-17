#include "ti_msp_dl_config.h"
#include "mspm0.h"
#include "hardware.h"
#include "boot_state.h"
#include "backend.h"

static void run_selected(void)
{
    if (HANDOFF->magic != HANDOFF_MAGIC || HANDOFF->inverse_id != ~HANDOFF->boot_id ||
        HANDOFF->stage != 1 || (HANDOFF->slot > 1 && HANDOFF->slot != FW_NO_SLOT)) {
        hw_reboot();
    }
    HANDOFF->stage = 2; /* Consumed once. Every later SYSRST must revisit BOOTRST. */
    if (HANDOFF->slot == FW_NO_SLOT) {
        struct fw_update update;
        hw_time_start();
        backend_start(&update, FW_NO_SLOT, HANDOFF->boot_id, 0);
        hw_run(&update);
        hw_reboot();
    }
    uint32_t vectors[2];
    if (!hw_read(FW_BOOT_SIZE, vectors, sizeof(vectors))) { hw_reboot(); }
    __disable_irq();
    SysTick->CTRL = 0;
    SCB->ICSR = SCB_ICSR_PENDSTCLR_Msk | SCB_ICSR_PENDSVCLR_Msk;
    NVIC->ICER[0] = UINT32_MAX;
    NVIC->ICPR[0] = UINT32_MAX;
    SCB->VTOR = FW_BOOT_SIZE;
    __DSB();
    __ISB();
    hw_jump(vectors[0], vectors[1]);
}

int main(void)
{
    hw_early_init();
    if (DL_SYSCTL_isINITDONEIssued()) {
        run_selected();
        hw_reboot();
    }
    struct boot_state state;
    journal_load(&state);
    bool valid[2] = {false, false};
    for (unsigned i = 0; i < 2; ++i) {
        if (state.valid_mask & (1U << i)) {
            valid[i] = image_validate(i, state.size[i], state.crc[i]);
        }
    }
    unsigned slot = boot_choose(&state, valid);
    if (!journal_store(&state)) { slot = FW_NO_SLOT; }
    HANDOFF->magic = HANDOFF_MAGIC;
    HANDOFF->boot_id = state.boot_id;
    HANDOFF->inverse_id = ~state.boot_id;
    HANDOFF->slot = slot;
    HANDOFF->stage = 1;
    /* These policy registers are used only by CSC before INITDONE. */
    if (slot == 1) { DL_SYSCTL_executeFromUpperFlashBank(); }
    else { DL_SYSCTL_executeFromLowerFlashBank(); }
    __DSB();
    DL_SYSCTL_issueINITDONE();
    for (;;) { /* Expected SYSRST, with watchdog fallback. */ }
}
