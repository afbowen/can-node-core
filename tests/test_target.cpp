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
    else if (mode == "watchdog") {
        CanFwUpdate updater;
        updater.poll(); updater.poll();
        assert(Fake::watchdogFeeds == 2);
        updater.handleMessage(frame(Command::PING));
        assert(Fake::watchdogFeeds == 2); // CAN traffic alone cannot mask a hung loop.
    } else testTransfer(mode);
    std::cout << mode << " passed\n";
}
