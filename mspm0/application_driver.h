#ifndef FW_APPLICATION_DRIVER_H
#define FW_APPLICATION_DRIVER_H
#include "service.h"

/* The project supplies only safe GPIO and SysConfig initialization. */
void fw_board_safe_init(void);
void fw_board_can_init(void);

/* Only the CAN service owner calls these DriverLib operations. */
bool fw_driver_receive(struct fw_can_frame *frame);
bool fw_driver_try_send(const struct fw_can_frame *frame);
/* OS adapter: yield during the bounded updater-reply transmit wait. */
void fw_driver_wait(void);
#endif
