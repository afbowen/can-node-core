// Execute the production handler with fake flash/OTA/CAN/watchdog functions.
#include "CanFwUpdate.h"
#include <cassert>
#include <initializer_list>
#include <iostream>
#include <string>

using namespace CanFwUpdateProtocol;
extern "C" bool verifyRollbackLater();

static twai_message_t frame(Command cmd, std::initializer_list<uint8_t> payload = {}) {
    twai_message_t m = {};
    m.identifier = CMD_ID_BASE + 1;
    m.data_length_code = uint8_t(payload.size() + 1);
    m.data[0] = static_cast<uint8_t>(cmd);
    int i = 1;
    for (auto byte : payload) m.data[i++] = byte;
    return m;
}

static twai_message_t confirm(uint32_t id = Fake::identity) {
    return frame(Command::CONFIRM, {uint8_t(id), uint8_t(id >> 8), uint8_t(id >> 16), uint8_t(id >> 24)});
}

static uint32_t value(const twai_message_t& m) {
    return uint32_t(m.data[2]) | uint32_t(m.data[3]) << 8 |
           uint32_t(m.data[4]) << 16 | uint32_t(m.data[5]) << 24;
}

static void expectResult(Command cmd, ResultCode result, uint32_t expected) {
    const auto& m = Fake::replies.back();
    assert(m.data_length_code == 6);
    assert(m.data[0] == static_cast<uint8_t>(cmd));
    assert(m.data[1] == static_cast<uint8_t>(result));
    assert(value(m) == expected);
    assert(Fake::transmitTimeout == 0);
}

template<typename Callback>
static void expectReboot(Callback callback) {
    bool rebooted = false;
    try { callback(); } catch (const Reboot&) { rebooted = true; }
    assert(rebooted);
}

static void testPendingAndConfirmation() {
    CanFwUpdate updater;
    Fake::now = 2500;
    updater.handleMessage(frame(Command::PING));
    auto m = Fake::replies.back();
    assert(m.data_length_code == 8 && m.data[1] == 1);
    assert(value(m) == Fake::identity);
    assert(m.data[6] == 2 && m.data[7] == 0);
    updater.handleMessage(confirm(0));
    expectResult(Command::CONFIRM, ResultCode::BAD_STATE, Fake::identity);
    assert(Fake::validations == 0);
    updater.handleMessage(confirm());
    expectResult(Command::CONFIRM, ResultCode::OK, Fake::identity);
    assert(Fake::validations == 1);
    updater.handleMessage(confirm());  // Lost confirmation ACK: safe to retry.
    assert(Fake::validations == 1);
    updater.handleMessage(frame(Command::PING));
    assert(Fake::replies.back().data[1] == 0);
    Fake::now = 120001;
    updater.poll();  // Confirmed images must not roll back.
    assert(Fake::rollbacks == 0);
}

static void testDeadline(bool viaConfirm, bool rollbackFails) {
    CanFwUpdate updater;
    Fake::rollbackFails = rollbackFails;
    Fake::now = 119000;  // Delayed first poll does not move the absolute deadline.
    updater.handleMessage(frame(Command::PING));
    updater.poll();
    Fake::now = 119999;
    updater.handleMessage(frame(Command::PING));
    assert(Fake::rollbacks == 0);
    Fake::now = 120000;
    expectReboot([&] {
        if (viaConfirm) updater.handleMessage(confirm());
        else updater.poll();
    });
    assert(Fake::rollbacks == 1);
    assert(Fake::validations == 0);
    assert(updater.state() == CanFwUpdate::State::ROLLBACK);
}

static void testPendingRejectsTransfer() {
    CanFwUpdate updater;
    updater.handleMessage(frame(Command::BEGIN, {3, 0, 0, 0}));
    expectResult(Command::BEGIN, ResultCode::BAD_STATE, 0);
    assert(!Update.active);
    updater.handleMessage(frame(Command::CONFIRM)); // Wrong length: no confirmation.
    assert(Fake::validations == 0);
    Fake::validationFails = true;
    updater.handleMessage(confirm());
    expectResult(Command::CONFIRM, ResultCode::FLASH_ERROR, Fake::identity);
    Fake::now = 120000;
    expectReboot([&] { updater.poll(); });
}

static void testTransfer(const std::string& mode) {
    Fake::otaState = ESP_OTA_IMG_VALID;
    CanFwUpdate updater;
    updater.handleMessage(frame(Command::BEGIN, {3, 0, 0, 0}));
    expectResult(Command::BEGIN, ResultCode::OK, 0);
    updater.handleMessage(frame(Command::BLOCK, {0, 0, 0, 0, 3, 0}));
    expectResult(Command::BLOCK, ResultCode::OK, 0);
    if (mode == "interrupted") {
        Fake::now = 30000;
        updater.poll();
        assert(Update.aborts == 1 && !Update.active);
        return;
    }
    auto data = frame(Command::DATA, {0, 'a', 'b', 'c'});
    data.identifier = DATA_ID_BASE + 1;
    data.data_length_code = 4;
    data.data[0] = mode == "sequence" ? 1 : 0;
    data.data[1] = 'a'; data.data[2] = 'b'; data.data[3] = 'c';
    updater.handleMessage(data);
    if (mode == "sequence") {
        expectResult(Command::DATA, ResultCode::BAD_SEQUENCE, 0);
        assert(Update.image.empty());
        return;
    }
    expectResult(Command::DATA, ResultCode::OK, 3);
    assert((Update.image == std::vector<uint8_t>{'a', 'b', 'c'}));
    if (mode == "lost_ack") {
        Fake::now = 3000; // The client retries before the target's idle deadline.
        updater.poll();
        updater.handleMessage(frame(Command::BLOCK, {0, 0, 0, 0, 3, 0}));
        expectResult(Command::BLOCK, ResultCode::BAD_OFFSET, 3);
        assert(Update.image.size() == 3);
    }
    // CRC32 of "abc": 0x352441c2. Check the legacy END payload is unchanged.
    updater.handleMessage(frame(Command::END, {uint8_t(mode == "crc" ? 0 : 0xc2), 0x41, 0x24, 0x35}));
    if (mode == "crc") {
        expectResult(Command::END, ResultCode::CRC_ERROR, 3);
        assert(Update.aborts == 1);
    } else {
        expectResult(Command::END, ResultCode::OK, 3);
        assert(Update.ended);
        Fake::now += 1000;
        expectReboot([&] { updater.poll(); });
    }
}

struct OutputProbe {
    bool safe = false;
    int calls = 0;
};
static OutputProbe outputs;

static void prepareOutputs(void* context) {
    assert(context == &outputs);
    // This must run before begin(), including failed/retried BEGIN attempts.
    assert(outputs.calls == Update.begins);
    ++outputs.calls;
    outputs.safe = true;
}

static void requireSafeOutputs() { assert(outputs.safe); }

static void testLifecycle(const std::string& mode) {
    CanFwUpdate updater;
    updater.setBeforeUpdateCallback(prepareOutputs, &outputs);
    assert(updater.state() == CanFwUpdate::State::PENDING);
    assert(Fake::validations == 0 && outputs.calls == 0);
    updater.handleMessage(confirm());
    assert(updater.state() == CanFwUpdate::State::READY);
    updater.handleMessage(frame(Command::BEGIN));  // Malformed length.
    updater.handleMessage(frame(Command::BEGIN, {0, 0, 0, 0}));
    auto other = frame(Command::BEGIN, {3, 0, 0, 0});
    other.extd = true;
    assert(!updater.handleMessage(other));
    other.extd = false;
    other.rtr = true;
    assert(!updater.handleMessage(other));
    assert(outputs.calls == 0 && Update.begins == 0);

    Update.beforeFlash = requireSafeOutputs;
    Update.beginFails = mode == "begin_failure";
    updater.handleMessage(frame(Command::BEGIN, {3, 0, 0, 0}));
    assert(outputs.calls == 1 && outputs.safe);
    if (Update.beginFails) {
        assert(updater.state() == CanFwUpdate::State::READY && !Update.active);
        expectResult(Command::BEGIN, ResultCode::FLASH_ERROR, 0);
        return;
    }
    assert(updater.state() == CanFwUpdate::State::RECEIVING);
    if (mode == "lifecycle_timeout") {
        Fake::now = 30000;
        updater.poll();
        assert(updater.state() == CanFwUpdate::State::READY && !Update.active);
        assert(outputs.safe);  // Only the application decides when to re-enable outputs.
        return;
    }
    if (mode == "lifecycle_abort") {
        updater.handleMessage(frame(Command::ABORT));
        assert(updater.state() == CanFwUpdate::State::READY && !Update.active);
        assert(outputs.safe);
        updater.setBeforeUpdateCallback(nullptr);
        Update.beforeFlash = nullptr;
        updater.handleMessage(frame(Command::BEGIN, {3, 0, 0, 0}));
        assert(outputs.calls == 1);  // Callback can be removed.
        return;
    }
    updater.handleMessage(frame(Command::BEGIN, {3, 0, 0, 0}));
    assert(outputs.calls == 2 && Update.aborts == 1);
    updater.handleMessage(frame(Command::BLOCK, {0, 0, 0, 0, 3, 0}));
    auto data = frame(Command::DATA, {'a', 'b', 'c'});
    data.identifier = DATA_ID_BASE + 1;
    data.data[0] = 0;
    Update.writeFails = mode == "write_failure";
    updater.handleMessage(data);
    if (Update.writeFails) {
        assert(updater.state() == CanFwUpdate::State::READY && !Update.active);
        expectResult(Command::DATA, ResultCode::FLASH_ERROR, 0);
        return;
    }
    Update.endFails = mode == "end_failure";
    updater.handleMessage(frame(Command::END, {0xc2, 0x41, 0x24, 0x35}));
    if (Update.endFails) {
        assert(updater.state() == CanFwUpdate::State::READY && !Update.active);
        expectResult(Command::END, ResultCode::FLASH_ERROR, 3);
    } else {
        assert(updater.state() == CanFwUpdate::State::REBOOTING && outputs.safe);
        Fake::now = 1000;
        expectReboot([&] { updater.poll(); });
    }
}

static void testBusyReplies() {
    CanFwUpdate updater;
    Fake::transmitResult = -1;  // Full/unavailable TX queue: every reply is dropped.
    updater.handleMessage(frame(Command::PING));
    assert(Fake::transmitTimeout == 0);
    updater.handleMessage(confirm());
    assert(Fake::transmitTimeout == 0);
    assert(updater.state() == CanFwUpdate::State::READY && Fake::validations == 1);
    updater.handleMessage(confirm());
    assert(Fake::validations == 1);  // Lost CONFIRM ACK stays idempotent.
    updater.handleMessage(frame(Command::BEGIN, {3, 0, 0, 0}));
    assert(Fake::transmitTimeout == 0);
    updater.handleMessage(frame(Command::BLOCK, {0, 0, 0, 0, 3, 0}));
    assert(Fake::transmitTimeout == 0);
    auto data = frame(Command::DATA, {'a', 'b', 'c'});
    data.identifier = DATA_ID_BASE + 1;
    data.data[0] = 0;
    updater.handleMessage(data);
    assert(Fake::transmitTimeout == 0 && Fake::replies.empty());
    Fake::transmitResult = ESP_OK;
    updater.handleMessage(frame(Command::BLOCK, {0, 0, 0, 0, 3, 0}));
    expectResult(Command::BLOCK, ResultCode::BAD_OFFSET, 3);
    assert(Update.image.size() == 3);  // Host can recover a lost DATA ACK.
    Fake::transmitResult = -1;
    updater.handleMessage(frame(Command::END, {0xc2, 0x41, 0x24, 0x35}));
    assert(Fake::transmitTimeout == 0);
    assert(updater.state() == CanFwUpdate::State::REBOOTING);
}

int main(int argc, char** argv) {
    assert(argc == 2);
    assert(verifyRollbackLater());
    assert(Fake::watchdogAdds == 1); // Armed before setup or the first poll.
    const std::string mode = argv[1];
    if (mode == "confirm") testPendingAndConfirmation();
    else if (mode == "deadline") testDeadline(false, false);
    else if (mode == "late_confirm") testDeadline(true, false);
    else if (mode == "rollback_error") testDeadline(false, true);
    else if (mode == "pending") testPendingRejectsTransfer();
    else if (mode == "busy_replies") testBusyReplies();
    else if (mode == "lifecycle" || mode == "lifecycle_timeout" || mode == "lifecycle_abort" ||
             mode == "begin_failure" || mode == "write_failure" || mode == "end_failure")
        testLifecycle(mode);
    else if (mode == "watchdog") {
        CanFwUpdate updater;
        updater.poll(); updater.poll();
        assert(Fake::watchdogFeeds == 2);
        updater.handleMessage(frame(Command::PING));
        assert(Fake::watchdogFeeds == 2); // CAN traffic alone cannot mask a hung loop.
    } else testTransfer(mode);
    std::cout << mode << " passed\n";
}
