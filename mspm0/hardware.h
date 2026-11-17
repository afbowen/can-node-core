#ifndef AMIGA_UPDATE_HARDWARE_H
#define AMIGA_UPDATE_HARDWARE_H
#include <stdbool.h>
#include <stdint.h>

/* Small link-time boundary; tests supply a flash model, target uses DriverLib. */
bool hw_read(uint32_t address, void *data, uint32_t length);
bool hw_is_erased8(uint32_t address);
bool hw_program8(uint32_t address, const uint32_t data[2]);
bool hw_erase_sector(uint32_t address);
unsigned hw_current_bank(void);
void hw_watchdog_feed(void);
void hw_reboot(void);
void hw_send(uint16_t id, const uint8_t *data, uint8_t length);
uint32_t hw_millis(void);

#endif
