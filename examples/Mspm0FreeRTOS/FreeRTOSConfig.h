#ifndef FW_EXAMPLE_FREERTOS_CONFIG_H
#define FW_EXAMPLE_FREERTOS_CONFIG_H

/* Reuse the pinned working GCC configuration, without modifying SDK sources. */
#include "ti_msp_dl_config.h"
#include "kernel/freertos/builds/LP_MSPM0G3519/release/FreeRTOSConfig.h"

#undef configCPU_CLOCK_HZ
#define configCPU_CLOCK_HZ CPUCLK_FREQ
#undef configUSE_TICKLESS_IDLE
#define configUSE_TICKLESS_IDLE 0
#undef configUSE_TIMERS
#define configUSE_TIMERS 0
#undef configUSE_MALLOC_FAILED_HOOK
#define configUSE_MALLOC_FAILED_HOOK 1
#undef INCLUDE_uxTaskGetStackHighWaterMark
#define INCLUDE_uxTaskGetStackHighWaterMark 1
#define configCHECK_HANDLER_INSTALLATION 1

void fw_assert_failed(void);
#undef configASSERT
#define configASSERT(condition) do { if (!(condition)) { fw_assert_failed(); } } while (0)
#endif
