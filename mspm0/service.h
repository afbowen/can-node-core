#ifndef FW_APPLICATION_SERVICE_H
#define FW_APPLICATION_SERVICE_H

#include <stdbool.h>
#include <stdint.h>
#include "app_config.h"

#if FW_NODE_ID < 1 || FW_NODE_ID > 31
#error "FW_NODE_ID must be 1..31 and match the installed CSC"
#endif
#if FW_NODE_TYPE < 1 || FW_NODE_TYPE > 65535
#error "FW_NODE_TYPE must be 1..65535"
#endif

/* Classic CAN, standard identifiers only. No DriverLib/RTOS types cross this API. */
struct fw_can_frame {
    uint16_t id;
    uint8_t length;
    uint8_t data[8];
};

extern const uint16_t fw_node_type;

/* OS/board adapters own init, poll and handle. Only that owner touches the backend.
 * Bare-metal callers can use the same functions from their foreground loop.
 */
struct boot_handoff;
bool fw_service_init(const struct boot_handoff *handoff, uint32_t now_ms);
void fw_service_poll(uint32_t now_ms);
/* Call after RX and application TX. idle=false drops this due heartbeat;
 * fw_driver_try_send() must be nonblocking and owned by this same caller.
 */
void fw_service_heartbeat(uint32_t now_ms, bool idle);
bool fw_service_handle(const struct fw_can_frame *frame, uint32_t now_ms);
bool fw_service_reserved_id(uint16_t id);

/* One application task reports real foreground progress, at least every second.
 * A missed deadline or explicit fault latches until reboot; late progress cannot
 * conceal a hang. Hardware adapters must gate every watchdog feed with allowed().
 */
#define FW_APP_PROGRESS_TIMEOUT_MS 1000U
void fw_service_app_progress(uint32_t now_ms);
bool fw_service_watchdog_allowed(uint32_t now_ms);
void fw_service_fail(void);

#endif
