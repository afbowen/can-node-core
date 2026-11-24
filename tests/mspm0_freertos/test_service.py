"""Application service + unchanged updater/backend/boot policy in the flash model."""
import contextlib
import ctypes as C
import io
import json
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(os.environ.get('MSPM0_FREERTOS_BUILD_DIR', ROOT / 'examples/Mspm0FreeRTOS/build'))
sys.path.insert(0, str(ROOT / 'host'))
import flash

LIB = C.CDLL(str(BUILD / 'libservice_test.so'))
BYTE, U32 = C.c_uint8, C.c_uint32
NONE = 0xffffffff
APP = (BUILD / 'app.bin').read_bytes()


class State(C.Structure):
    _fields_ = [('generation', U32), ('boot_id', U32), ('size', U32 * 2),
                ('crc', U32 * 2), ('valid_mask', U32), ('confirmed', U32),
                ('previous', U32), ('candidate', U32), ('phase', U32),
                ('attempts', U32 * 2), ('reserved', U32)]


class Handoff(C.Structure):
    _fields_ = [(name, U32) for name in ('magic', 'boot_id', 'inverse_id', 'slot', 'stage')]


class Frame(C.Structure):
    _fields_ = [('id', C.c_uint16), ('length', BYTE), ('data', BYTE * 8)]


for name in ('save', 'load'):
    fn = getattr(LIB, 'model_' + name)
    fn.argtypes, fn.restype = [C.POINTER(State)], C.c_bool
LIB.model_seed.argtypes = [U32, C.POINTER(BYTE), U32]
LIB.model_response.argtypes = [C.POINTER(BYTE), C.POINTER(BYTE)]
LIB.model_response.restype = C.c_uint16
LIB.model_physical.argtypes = [U32, U32, C.POINTER(BYTE), U32]
LIB.model_cut.argtypes = [C.c_int, U32]
LIB.model_restart_requested.restype = C.c_bool
LIB.model_boot.restype = U32
LIB.fw_service_init.argtypes = [C.POINTER(Handoff), U32]
LIB.fw_service_init.restype = C.c_bool
LIB.fw_service_handle.argtypes = [C.POINTER(Frame), U32]
LIB.fw_service_handle.restype = C.c_bool
LIB.fw_service_watchdog_allowed.argtypes = [U32]
LIB.fw_service_watchdog_allowed.restype = C.c_bool
LIB.fw_service_reserved_id.argtypes = [C.c_uint16]
LIB.fw_service_reserved_id.restype = C.c_bool
LIB.fw_service_app_progress.argtypes = [U32]
LIB.service_model_start.argtypes = [U32, U32]
LIB.service_model_start.restype = C.c_bool
LIB.service_model_time.argtypes = [U32]
LIB.service_model_feeds.restype = U32
LIB.fw_service_heartbeat.argtypes = [U32, C.c_bool]
LIB.service_model_busy.argtypes = [C.c_bool]
LIB.service_model_heartbeat_count.restype = U32
LIB.service_model_last_heartbeat.argtypes = [C.POINTER(Frame)]


def array(data):
    return (BYTE * len(data))(*data)


def load():
    state = State()
    if not LIB.model_load(C.byref(state)):
        raise AssertionError('No recoverable journal')
    return state


def physical(slot):
    data = (BYTE * 0x40000)()
    LIB.model_physical(slot, 0, data, len(data))
    return bytes(data)


class ModelBus:
    """Unmodified host talks through the new service, using the real app image."""
    def __init__(self):
        LIB.service_model_reset()
        LIB.model_reset()
        for slot in (0, 1):
            LIB.model_seed(slot, array(APP), len(APP))
        state = State()
        state.confirmed, state.previous, state.candidate = 0, 1, NONE
        state.valid_mask = 3
        for slot in (0, 1):
            state.size[slot], state.crc[slot] = len(APP), zlib.crc32(APP)
        if not LIB.model_save(C.byref(state)):
            raise AssertionError('Model provisioning failed')
        self.now = 0.0
        self.queue = []
        self.boot()

    def boot(self):
        LIB.fw_service_fail()  # CSC's watchdog is independent of app health.
        slot = LIB.model_boot()
        if slot > 1 or not LIB.service_model_start(slot, int(self.now * 1000)):
            raise AssertionError('Valid application handoff rejected')
        LIB.fw_service_app_progress(int(self.now * 1000))
        return slot

    def advance(self, seconds):
        # Report real simulated app progress before every <1 s deadline.
        deadline = self.now + seconds
        while self.now < deadline:
            self.now = min(self.now + 0.1, deadline)
            now_ms = int(self.now * 1000) & NONE
            LIB.fw_service_app_progress(now_ms)
            LIB.service_model_time(now_ms)
            if LIB.model_restart_requested():
                self.boot()

    def send(self, message, timeout=None):
        frame = Frame(message.arbitration_id, len(message.data),
                      (BYTE * 8)(*message.data))
        handled = LIB.fw_service_handle(C.byref(frame), int(self.now * 1000))
        if not handled:
            raise AssertionError('Updater frame escaped into application queue')
        data, length = (BYTE * 8)(), BYTE()
        identifier = LIB.model_response(data, C.byref(length))
        if length.value:
            self.queue.append(flash.can.Message(arbitration_id=identifier,
                is_extended_id=False, data=bytes(data[:length.value])))

    def recv(self, timeout=0):
        if self.queue:
            return self.queue.pop(0)
        if timeout:
            self.advance(timeout)
        return None


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.bus = ModelBus()

    def command(self, data, node=1):
        self.bus.send(flash.can.Message(arbitration_id=0x600 + node,
            is_extended_id=False, data=data))
        return self.bus.recv()

    def update(self, confirm=True):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                patch.object(flash.time, 'monotonic', lambda: self.bus.now), \
                patch.object(flash.time, 'sleep', self.bus.advance):
            session = flash.FlashSession(self.bus, 1, APP, verify_seconds=0.2)
            if confirm:
                session.run()
            else:
                session.prepare()
                session.transfer()
                session.wait_for_boot()
                session.verify()

    def test_unmodified_host_updates_both_physical_bank_directions(self):
        original_a = physical(0)
        self.update()
        state = load()
        self.assertEqual((state.confirmed, state.previous, state.phase), (1, 0, 0))
        self.assertEqual(physical(0), original_a)
        original_b = physical(1)
        self.update()
        state = load()
        self.assertEqual((state.confirmed, state.previous, state.phase), (0, 1, 0))
        self.assertEqual(physical(1), original_b)

    def test_trial_is_not_automatically_confirmed_and_rolls_back(self):
        self.update(confirm=False)
        self.assertEqual(load().phase, 2)
        self.bus.advance(121)
        state = load()
        self.assertEqual((state.confirmed, state.candidate, state.phase), (0, NONE, 0))
        self.assertTrue(self.command(bytes([flash.Command.PING])))

    def test_failed_trial_stops_confirmation_and_reset_selects_fallback(self):
        self.update(confirm=False)
        self.assertEqual(load().phase, 2)
        # App stops reporting progress; service alone must not keep it alive.
        self.bus.now += 1.001
        LIB.service_model_time(int(self.bus.now * 1000))
        self.assertIsNone(self.command(struct.pack('<BI', flash.Command.CONFIRM, load().boot_id)))
        self.assertEqual(self.bus.boot(), 0)  # Model the independent watchdog reset.
        self.assertEqual((load().confirmed, load().phase), (0, 0))

    def test_confirmed_startup_health_clears_attempts_after_ten_seconds(self):
        self.assertEqual(load().attempts[0], 1)
        self.bus.advance(9)
        self.assertEqual(load().attempts[0], 1)
        self.bus.advance(2)
        self.assertEqual(load().attempts[0], 0)

    def test_confirmed_persistence_and_recorded_startup_attempt_fallback(self):
        self.update()
        image = physical(1)
        # Healthy restarts retain the confirmed image and clear the start budget.
        for _ in range(3):
            self.assertEqual(self.bus.boot(), 1)
            self.bus.advance(11)
            self.assertEqual((load().confirmed, load().attempts[1]), (1, 0))
        # Reproduce journal boots 28..31: three starts without health, then fallback.
        for attempt in (1, 2, 3):
            self.assertEqual(self.bus.boot(), 1)
            self.assertEqual(load().attempts[1], attempt)
        self.assertEqual(self.bus.boot(), 0)
        state = load()
        self.assertEqual((state.confirmed, state.previous, state.phase), (0, NONE, 0))
        self.assertEqual((state.valid_mask, state.attempts[1]), (3, 3))
        self.assertEqual(physical(1), image)

    def test_interrupted_flash_preserves_confirmed_image_and_recovers(self):
        original = physical(0)
        self.assertEqual(self.command(struct.pack('<BI', flash.Command.BEGIN, len(APP))).data[1], 0)
        # Tear an actual journal/program operation, restore power, boot fallback.
        LIB.model_cut(0, 3)
        self.command(struct.pack('<BIH', flash.Command.BLOCK, 0, 8))
        self.bus.send(flash.can.Message(arbitration_id=0x641,
            is_extended_id=False, data=b'\x00' + APP[:7]))
        self.bus.send(flash.can.Message(arbitration_id=0x641,
            is_extended_id=False, data=b'\x01' + APP[7:8]))
        LIB.model_restore_power()
        self.assertEqual(self.bus.boot(), 0)
        self.assertEqual(physical(0), original)
        self.assertEqual(load().confirmed, 0)
        self.update()
        self.assertEqual(load().confirmed, 1)

    def test_startup_handoff_and_durable_state_are_both_required(self):
        state = load()
        valid = [0x414d4831, state.boot_id, ~state.boot_id & NONE, 0, 2]
        for index, value in ((0, 0), (1, state.boot_id + 1), (2, 0), (3, 1), (3, 2), (4, 1)):
            with self.subTest(index=index, value=value):
                words = valid.copy()
                words[index] = value
                self.assertFalse(LIB.fw_service_init(C.byref(Handoff(*words)), 0))
                self.assertFalse(LIB.fw_service_watchdog_allowed(0))
        # Even a self-consistent but stale boot ID fails the journal check.
        valid[1] += 1
        valid[2] = ~valid[1] & NONE
        self.assertFalse(LIB.fw_service_init(C.byref(Handoff(*valid)), 0))
        self.assertFalse(LIB.fw_service_init(None, 0))

    def test_watchdog_requires_app_progress_and_timeout_latches(self):
        self.assertTrue(LIB.service_model_start(0, 0))
        LIB.service_model_time(0)
        self.assertEqual(LIB.service_model_feeds(), 0)
        self.assertIsNone(self.command(bytes([flash.Command.PING])))
        LIB.fw_service_app_progress(1)
        self.bus.now = 0.001
        LIB.service_model_time(1)
        self.assertEqual(LIB.service_model_feeds(), 1)
        self.assertIsNotNone(self.command(bytes([flash.Command.PING])))
        LIB.service_model_time(1000)
        self.assertEqual(LIB.service_model_feeds(), 2)
        LIB.service_model_time(1001)
        LIB.fw_service_app_progress(1002)
        LIB.service_model_time(1002)
        self.bus.now = 1.002
        self.assertEqual(LIB.service_model_feeds(), 2)
        self.assertIsNone(self.command(bytes([flash.Command.PING])))

    def test_late_progress_cannot_rescue_task_even_without_poll(self):
        LIB.fw_service_app_progress(1000)
        self.assertFalse(LIB.fw_service_watchdog_allowed(1000))

    def test_time_wrap_and_explicit_failure(self):
        self.assertTrue(LIB.service_model_start(0, 0xffffff00))
        LIB.fw_service_app_progress(0xffffff00)
        self.assertTrue(LIB.fw_service_watchdog_allowed(0x100))
        LIB.fw_service_app_progress(0x100)
        LIB.service_model_time(0x100)
        self.assertGreater(LIB.service_model_feeds(), 0)
        LIB.fw_service_fail()
        LIB.fw_service_app_progress(0x101)
        self.assertFalse(LIB.fw_service_watchdog_allowed(0x101))

    def test_dispatch_protects_updater_address_ranges(self):
        for base in (0x600, 0x640, 0x680, 0x6c0):
            for node in range(32):
                frame = Frame(base + node, 1, (BYTE * 8)(flash.Command.PING))
                self.assertTrue(LIB.fw_service_reserved_id(frame.id))
                self.assertTrue(LIB.fw_service_handle(C.byref(frame), 0))
        frame = Frame(0x500, 8, (BYTE * 8)(*range(8)))
        self.assertFalse(LIB.fw_service_reserved_id(frame.id))
        self.assertFalse(LIB.fw_service_handle(C.byref(frame), 0))
        for identifier, length in ((0x800, 1), (0x500, 9)):
            frame.id, frame.length = identifier, length
            self.assertTrue(LIB.fw_service_handle(C.byref(frame), 0))

    def test_node_type_is_local_metadata(self):
        self.assertEqual(C.c_uint16.in_dll(LIB, 'fw_node_type').value, 1)
        # Image header reserved words and version remain compatible with CSC.
        self.assertEqual(struct.unpack_from('<8I', APP, 0x100),
                         (0x414c4331, 1, 0x4000, 1, int(os.environ.get('FW_BUILD_ID', '1')), 0, 0, 0))

    def heartbeat(self, idle=True):
        LIB.fw_service_heartbeat(int(self.bus.now * 1000) & NONE, idle)
        frame = Frame()
        LIB.service_model_last_heartbeat(C.byref(frame))
        return bytes(frame.data)

    def test_heartbeat_matches_executing_build_metadata_and_byte_order(self):
        self.bus.advance(1)
        feeds = LIB.service_model_feeds()
        data = self.heartbeat()
        identity = json.loads((BUILD / 'build-manifest.json').read_text())
        self.assertEqual(struct.unpack('<HIBB', data),
                         (1, int(identity['short_revision'], 16), int(identity['dirty']), 0))
        self.assertEqual(LIB.service_model_heartbeat_count(), 1)
        self.assertEqual(LIB.service_model_feeds(), feeds)  # No heartbeat watchdog feed.
        frame = Frame()
        LIB.service_model_last_heartbeat(C.byref(frame))
        self.assertEqual((frame.id, frame.length), (0x6c1, 8))

    def test_heartbeat_intervals_skip_missed_periods_without_catchup(self):
        self.bus.advance(0.999)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        self.bus.advance(5.001)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 1)
        for _ in range(10):
            self.heartbeat()
        self.bus.advance(0.999)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 1)
        self.bus.advance(0.002)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 2)

    def test_busy_can_drops_due_heartbeat_and_does_not_advance_counter(self):
        self.bus.advance(1)
        LIB.service_model_busy(True)
        self.heartbeat()
        LIB.service_model_busy(False)
        self.bus.advance(0.5)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        self.bus.advance(0.5)
        self.assertEqual(self.heartbeat()[-1], 0)
        self.assertEqual(LIB.service_model_heartbeat_count(), 1)

    def test_updater_and_application_traffic_defer_heartbeat_without_queuing(self):
        self.bus.advance(1)
        self.heartbeat(idle=False)
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        self.assertTrue(self.command(bytes([flash.Command.PING])))
        self.heartbeat()  # Not retried after this due interval was dropped.
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        self.command(struct.pack('<BI', flash.Command.BEGIN, len(APP)))
        self.bus.advance(1)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        self.command(bytes([flash.Command.ABORT]))
        self.bus.advance(1)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 1)

    def test_pending_flag_follows_this_boot_and_explicit_confirmation(self):
        self.update(confirm=False)
        self.bus.advance(1)
        self.assertEqual(self.heartbeat()[6] & 6, 4)
        self.command(struct.pack('<BI', flash.Command.CONFIRM, load().boot_id))
        self.bus.advance(1)
        self.assertEqual(self.heartbeat()[6] & 6, 0)

    def test_counter_wraps_after_255_accepted_heartbeats(self):
        for count in range(257):
            self.bus.advance(1.001)
            self.assertEqual(self.heartbeat()[-1], count & 255)
        self.assertEqual(LIB.service_model_heartbeat_count(), 257)

    def test_heartbeat_does_not_keep_a_failed_application_alive(self):
        self.bus.now = 1.001
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        LIB.fw_service_app_progress(1001)
        self.heartbeat()
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)

    def test_heartbeat_scheduling_across_millisecond_wrap(self):
        start = 0xffffff00
        self.assertTrue(LIB.service_model_start(0, start))
        LIB.fw_service_app_progress(start)
        LIB.fw_service_app_progress((start + 900) & NONE)
        LIB.fw_service_heartbeat((start + 999) & NONE, True)
        self.assertEqual(LIB.service_model_heartbeat_count(), 0)
        LIB.fw_service_heartbeat((start + 1000) & NONE, True)
        self.assertEqual(LIB.service_model_heartbeat_count(), 1)


if __name__ == '__main__':
    unittest.main()
