#pragma once

#include <Arduino.h>
#include "driver/twai.h"
#include "CanFwUpdateProtocol.h"

// Prototype only: no authentication, use on a trusted CAN bus.
class CanFwUpdate {
    public:
        enum class State : uint8_t {
            READY,
            RECEIVING,
            REBOOTING,
            PENDING,
            ROLLBACK
        };
        using BeforeUpdateCallback = void (*)(void* context);

        CanFwUpdate(uint8_t node_id = 1);
        // Call frequently after RX/application TX; feeds the watchdog.
        void poll(bool idle = true);   // false drops a due heartbeat
        bool handleMessage(const twai_message_t& msg);
        bool confirmFirmware();  // CONFIRM handler; applications leave validation to the host
        bool enableHeartbeat(uint16_t nodeType, uint32_t revision, bool dirty = false);
        // Reads boot-time OTA state on first use; call poll() to service deadlines.
        State state();
        // Optional synchronous hook before Update.begin(), including BEGIN retries.
        // Keep it short: make application outputs safe before flash can block.
        void setBeforeUpdateCallback(BeforeUpdateCallback callback, void* context = nullptr);

    private:

        using Command = CanFwUpdateProtocol::Command;
        using ResultCode = CanFwUpdateProtocol::ResultCode;

        static constexpr uint16_t kBlockBytes = CanFwUpdateProtocol::BLOCK_SIZE;
        // Exceeds the uploader's default block retry budget (5 attempts, 3 seconds each).
        static constexpr uint32_t kSessionTimeoutMs = 30000;

        struct StatusData {
            State state = State::READY;   // Current firmware update state
            bool initialized = false;     // Whether boot-time OTA state has been checked
            bool blockReceiving = false;  // Whether a data block is being received
            uint32_t expected = 0;        // Total firmware image size, in bytes
            uint32_t committed = 0;       // Firmware bytes successfully written to flash
            uint32_t crc = 0xFFFFFFFFU;   // Running firmware CRC-32 accumulator (needs to match CRC sent by update client)
            uint16_t blockLen = 0;        // Expected length of the current data block, in bytes (max is 224 bytes)
            uint16_t blockUsed = 0;       // Bytes collected in the current data block
            uint8_t  nextSeq = 0;         // Expected sequence number of the next CAN data frame
            uint32_t lastActivityMs = 0;  // Time of the last accepted transfer activity
            uint32_t rebootAtMs = 0;      // Scheduled reboot time after a successful update
        };

        StatusData status_;                    // Runtime status for this updater instance
        uint8_t node_id_;                  // CAN node identifier
        uint8_t block_[kBlockBytes] = {};  // Temporary storage for one firmware data block
        BeforeUpdateCallback beforeUpdate_ = nullptr;
        void* beforeUpdateContext_ = nullptr;

        struct HeartbeatData {
            bool enabled = false;
            uint16_t nodeType = 0;
            uint32_t revision = 0;
            uint32_t lastMs = 0;
            uint8_t flags = 0;
            uint8_t counter = 0;
        } heartbeat_;

        void initializeState();
        void checkConfirmationDeadline();
        void publish_ping();
        void publishHeartbeat(bool idle);

        void process_command(const twai_message_t& m);
        void process_data(   const twai_message_t& m);
        void publish_status(Command cmd, ResultCode result);
        void publish_confirmation(ResultCode result);
        bool beginUpdate(uint32_t imageSize);
        void abortUpdate();
        static uint32_t read32(const uint8_t *p);
        static uint16_t read16(const uint8_t *p);
};
