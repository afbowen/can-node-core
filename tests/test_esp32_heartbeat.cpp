#include "CanFwUpdate.h"
#include <cassert>
#include <initializer_list>

extern "C" bool verifyRollbackLater();

static void reset() {
    Fake::now = 0;
    Fake::otaState = ESP_OTA_IMG_VALID;
    Fake::validationFails = false;
    Fake::replies.clear();
    Fake::bus = {};
    Fake::statusResult = Fake::transmitResult = ESP_OK;
    Fake::transmitCalls = 0;
    Update = {};
    assert(verifyRollbackLater());
}

static void command(CanFwUpdate& updater, std::initializer_list<uint8_t> bytes,
                    bool data = false) {
    twai_message_t msg;
    msg.identifier = data ? 0x641 : 0x601;
    msg.data_length_code = bytes.size();
    size_t i = 0;
    for (uint8_t value : bytes) msg.data[i++] = value;
    assert(updater.handleMessage(msg));
}

int main() {
    reset();
    {
        CanFwUpdate disabled;
        Fake::now = 5000;
        disabled.poll();
        assert(Fake::replies.empty());
        CanFwUpdate invalidNode(0), invalidHighNode(32);
        assert(!invalidNode.enableHeartbeat(1, 0));
        assert(!invalidHighNode.enableHeartbeat(1, 0));
        assert(!disabled.enableHeartbeat(0, 0));
    }

    reset();
    {
        CanFwUpdate updater(31);
        assert(updater.enableHeartbeat(0x1234, 0x89abcdef, true));
        Fake::now = 999; updater.poll();
        assert(Fake::replies.empty());
        Fake::now = 1000; updater.poll();
        assert(Fake::replies.size() == 1);
        const auto& msg = Fake::replies.back();
        assert(msg.identifier == 0x6df && msg.data_length_code == 8 && !msg.extd && !msg.rtr);
        const uint8_t expected[] = {0x34, 0x12, 0xef, 0xcd, 0xab, 0x89, 1, 0};
        assert(memcmp(msg.data, expected, 8) == 0);
        assert(Fake::transmitTimeout == 0);
        Fake::now = 2000; updater.poll();
        assert(Fake::replies.back().data[7] == 1);
    }

    reset();
    {
        Fake::otaState = ESP_OTA_IMG_PENDING_VERIFY;
        CanFwUpdate updater;
        updater.enableHeartbeat(1, 123, true);
        Fake::now = 1000; updater.poll();
        assert(Fake::replies.back().data[6] == 5); // Dirty and pending; recovery clear.
        Fake::validationFails = true;
        assert(!updater.confirmFirmware());
        Fake::now = 2000; updater.poll();
        assert(Fake::replies.back().data[6] == 5);
        Fake::validationFails = false;
        assert(updater.confirmFirmware());
        Fake::now = 3000; updater.poll();
        assert(Fake::replies.back().data[6] == 1);
    }

    reset();
    {
        CanFwUpdate updater;
        updater.enableHeartbeat(1, 123);
        Fake::now = 1000; updater.poll(false);
        Fake::now = 1001; updater.poll();
        assert(Fake::transmitCalls == 0); // Busy interval dropped, no catch-up.
        Fake::bus.msgs_to_tx = 1;
        Fake::now = 2000; updater.poll();
        Fake::bus.msgs_to_tx = 0;
        Fake::bus.msgs_to_rx = 1;
        Fake::now = 3000; updater.poll();
        Fake::bus.msgs_to_rx = 0;
        Fake::bus.state = TWAI_STATE_BUS_OFF;
        Fake::now = 4000; updater.poll();
        Fake::bus.state = TWAI_STATE_RUNNING;
        Fake::statusResult = -1;
        Fake::now = 5000; updater.poll();
        assert(Fake::transmitCalls == 0);
        Fake::statusResult = ESP_OK;
        Fake::transmitResult = -1;
        Fake::now = 6000; updater.poll();
        assert(Fake::transmitCalls == 1 && Fake::replies.empty());
        Fake::transmitResult = ESP_OK;
        Fake::now = 7000; updater.poll();
        assert(Fake::replies.back().data[7] == 0); // Failed send did not advance counter.
        Fake::now = 20000; updater.poll();
        updater.poll();
        assert(Fake::replies.size() == 2); // One frame after a long pause.
        for (unsigned i = 0; i < 255; ++i) {
            Fake::now += 1000; updater.poll();
        }
        assert(Fake::replies.back().data[7] == 0); // 8-bit counter wrapped.
    }

    reset();
    {
        CanFwUpdate updater;
        updater.enableHeartbeat(1, 123);
        command(updater, {0x81, 1, 0, 0, 0});
        assert(Fake::replies.back().data[1] == 0);
        Fake::replies.clear();
        Fake::now = 1000; updater.poll();
        assert(Fake::replies.empty()); // No heartbeat during an active transfer.
        command(updater, {0x85});
        Fake::replies.clear();
        Fake::now = 1001; updater.poll();
        assert(Fake::replies.empty());
        Fake::now = 2000; updater.poll();
        assert(Fake::replies.back().identifier == 0x6c1);
    }

    reset();
    {
        CanFwUpdate updater;
        updater.enableHeartbeat(1, 123);
        Fake::now = 100;
        command(updater, {0x81, 1, 0, 0, 0});
        command(updater, {0x82, 0, 0, 0, 0, 1, 0});
        command(updater, {0, 'x'}, true);
        command(updater, {0x84, 0x83, 0x16, 0xdc, 0x8c}); // CRC-32 of "x".
        assert(Fake::replies.back().data[1] == 0);
        Fake::replies.clear();
        Fake::now = 1000; updater.poll();
        assert(Fake::replies.empty()); // No heartbeat while waiting to reboot.
        bool rebooted = false;
        try { Fake::now = 1100; updater.poll(); }
        catch (const Reboot&) { rebooted = true; }
        assert(rebooted);
    }

    reset();
    {
        CanFwUpdate updater;
        Fake::now = 0xffffff00U;
        updater.enableHeartbeat(1, 123);
        Fake::now += 999; updater.poll();
        assert(Fake::replies.empty());
        ++Fake::now; updater.poll();
        assert(Fake::replies.size() == 1);
    }
}
