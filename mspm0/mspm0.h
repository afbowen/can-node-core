#ifndef AMIGA_MSPM0_PLATFORM_H
#define AMIGA_MSPM0_PLATFORM_H
#include "protocol.h"
#include "layout.h"

struct boot_handoff {
    uint32_t magic, boot_id, inverse_id, slot, stage;
};
#define HANDOFF_MAGIC 0x414d4831U
#define HANDOFF ((volatile struct boot_handoff *)FW_HANDOFF_ADDRESS)
void hw_early_init(void);
void hw_time_start(void);
void hw_run(struct fw_update *update);
void hw_jump(uint32_t stack, uint32_t reset) __attribute__((noreturn));
#endif
