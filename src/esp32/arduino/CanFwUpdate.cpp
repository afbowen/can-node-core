#include "CanFwUpdate.h"
#include <Update.h>
#include <esp_system.h>
#include <string.h>
#include "esp_ota_ops.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
extern "C" {
#include "../../../common/heartbeat.h"
}

// Tested ESP32 Arduino core 3.3.12 enables these settings.
// Provision once using a normal USB upload to install its matching bootloader.
// Subsequent CAN updates replace only the application.
#if !CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE
#error "CAN updates require bootloader OTA rollback support"
#endif
#if !CONFIG_ESP_TASK_WDT_INIT || !CONFIG_ESP_TASK_WDT_PANIC
#error "CAN updates require an initialized task watchdog configured to panic/reboot"
#endif

using CanFwUpdateProtocol::CMD_ID_BASE;
using CanFwUpdateProtocol::DATA_ID_BASE;
using CanFwUpdateProtocol::STATUS_ID_BASE;

namespace {
    esp_task_wdt_user_handle_t updateWatchdog = nullptr;
    uint32_t bootId = 0;

    uint64_t bootUptimeMs() {
        return uint64_t(esp_timer_get_time()) / 1000;
    }
}

// Called by Arduino before setup(), on every boot. A hang in setup() must also
// reset the device; a pending image will then be rolled back by the bootloader.
extern "C" bool verifyRollbackLater() {
    bootId = esp_random();
    ESP_ERROR_CHECK(esp_task_wdt_add_user("CAN updater poll", &updateWatchdog));
    return true;
}



////////////////
// INITIALIZE //
////////////////

CanFwUpdate::CanFwUpdate(uint8_t node_id)
    : node_id_(node_id) {}

CanFwUpdate::State CanFwUpdate::state() {
    initializeState();
    return status_.state;
}

void CanFwUpdate::setBeforeUpdateCallback(BeforeUpdateCallback callback, void* context) {
    beforeUpdate_ = callback;
    beforeUpdateContext_ = context;
}



////////////
// PUBLIC //
////////////

void CanFwUpdate::poll(bool idle) {
    initializeState();
    checkConfirmationDeadline();
    ESP_ERROR_CHECK(esp_task_wdt_reset_user(updateWatchdog));

    switch (status_.state) {
        case State::RECEIVING:
            // Abort an interrupted firmware transfer.
            if (uint32_t(millis() - status_.lastActivityMs) >= kSessionTimeoutMs)
                abortUpdate();
            break;

        case State::REBOOTING:
            if (int32_t(millis() - status_.rebootAtMs) >= 0)
                ESP.restart();
            break;

        case State::PENDING:
        case State::READY:
            break;

        case State::ROLLBACK:
            // An unexpected OTA API failure must not leave the pending image
            // running indefinitely. The bootloader also rolls back on reset.
            ESP.restart();
            break;
    }

    publishHeartbeat(idle);
}


bool CanFwUpdate::enableHeartbeat(uint16_t nodeType, uint32_t revision, bool dirty) {
    if (node_id_ < 1 || node_id_ > 31 || nodeType == 0) return false;

    heartbeat_.nodeType = nodeType;
    heartbeat_.revision = revision;
    heartbeat_.flags = dirty ? FW_HEARTBEAT_DIRTY : 0;
    heartbeat_.counter = 0;
    heartbeat_.lastMs = millis();
    heartbeat_.enabled = true;
    return true;
}


bool CanFwUpdate::handleMessage(const twai_message_t& m) {

    initializeState();
    checkConfirmationDeadline();

    if (node_id_ == 0 || node_id_ > 31 || m.extd || m.rtr || m.data_length_code > 8)
        return false;

    if (m.identifier == uint32_t(CMD_ID_BASE + node_id_)) {
        if (m.data_length_code > 0) process_command(m);
        return true;
    }

    if (m.identifier == uint32_t(DATA_ID_BASE + node_id_)) {
        if (m.data_length_code > 0) process_data(m);
        return true;
    }

    return false;
}


bool CanFwUpdate::confirmFirmware() {
    initializeState();
    checkConfirmationDeadline();

    if (status_.state != State::READY && status_.state != State::PENDING)
        return false;

    // Idempotent when the client retries a lost confirmation ACK.
    if (status_.state == State::READY) return true;

    esp_ota_img_states_t otaState;
    if (esp_ota_get_state_partition(
            esp_ota_get_running_partition(), &otaState) != ESP_OK)
        return false;

    if (otaState == ESP_OTA_IMG_PENDING_VERIFY &&
        esp_ota_mark_app_valid_cancel_rollback() != ESP_OK)
        return false;

    status_.state = State::READY;
    return true;
}



/////////////
// PRIVATE //
/////////////

void CanFwUpdate::initializeState() {
    if (status_.initialized) return;
    status_.initialized = true;

    esp_ota_img_states_t otaState;

    if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &otaState) == ESP_OK &&
                                    otaState == ESP_OTA_IMG_PENDING_VERIFY) {

        status_.state = State::PENDING;
    }
}

void CanFwUpdate::checkConfirmationDeadline() {
    // Absolute time since boot: neither CAN traffic nor PING extends it.
    if (status_.state != State::PENDING ||
        bootUptimeMs() < CanFwUpdateProtocol::CONFIRMATION_TIMEOUT_MS)
        return;

    status_.state = State::ROLLBACK;
    esp_ota_mark_app_invalid_rollback_and_reboot();
    ESP.restart();  // Fallback if the OTA function returns an error.
}

void CanFwUpdate::publish_ping() {
    twai_message_t m = {};
    m.identifier = STATUS_ID_BASE + node_id_;
    m.data_length_code = 8;
    m.data[0] = static_cast<uint8_t>(Command::PING);
    m.data[1] = status_.state == State::PENDING ? 1 : 0;
    for (int i = 0; i < 4; ++i)
        m.data[2 + i] = uint8_t(bootId >> (8 * i));
    // Saturate so a long-running original image doesn't wrap its uptime.
    const uint64_t seconds = bootUptimeMs() / 1000;
    const uint16_t uptime = seconds > UINT16_MAX ? UINT16_MAX : uint16_t(seconds);
    m.data[6] = uint8_t(uptime);
    m.data[7] = uint8_t(uptime >> 8);
    // Replies are best effort; host retries must not stall application work.
    twai_transmit(&m, 0);
}


// Command Handler //

void CanFwUpdate::process_command(const twai_message_t& m) {
    const uint8_t* d = m.data;
    const Command cmd = static_cast<Command>(d[0]);
    const State curr_state = status_.state;
    State next_state = curr_state;

    // PING reports boot identity in all states without changing a transfer.
    if (cmd == Command::PING) {
        if (m.data_length_code == 1) publish_ping();
        return;
    }

    if (cmd == Command::CONFIRM) {
        if (m.data_length_code != 5) return;
        ResultCode result = ResultCode::BAD_STATE;
        if (read32(d + 1) == bootId &&
            (curr_state == State::PENDING || curr_state == State::READY))
            result = confirmFirmware() ? ResultCode::OK : ResultCode::FLASH_ERROR;
        publish_confirmation(result);
        return;
    }

    switch (curr_state) {
        case State::READY:
            switch (cmd) {
                case Command::BEGIN:
                    if (m.data_length_code != 5) break;
                    if (beginUpdate(read32(d + 1))) {
                        next_state = State::RECEIVING;
                        publish_status(cmd, ResultCode::OK);
                    } else {
                        abortUpdate();
                        publish_status(cmd, ResultCode::FLASH_ERROR);
                    }
                    break;

                case Command::ABORT:
                    // Idempotent: a host can abort even without an active transfer.
                    if (m.data_length_code == 1)
                        publish_status(cmd, ResultCode::OK);
                    break;

                case Command::BLOCK:
                case Command::END:
                    publish_status(cmd, ResultCode::BAD_STATE);
                    break;

                default:
                    break;
            }
            break;

        case State::RECEIVING:
            switch (cmd) {
                case Command::BEGIN:
                    if (m.data_length_code != 5) break;
                    // Re-start an interrupted session, preserving host retry behavior.
                    abortUpdate();
                    next_state = State::READY;
                    if (beginUpdate(read32(d + 1))) {
                        next_state = State::RECEIVING;
                        publish_status(cmd, ResultCode::OK);
                    } else {
                        abortUpdate();
                        publish_status(cmd, ResultCode::FLASH_ERROR);
                    }
                    break;

                case Command::BLOCK: {
                    if (m.data_length_code != 7) break;
                    const uint32_t offset = read32(d + 1);
                    const uint16_t len = read16(d + 5);

                    if (offset != status_.committed) {
                        publish_status(cmd, ResultCode::BAD_OFFSET);
                        break;
                    }
                    if (!len || len > kBlockBytes || len > status_.expected - status_.committed) {
                        publish_status(cmd, ResultCode::BAD_STATE);
                        break;
                    }

                    status_.blockLen = len;
                    status_.blockUsed = 0;
                    status_.nextSeq = 0;
                    status_.blockReceiving = true;
                    status_.lastActivityMs = millis();
                    publish_status(cmd, ResultCode::OK);
                    break;
                }

                case Command::END:
                    if (m.data_length_code != 5) break;
                    if (status_.blockReceiving || status_.committed != status_.expected) {
                        publish_status(cmd, ResultCode::BAD_STATE);
                        break;
                    }
                    if ((status_.crc ^ 0xFFFFFFFFU) != read32(d + 1)) {
                        publish_status(cmd, ResultCode::CRC_ERROR);
                        abortUpdate();
                        next_state = State::READY;
                        break;
                    }
                    if (!Update.end()) {
                        publish_status(cmd, ResultCode::FLASH_ERROR);
                        abortUpdate();
                        next_state = State::READY;
                        break;
                    }

                    publish_status(cmd, ResultCode::OK);
                    status_.rebootAtMs = millis() + 1000;
                    next_state = State::REBOOTING;
                    break;

                case Command::ABORT:
                    if (m.data_length_code != 1) break;
                    abortUpdate();
                    next_state = State::READY;
                    publish_status(cmd, ResultCode::OK);
                    break;

                default:
                    break;
            }
            break;

        case State::PENDING:
            // The new image must be confirmed before accepting another update.
            switch (cmd) {
                case Command::BEGIN:
                case Command::BLOCK:
                case Command::END:
                case Command::ABORT:
                    publish_status(cmd, ResultCode::BAD_STATE);
                    break;
                default:
                    break;
            }
            break;

        case State::REBOOTING:
        case State::ROLLBACK:
            // Don't start another operation while transitioning to another image.
            switch (cmd) {
                case Command::BEGIN:
                case Command::BLOCK:
                case Command::END:
                case Command::ABORT:
                    publish_status(cmd, ResultCode::BAD_STATE);
                    break;
                default:
                    break;
            }
            break;
    }

    status_.state = next_state;
}


// DATA HANDLER //

void CanFwUpdate::process_data(const twai_message_t& m) {

    const Command cmd = Command::DATA;

    if (status_.state != State::RECEIVING || !status_.blockReceiving ||
        m.data_length_code < 2) return;

    if (m.data[0] != status_.nextSeq) {
        status_.blockReceiving = false;
        publish_status(cmd, ResultCode::BAD_SEQUENCE);
        return;
    }

    const size_t remaining = status_.blockLen - status_.blockUsed;
    const size_t len = (remaining < 7) ? remaining : 7;

    // Exactly 7 bytes per non-final frame, exactly remaining bytes on final frame.
    if (m.data_length_code != 1 + len) {
        status_.blockReceiving = false;
        publish_status(cmd, ResultCode::BAD_SEQUENCE);
        return;
    }
    memcpy(block_ + status_.blockUsed, m.data + 1, len);
    status_.blockUsed += len;
    ++status_.nextSeq;
    status_.lastActivityMs = millis();
    if (status_.blockUsed != status_.blockLen) return;
    status_.blockReceiving = false;
    size_t written = Update.write(block_, status_.blockLen);
    if (written != status_.blockLen) {
        publish_status(cmd, ResultCode::FLASH_ERROR);
        abortUpdate();
        return;
    }

    // Compute CRC-32/ISO-HDLC
    for (size_t i = 0; i < status_.blockLen; ++i) {
        status_.crc ^= block_[i];
        for (int j = 0; j < 8; ++j)
            status_.crc = (status_.crc >> 1) ^ ((status_.crc & 1U) ? 0xEDB88320U : 0U);
    }
    status_.committed += status_.blockLen;
    publish_status(cmd, ResultCode::OK);
}


// HELPERS //

void CanFwUpdate::publishHeartbeat(bool idle) {
    if (!heartbeat_.enabled || !fw_heartbeat_due(&heartbeat_.lastMs, millis())) return;
    if (!idle || (status_.state != State::READY && status_.state != State::PENDING)) return;

    // Drop this interval if application traffic is queued or still transmitting.
    twai_status_info_t bus;
    if (twai_get_status_info(&bus) != ESP_OK || bus.state != TWAI_STATE_RUNNING ||
        bus.msgs_to_tx != 0 || bus.msgs_to_rx != 0) return;

    twai_message_t msg = {};
    msg.identifier = FW_HEARTBEAT_ID_BASE + node_id_;
    msg.data_length_code = 8;
    uint8_t flags = heartbeat_.flags;
    if (status_.state == State::PENDING) flags |= FW_HEARTBEAT_PENDING;
    fw_heartbeat_encode(msg.data, heartbeat_.nodeType, heartbeat_.revision,
                        flags, heartbeat_.counter);
    if (twai_transmit(&msg, 0) == ESP_OK) ++heartbeat_.counter;
}


bool CanFwUpdate::beginUpdate(uint32_t imageSize) {
    status_.expected = imageSize;
    status_.committed = 0;
    status_.crc = 0xFFFFFFFFU;
    status_.blockLen = 0;
    status_.blockUsed = 0;
    status_.nextSeq = 0;
    status_.blockReceiving = false;

    if (!status_.expected) return false;
    if (beforeUpdate_) beforeUpdate_(beforeUpdateContext_);
    if (!Update.begin(status_.expected, U_FLASH)) return false;

    status_.lastActivityMs = millis();
    return true;
}


void CanFwUpdate::abortUpdate() {
    if (status_.state == State::RECEIVING)
        Update.abort();

    status_.state = State::READY;
    status_.blockReceiving = false;
    status_.expected = 0;
    status_.committed = 0;
    status_.blockLen = 0;
    status_.blockUsed = 0;
    status_.nextSeq = 0;
    status_.lastActivityMs = 0;
    status_.crc = 0xFFFFFFFFU;
}

void CanFwUpdate::publish_status(Command cmd, ResultCode result) {
    twai_message_t m = {};
    m.identifier = STATUS_ID_BASE + node_id_;
    m.data_length_code = 6;
    m.data[0] = static_cast<uint8_t>(cmd);
    m.data[1] = static_cast<uint8_t>(result);
    for (int i = 0; i < 4; ++i) {
        m.data[2 + i] = uint8_t(status_.committed >> (8 * i));
    }
    twai_transmit(&m, 0);
}

void CanFwUpdate::publish_confirmation(ResultCode result) {
    twai_message_t m = {};
    m.identifier = STATUS_ID_BASE + node_id_;
    m.data_length_code = 6;
    m.data[0] = static_cast<uint8_t>(Command::CONFIRM);
    m.data[1] = static_cast<uint8_t>(result);
    for (int i = 0; i < 4; ++i)
        m.data[2 + i] = uint8_t(bootId >> (8 * i));
    twai_transmit(&m, 0);
}



/////////////
// HELPERS //
/////////////

uint16_t CanFwUpdate::read16(const uint8_t *p) {
    return uint16_t(p[0]) |
          (uint16_t(p[1]) << 8);
}


uint32_t CanFwUpdate::read32(const uint8_t *p) {
    return uint32_t(p[0])        |
          (uint32_t(p[1]) << 8)  |
          (uint32_t(p[2]) << 16) |
          (uint32_t(p[3]) << 24);
}
