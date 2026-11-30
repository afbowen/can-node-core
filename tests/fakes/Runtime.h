#pragma once

// Minimal ESP32 surface for executing the real update handler on the host.
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <vector>

#define CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE 1
#define CONFIG_ESP_TASK_WDT_INIT 1
#define CONFIG_ESP_TASK_WDT_PANIC 1
#define pdMS_TO_TICKS(ms) (ms)
#define ESP_ERROR_CHECK(call) do { if ((call) != ESP_OK) throw std::runtime_error("ESP call failed"); } while (0)

using esp_err_t = int;
constexpr esp_err_t ESP_OK = 0;
constexpr int U_FLASH = 0;
struct twai_message_t {
    uint32_t identifier = 0;
    bool extd = false;
    bool rtr = false;
    uint8_t data_length_code = 0;
    uint8_t data[8] = {};
};
enum twai_state_t { TWAI_STATE_STOPPED, TWAI_STATE_RUNNING, TWAI_STATE_BUS_OFF };
struct twai_status_info_t {
    twai_state_t state = TWAI_STATE_RUNNING;
    uint32_t msgs_to_tx = 0, msgs_to_rx = 0;
};

enum esp_ota_img_states_t { ESP_OTA_IMG_UNDEFINED, ESP_OTA_IMG_PENDING_VERIFY, ESP_OTA_IMG_VALID };
struct esp_partition_t {};
using esp_task_wdt_user_handle_t = void*;
struct Reboot {};

namespace Fake {
    inline uint64_t now = 0;
    inline uint32_t identity = 0x12345678;
    inline esp_ota_img_states_t otaState = ESP_OTA_IMG_PENDING_VERIFY;
    inline int validations = 0, rollbacks = 0, watchdogAdds = 0, watchdogFeeds = 0;
    inline bool validationFails = false, rollbackFails = false;
    inline std::vector<twai_message_t> replies;
    inline twai_status_info_t bus;
    inline esp_err_t transmitResult = ESP_OK, statusResult = ESP_OK;
    inline int transmitCalls = 0, transmitTimeout = -1;
}

inline uint32_t millis() { return uint32_t(Fake::now); }
inline int64_t esp_timer_get_time() { return Fake::now * 1000; }
inline uint32_t esp_random() { return Fake::identity; }
inline esp_err_t twai_get_status_info(twai_status_info_t* status) {
    *status = Fake::bus;
    return Fake::statusResult;
}
inline esp_err_t twai_transmit(const twai_message_t* m, int timeout) {
    ++Fake::transmitCalls;
    Fake::transmitTimeout = timeout;
    if (Fake::transmitResult != ESP_OK) return Fake::transmitResult;
    Fake::replies.push_back(*m);
    return ESP_OK;
}
inline esp_err_t esp_task_wdt_add_user(const char*, esp_task_wdt_user_handle_t* handle) {
    *handle = reinterpret_cast<void*>(1);
    ++Fake::watchdogAdds;
    return ESP_OK;
}
inline esp_err_t esp_task_wdt_reset_user(esp_task_wdt_user_handle_t handle) {
    if (!handle) return -1;
    ++Fake::watchdogFeeds;
    return ESP_OK;
}
inline const esp_partition_t* esp_ota_get_running_partition() {
    static esp_partition_t partition;
    return &partition;
}
inline esp_err_t esp_ota_get_state_partition(const esp_partition_t*, esp_ota_img_states_t* state) {
    *state = Fake::otaState;
    return ESP_OK;
}
inline esp_err_t esp_ota_mark_app_valid_cancel_rollback() {
    ++Fake::validations;
    if (Fake::validationFails) return -1;
    Fake::otaState = ESP_OTA_IMG_VALID;
    return ESP_OK;
}
inline esp_err_t esp_ota_mark_app_invalid_rollback_and_reboot() {
    ++Fake::rollbacks;
    if (Fake::rollbackFails) return -1;
    throw Reboot{};
}
struct FakeESP {
    void restart() { throw Reboot{}; }
};
inline FakeESP ESP;
struct FakeSerial {
    template<typename... Args> void printf(const char*, Args...) {}
};
inline FakeSerial Serial;

struct FakeUpdate {
    bool active = false;
    bool ended = false;
    bool beginFails = false, writeFails = false, endFails = false;
    int aborts = 0, begins = 0, writes = 0;
    void (*beforeFlash)() = nullptr;
    std::vector<uint8_t> image;
    bool begin(uint32_t, int) {
        if (beforeFlash) beforeFlash();
        ++begins;
        active = !beginFails;
        image.clear();
        return active;
    }
    size_t write(uint8_t* data, size_t count) {
        if (beforeFlash) beforeFlash();
        ++writes;
        if (writeFails) return 0;
        image.insert(image.end(), data, data + count);
        return count;
    }
    bool end() {
        if (beforeFlash) beforeFlash();
        if (endFails) return false;
        ended = true;
        active = false;
        return true;
    }
    void abort() { active = false; ++aborts; }
};
inline FakeUpdate Update;
