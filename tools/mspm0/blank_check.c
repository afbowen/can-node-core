/* G3519 commissioning diagnostic. SRAM only; no erase or program operations. */
#include <ti/driverlib/driverlib.h>

struct BlankResult {
    uint32_t magic, complete, errors, first_error;
    uint32_t secstatus, main_protection, data_protection, watchdog_running;
    uint8_t blank[65536 + 2048 + 128]; /* MAIN, DATA, NONMAIN config; one byte/8 B. */
};

volatile struct BlankResult result __attribute__((section(".results")));

static void check_region(uint32_t address, unsigned words, unsigned offset)
{
    for (unsigned i = 0; i < words; ++i) {
        DL_FlashCTL_executeClearStatus(FLASHCTL);
        DL_FLASHCTL_COMMAND_STATUS status =
            DL_FlashCTL_blankVerifyFromRAM(FLASHCTL, address + 8 * i);
        DL_FLASHCTL_FAIL_TYPE failure = DL_FlashCTL_getFailureStatus(FLASHCTL);
        uint8_t blank = 2;
        if (status == DL_FLASHCTL_COMMAND_STATUS_PASSED &&
            failure == DL_FLASHCTL_FAIL_TYPE_NO_FAILURE) { blank = 1; }
        if (status == DL_FLASHCTL_COMMAND_STATUS_FAILED &&
            failure == DL_FLASHCTL_FAIL_TYPE_VERIFY_ERROR) { blank = 0; }
        if (blank == 2) {
            if (result.errors == 0) { result.first_error = address + 8 * i; }
            result.errors++;
        }
        result.blank[offset + i] = blank;
    }
}

void check_flash(void)
{
    result.magic = 0x424c4e4b;
    result.complete = 0;
    result.errors = 0;
    result.first_error = 0;
    result.secstatus = SYSCTL->SECCFG.SECSTATUS;
    result.main_protection = SYSCTL->SECCFG.FWEPROTMAIN;
    result.data_protection = SYSCTL->SECCFG.FWPROTMAINDATA;
    /* CSC enables WWDT0 early; a running watchdog forbids factory programming. */
    result.watchdog_running = DL_WWDT_isRunning(WWDT0);
    check_region(0, 65536, 0);
    check_region(0x41d00000, 2048, 65536);
    /* The second NONMAIN sector is OTP and read-only after INITDONE. */
    check_region(0x41c00000, 128, 65536 + 2048);
    result.complete = 1;
    __asm volatile (".global blank_check_complete\nblank_check_complete:\nb blank_check_complete\n");
    for (;;) { __NOP(); }
}

__attribute__((naked, noreturn)) void _start(void)
{
    __asm volatile (
        "cpsid i\n"
        "ldr r0, =0x2021ff00\n"
        "mov sp, r0\n"
        "bl check_flash\n"
        "b .\n"
        ".global _park\n_park:\n"
        "cpsid i\n"
        "b .\n");
}
