#ifndef FW_FREERTOS_APPLICATION_H
#define FW_FREERTOS_APPLICATION_H
#include "service.h"

/* Call once from main, then create app tasks and start the scheduler. On failure,
 * caller must reset or leave the hardware watchdog unfed. No automatic confirm.
 */
bool fw_start(void);
void fw_app_progress(void); /* Task context, real application work completed. */
bool fw_can_send(const struct fw_can_frame *frame); /* Nonblocking, bounded queue. */
bool fw_can_receive(struct fw_can_frame *frame, uint32_t timeout_ms);
#endif
