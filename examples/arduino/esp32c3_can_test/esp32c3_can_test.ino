#include <Arduino.h>
#include <CanFwUpdate.h>
#include <fw_build_metadata.h>  // Generated from the consuming project's Git repository.
#include "board_config.h"

constexpr uint8_t NODE_ID = 1;
constexpr uint16_t NODE_TYPE = 1;  // Application type, shared across processor types.
constexpr char VERSION[] = "v4";


CanFwUpdate updater(NODE_ID);

void prepareForUpdate(void*) {
    // This reference board has no application outputs. In a consuming application,
    // drive every output to its safe state here, before flash operations can block.
}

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

    if (CAN_STANDBY_PIN >= 0) {
        digitalWrite(CAN_STANDBY_PIN, CAN_STANDBY_RUN_LEVEL);
        pinMode(CAN_STANDBY_PIN, OUTPUT);
    }

    updater.setBeforeUpdateCallback(prepareForUpdate);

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

    // Bound RX work so application timers and the updater watchdog get serviced.
    for (unsigned received = 0; received < 32 && twai_receive(&msg, 0) == ESP_OK; ++received) {
        idle = false;
        if (!updater.handleMessage(msg)) {
            if (updater.state() == CanFwUpdate::State::READY) {
                // Handle application commands here. After an update attempt,
                // require fresh commands before restoring application outputs.
            }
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
