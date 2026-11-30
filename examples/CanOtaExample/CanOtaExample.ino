#include <Arduino.h>
#include <CanFwUpdate.h>
#include <fw_build_metadata.h>  // Generated from the consuming project's Git repository.

// Match these GPIOs to your board/transceiver wiring.
constexpr gpio_num_t CAN_TX = GPIO_NUM_2;
constexpr gpio_num_t CAN_RX = GPIO_NUM_3;
constexpr uint8_t NODE_ID = 1;
constexpr uint16_t NODE_TYPE = 1;  // Application type, shared across processor types.
constexpr char VERSION[] = "v4";


CanFwUpdate updater(NODE_ID);

/////////////
// HELPERS //
/////////////

bool initCAN() {
    twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX,
                                                          CAN_RX,
                                                          TWAI_MODE_NORMAL);
    twai_timing_config_t t = TWAI_TIMING_CONFIG_500KBITS();
    twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();

    g.rx_queue_len = 64;

    if (twai_driver_install(&g, &t, &f) != ESP_OK)
        return false;

    if (twai_start() != ESP_OK) {
        twai_driver_uninstall();
        return false;
    }

    return true;
}



//////////
// MAIN //
//////////

void setup() {

    // Pulling GPIO 21 low to disable transceiver standby (active)
    // The board used for this test has GPIO 21 tied to the CAN transceiver's standby pin; it
    // defaults to standby unless pulled low by the MCU for ultra-low-power sleep.
    pinMode(21, OUTPUT);
    digitalWrite(21, LOW);

    Serial.begin(115200);
    delay(300);
    Serial.printf("CAN OTA example: %s\r\n", VERSION);
    if (!initCAN()) {
        Serial.println("CAN initialization failed; resetting without confirming firmware");
        delay(1000);
        ESP.restart();
        return;
    }

    updater.enableHeartbeat(NODE_TYPE, FW_GIT_HASH, FW_GIT_DIRTY);

    // Complete application self-checks before entering loop(). The uploader
    // verifies CAN communication and confirms this boot; do not self-confirm.
    Serial.println("CAN ready; firmware confirmation is managed by the uploader");
}

void loop() {
    twai_message_t msg;
    bool idle = true;

    while (twai_receive(&msg, 0) == ESP_OK) {
        idle = false;
        if (!updater.handleMessage(msg)) {
            Serial.printf("App CAN RX: 0x%03lX [%d]\r\n",
                          (unsigned long)msg.identifier,
                          msg.data_length_code);
        }
    }

    // ATTENTION - Existing application logic runs here.
    // Also set idle = false when application CAN transmission is pending.

    updater.poll(idle);

    // Printing purely for this demo
    static uint32_t lastPrint = 0;
    if (millis() - lastPrint >= 1000) {
        lastPrint = millis();
        Serial.printf("CAN OTA example: %s\r\n", VERSION);
    }
    delay(1);
}
