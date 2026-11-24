/* Application-only DriverLib adapter. CSC and the validated NoRTOS board port
 * remain independent. Flash/ECC operations retain their existing bounds.
 */
#include "ti_msp_dl_config.h"
#include "application_driver.h"
#include "mspm0.h"
#include "hardware.h"
#include <string.h>

static volatile bool reading_flash, flash_read_fault;
volatile uint32_t received_requests, queued_replies, can_error_flags;

void hw_watchdog_feed(void)
{
    /* Backend erase/CRC loops also call here. Yield so application health can
     * advance during long operations; never feed on behalf of a stalled app.
     * This path is used only after the scheduler starts.
     */
    fw_driver_wait();
    if (fw_service_watchdog_allowed(hw_millis())) { DL_WWDT_restart(WWDT0); }
}

void hw_early_init(void)
{
    fw_board_safe_init();
    DL_SYSCTL_setFlashDEDErrorBehavior(DL_SYSCTL_ERROR_BEHAVIOR_NMI);
    DL_SYSCTL_setWWDT0ErrorBehavior(DL_SYSCTL_ERROR_BEHAVIOR_RESET);
    DL_WWDT_enablePower(WWDT0);
    delay_cycles(16);
    if (!DL_WWDT_isRunning(WWDT0)) {
        DL_WWDT_initWatchdogMode(WWDT0, DL_WWDT_CLOCK_DIVIDE_5,
            DL_WWDT_TIMER_PERIOD_15_BITS, DL_WWDT_RUN_IN_SLEEP,
            DL_WWDT_WINDOW_PERIOD_0, DL_WWDT_WINDOW_PERIOD_0);
        DL_WWDT_setActiveWindow(WWDT0, DL_WWDT_WINDOW0);
    }
    DL_WWDT_setCoreHaltBehavior(WWDT0, DL_WWDT_CORE_HALT_STOP);
    DL_WWDT_restart(WWDT0); /* One startup feed before application health exists. */
}

void hw_reboot(void)
{
    DL_SYSCTL_resetDevice(DL_SYSCTL_RESET_BOOT);
    for (;;) { /* Do not feed: WWDT0 is the independent fallback. */ }
}

void NMI_Handler(void)
{
    if (DL_SYSCTL_getPendingNonMaskableInterrupt() == DL_SYSCTL_NMI_IIDX_FLASH_DED &&
        reading_flash) {
        flash_read_fault = true;
        DL_SYSCTL_clearNonMaskableInterruptStatus(DL_SYSCTL_NMI_FLASH_DED);
        DL_SYSCTL_clearECCErrorStatus();
        return;
    }
    hw_reboot();
}

void HardFault_Handler(void) { hw_reboot(); }

unsigned hw_current_bank(void)
{
    return DL_SYSCTL_isExecuteFromUpperFlashBank() ? 1 : 0;
}

static bool range_inside(uint32_t address, uint32_t length, uint32_t base, uint32_t size)
{
    return address >= base && length <= size && address - base <= size - length;
}

bool hw_read(uint32_t address, void *data, uint32_t length)
{
    if (!range_inside(address, length, 0, 2 * FW_BANK_SIZE) &&
        !range_inside(address, length, FW_JOURNAL_BASE, FW_JOURNAL_SIZE)) {
        return false;
    }
    /* Literal prefetch can fault on a neighboring ECC-bad journal word. */
    uint32_t instruction_config = DL_CORE_getInstructionConfig();
    DL_CORE_configInstruction(instruction_config & DL_CORE_CACHE_ENABLED,
        instruction_config & DL_CORE_PREFETCH_ENABLED, DL_CORE_LITERAL_CACHE_DISABLED);
    __DSB();
    __ISB();
    flash_read_fault = false;
    reading_flash = true;
    const volatile uint8_t *source = (const volatile uint8_t *)address;
    uint8_t *destination = data;
    for (uint32_t i = 0; i < length && !flash_read_fault; ++i) {
        destination[i] = source[i];
    }
    __DSB();
    reading_flash = false;
    DL_CORE_configInstruction(instruction_config & DL_CORE_CACHE_ENABLED,
        instruction_config & DL_CORE_PREFETCH_ENABLED,
        instruction_config & DL_CORE_LITERAL_CACHE_ENABLED);
    __DSB();
    __ISB();
    return !flash_read_fault;
}

static bool writable(uint32_t address, uint32_t length)
{
    /* Logical upper bank is always inactive; both boot copies are excluded. */
    return range_inside(address, length, FW_BANK_SIZE + FW_BOOT_SIZE, FW_IMAGE_SIZE) ||
        range_inside(address, length, FW_JOURNAL_BASE, FW_JOURNAL_SIZE);
}

bool hw_is_erased8(uint32_t address)
{
    if ((address & 7) || !writable(address, 8)) { return false; }
    DL_FlashCTL_executeClearStatus(FLASHCTL);
    return DL_FlashCTL_blankVerifyFromRAM(FLASHCTL, address) ==
        DL_FLASHCTL_COMMAND_STATUS_PASSED;
}

bool hw_program8(uint32_t address, const uint32_t data[2])
{
    if (!hw_is_erased8(address)) { return false; }
    DL_FlashCTL_executeClearStatus(FLASHCTL);
    DL_FlashCTL_unprotectSector(FLASHCTL, address, DL_FLASHCTL_REGION_SELECT_MAIN);
    return DL_FlashCTL_programMemoryFromRAM64WithECCGenerated(FLASHCTL, address, data) ==
        DL_FLASHCTL_COMMAND_STATUS_PASSED;
}

bool hw_erase_sector(uint32_t address)
{
    if ((address & (FW_SECTOR_SIZE - 1)) || !writable(address, FW_SECTOR_SIZE)) {
        return false;
    }
    DL_FlashCTL_executeClearStatus(FLASHCTL);
    DL_FlashCTL_unprotectSector(FLASHCTL, address, DL_FLASHCTL_REGION_SELECT_MAIN);
    return DL_FlashCTL_eraseMemoryFromRAM(FLASHCTL, address,
        DL_FLASHCTL_COMMAND_SIZE_SECTOR) == DL_FLASHCTL_COMMAND_STATUS_PASSED;
}

bool fw_driver_try_send(const struct fw_can_frame *frame)
{
    if (DL_MCAN_getTxBufReqPend(MCAN0_INST) & 1U) { return false; }
    DL_MCAN_TxBufElement message = {
        .id = (uint32_t)frame->id << 18, .dlc = frame->length
    };
    memcpy(message.data, frame->data, frame->length);
    DL_MCAN_writeMsgRam(MCAN0_INST, DL_MCAN_MEM_TYPE_BUF, 0, &message);
    DL_MCAN_TXBufAddReq(MCAN0_INST, 0);
    queued_replies++;
    return true;
}

void hw_send(uint16_t id, const uint8_t *data, uint8_t length)
{
    if (id > 0x7ff || length > 8) { return; }
    struct fw_can_frame frame = {.id = id, .length = length};
    memcpy(frame.data, data, length);
    uint32_t started = hw_millis();
    while (fw_service_watchdog_allowed(hw_millis())) {
        if (fw_driver_try_send(&frame) || hw_millis() - started >= 100) { return; }
        fw_driver_wait();
    }
}

bool fw_driver_receive(struct fw_can_frame *frame)
{
    can_error_flags |= DL_MCAN_getIntrStatus(MCAN0_INST) &
        (DL_MCAN_INTERRUPT_RF0L | DL_MCAN_INTERRUPT_MRAF | DL_MCAN_INTERRUPT_BEU |
         DL_MCAN_INTERRUPT_ELO | DL_MCAN_INTERRUPT_EP | DL_MCAN_INTERRUPT_EW |
         DL_MCAN_INTERRUPT_BO | DL_MCAN_INTERRUPT_PEA | DL_MCAN_INTERRUPT_PED |
         DL_MCAN_INTERRUPT_WDI | DL_MCAN_INTERRUPT_ARA);
    DL_MCAN_RxFIFOStatus fifo = {.num = DL_MCAN_RX_FIFO_NUM_0};
    DL_MCAN_getRxFIFOStatus(MCAN0_INST, &fifo);
    if (!fifo.fillLvl) { return false; }
    DL_MCAN_RxBufElement message;
    DL_MCAN_readMsgRam(MCAN0_INST, DL_MCAN_MEM_TYPE_FIFO, 0, fifo.num, &message);
    DL_MCAN_writeRxFIFOAck(MCAN0_INST, fifo.num, fifo.getIdx);
    if (message.xtd || message.rtr || message.fdf || message.dlc > 8) { return false; }
    frame->id = message.id >> 18;
    frame->length = message.dlc;
    memcpy(frame->data, message.data, frame->length);
    received_requests++;
    return true;
}
