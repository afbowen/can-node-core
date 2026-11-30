#pragma once

// ESP32-C3 CAN bench board, 4 MB flash, native USB. These are not tower PCB pins.
constexpr gpio_num_t CAN_TX = GPIO_NUM_2;
constexpr gpio_num_t CAN_RX = GPIO_NUM_3;
constexpr int CAN_STANDBY_PIN = 21;  // Use -1 for boards without MCU standby control.
constexpr uint8_t CAN_STANDBY_RUN_LEVEL = LOW;  // Low enables this transceiver.
