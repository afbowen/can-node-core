"""Run production journal/backend/policy C against a fault-injectable flash model."""
import contextlib
import ctypes as C
import io
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

from paths import ROOT, BUILD, SUPPORT, EXAMPLE
sys.path.insert(0, str(ROOT / 'host'))
import flash

LIB = C.CDLL(str(BUILD / 'libstorage_test.so'))
BYTE = C.c_uint8
U32 = C.c_uint32
NONE = 0xffffffff
BANK = 0x40000
BOOT = 0x4000
JOURNAL = 0x41d03800


class State(C.Structure):
    _fields_ = [('generation', U32), ('boot_id', U32), ('size', U32 * 2),
                ('crc', U32 * 2), ('valid_mask', U32), ('confirmed', U32),
                ('previous', U32), ('candidate', U32), ('phase', U32),
                ('attempts', U32 * 2), ('reserved', U32)]


for name in ('save', 'load'):
    fn = getattr(LIB, 'model_' + name)
    fn.argtypes = [C.POINTER(State)]
    fn.restype = C.c_bool
LIB.model_seed.argtypes = [U32, C.POINTER(BYTE), U32]
LIB.model_seed_journal.argtypes = [C.POINTER(BYTE)]
LIB.model_journal_padding.argtypes = [U32]
LIB.hw_is_erased8.argtypes = [U32]
LIB.hw_is_erased8.restype = C.c_bool
LIB.model_cut.argtypes = [C.c_int, U32]
LIB.model_fault.argtypes = [U32]
LIB.model_map.argtypes = [U32]
LIB.model_image_valid.argtypes = [U32, U32, U32]
LIB.model_image_valid.restype = C.c_bool
LIB.model_physical.argtypes = [U32, U32, C.POINTER(BYTE), U32]
LIB.model_begin.argtypes = [U32]
LIB.model_begin.restype = C.c_bool
LIB.model_start.argtypes = [U32, U32]
LIB.model_start.restype = C.c_bool
LIB.model_write.argtypes = [U32, C.POINTER(BYTE), C.c_uint16]
LIB.model_write.restype = C.c_bool
LIB.model_finish.argtypes = [U32, U32]
LIB.model_finish.restype = C.c_bool
LIB.model_confirm.argtypes = [U32]
LIB.model_confirm.restype = C.c_bool
LIB.model_time.argtypes = [U32]
LIB.model_healthy.argtypes = [U32]
LIB.model_frame.argtypes = [C.c_uint16, C.POINTER(BYTE), BYTE]
LIB.model_response.argtypes = [C.POINTER(BYTE), C.POINTER(BYTE)]
LIB.model_response.restype = C.c_uint16
for name in ('boot', 'protocol_state', 'programs', 'erases', 'operations'):
    getattr(LIB, 'model_' + name).restype = U32
LIB.model_restart_requested.restype = C.c_bool


def array(data):
    return (BYTE * len(data))(*data)


def load():
    state = State()
    if not LIB.model_load(C.byref(state)):
        raise AssertionError('No recoverable journal record')
    return state


def physical(slot, offset=0, length=BANK):
    data = (BYTE * length)()
    LIB.model_physical(slot, offset, data, length)
    return bytes(data)


APP = (BUILD / 'app.bin').read_bytes()
APP2 = (BUILD / 'app2.bin').read_bytes()


def provision():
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


def stage(image=APP2):
    if not LIB.model_begin(len(image)):
        raise AssertionError('BEGIN failed')
    for offset in range(0, len(image), 224):
        data = image[offset:offset + 224]
        if not LIB.model_write(offset, array(data), len(data)):
            raise AssertionError(f'Write failed at {offset}')


class ModelBus:
    """Unmodified host -> production C protocol, flash backend and boot policy."""
    def __init__(self):
        provision()
        if LIB.model_boot() != 0:
            raise AssertionError('Original image did not boot in model')
        self.now = 0.0
        self.queue = []
        self.drop_once = set()

    def advance(self, seconds):
        self.now += seconds
        LIB.model_time(int(self.now * 1000))
        if LIB.model_restart_requested():
            LIB.model_boot()

    def send(self, message, timeout=None):
        LIB.model_frame(message.arbitration_id, array(message.data), len(message.data))
        data = (BYTE * 8)()
        length = BYTE()
        identifier = LIB.model_response(data, C.byref(length))
        if not length.value:
            return
        response = bytes(data[:length.value])
        if response[0] in self.drop_once:
            self.drop_once.remove(response[0])
        else:
            self.queue.append(flash.can.Message(arbitration_id=identifier,
                is_extended_id=False, data=response))

    def recv(self, timeout=0):
        if self.queue:
            return self.queue.pop(0)
        if timeout:
            self.advance(timeout)
        return None


class StorageTests(unittest.TestCase):
    def setUp(self):
        provision()

    def test_image_and_swapped_physical_addressing(self):
        for mapping in (0, 1):
            LIB.model_map(mapping)
            for slot in (0, 1):
                self.assertTrue(LIB.model_image_valid(slot, len(APP), zlib.crc32(APP)))

    def test_update_from_swapped_bank_preserves_running_physical_image(self):
        self.assertEqual(LIB.model_boot(), 0)
        stage(APP2)
        self.assertTrue(LIB.model_finish(len(APP2), zlib.crc32(APP2)))
        self.assertEqual(LIB.model_boot(), 1)
        self.assertTrue(LIB.model_confirm(load().boot_id))
        running_image = physical(1)
        stage(APP)
        self.assertEqual(physical(1), running_image)
        self.assertTrue(LIB.model_finish(len(APP), zlib.crc32(APP)))
        self.assertEqual(LIB.model_boot(), 0)
        self.assertTrue(LIB.model_confirm(load().boot_id))
        self.assertEqual((load().confirmed, load().previous), (0, 1))
        self.assertEqual(physical(1), running_image)

    def test_journal_generation_wrap_selects_newest_record(self):
        state = load()
        state.generation = 0xfffffffe
        body = bytes(state)
        record = body + struct.pack('<II', zlib.crc32(body), 0x414d4a31)
        LIB.model_seed_journal(array(record.ljust(2048, b'\xff')))
        for expected in (0xffffffff, 0, 1):
            state = load()
            state.boot_id += 1
            self.assertTrue(LIB.model_save(C.byref(state)))
            self.assertEqual(load().generation, expected)
            self.assertEqual(load().boot_id, state.boot_id)

    def test_programmed_ff_padding_is_not_erased(self):
        self.assertTrue(LIB.hw_is_erased8(JOURNAL + 64))
        LIB.model_journal_padding(1024)
        self.assertFalse(LIB.hw_is_erased8(JOURNAL + 64))
        self.assertTrue(LIB.hw_is_erased8(JOURNAL + 1024))

    def test_preprogrammed_page_rollover_preserves_generation(self):
        state = load()
        LIB.model_journal_padding(1024)
        state.boot_id += 1
        self.assertTrue(LIB.model_save(C.byref(state)))
        self.assertEqual((load().generation, load().boot_id, load().confirmed), (2, 1, 0))
        self.assertEqual(LIB.model_erases(), 1)

    def test_programmed_ff_words_remain_occupied_until_erase(self):
        LIB.model_journal_padding(2048)
        self.assertFalse(LIB.hw_is_erased8(JOURNAL + 64))
        state = load()
        state.boot_id = 42
        self.assertTrue(LIB.model_save(C.byref(state)))
        self.assertEqual((load().generation, load().boot_id), (2, 42))
        self.assertTrue(LIB.hw_is_erased8(JOURNAL + 1024 + 64))

    def test_stale_boot_handoff_or_invalid_metadata_cannot_run_application(self):
        self.assertFalse(LIB.model_start(0, 999))
        self.assertFalse(LIB.model_start(1, 0))
        LIB.model_reset()
        self.assertFalse(LIB.model_start(0, 0))

    def test_recovery_cannot_erase_last_confirmed_image(self):
        state = load()
        state.confirmed, state.previous = 1, 0
        self.assertTrue(LIB.model_save(C.byref(state)))
        original = physical(1)
        self.assertTrue(LIB.model_start(NONE, state.boot_id))
        self.assertFalse(LIB.model_begin(len(APP2)))
        self.assertEqual(physical(1), original)

    def test_valid_crc_does_not_override_bad_vectors_or_board_header(self):
        changes = ((0, 0x20200003), (4, 0x1235), (4, 0x4120),
                   (0x100, 0), (0x108, 0), (0x10c, 2), (0x114, 1))
        for offset, value in changes:
            with self.subTest(offset=offset, value=value):
                image = bytearray(APP)
                struct.pack_into('<I', image, offset, value)
                LIB.model_seed(0, array(image), len(image))
                self.assertFalse(LIB.model_image_valid(0, len(image), zlib.crc32(image)))
        self.assertFalse(LIB.model_image_valid(0, 0x3c001, 0))

    def test_partial_final_word_and_active_image_preserved(self):
        self.assertEqual(LIB.model_boot(), 0)
        original = physical(0)
        image = APP2 + b'xyz'
        stage(image)
        self.assertEqual(physical(0), original)
        self.assertEqual(physical(1, BOOT, len(image)), image)
        self.assertEqual(physical(1, BOOT + len(image), 5), b'\xff' * 5)
        self.assertTrue(LIB.model_finish(len(image), zlib.crc32(image)))

    def test_successful_trial_confirmation_and_reset(self):
        self.assertEqual(LIB.model_boot(), 0)
        stage()
        self.assertTrue(LIB.model_finish(len(APP2), zlib.crc32(APP2)))
        self.assertEqual(load().confirmed, 0)
        self.assertEqual(LIB.model_boot(), 1)
        self.assertEqual(load().phase, 2)
        self.assertTrue(LIB.model_confirm(load().boot_id))
        state = load()
        self.assertEqual((state.confirmed, state.previous, state.phase), (1, 0, 0))
        self.assertEqual(LIB.model_boot(), 1)

    def test_missing_confirmation_and_crash_roll_back(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                provision()
                LIB.model_boot()
                stage()
                LIB.model_finish(len(APP2), zlib.crc32(APP2))
                self.assertEqual(LIB.model_boot(), 1)
                if timeout:
                    LIB.model_time(120000)
                    self.assertTrue(LIB.model_restart_requested())
                self.assertEqual(LIB.model_boot(), 0)
                self.assertEqual(load().valid_mask, 1)

    def test_repeated_confirmed_start_failures_enter_recovery(self):
        for _ in range(3):
            self.assertEqual(LIB.model_boot(), 0)
        for _ in range(3):
            self.assertEqual(LIB.model_boot(), 1)
        self.assertEqual(LIB.model_boot(), NONE)

    def test_healthy_polling_clears_startup_attempt_count(self):
        for _ in range(5):
            self.assertEqual(LIB.model_boot(), 0)
            LIB.model_healthy(10000)
            self.assertEqual(load().attempts[0], 0)

    def test_blank_metadata_requires_recovery_even_with_valid_image_bytes(self):
        LIB.model_reset()
        LIB.model_seed(0, array(APP), len(APP))
        self.assertEqual(LIB.model_boot(), NONE)
        stage()
        LIB.model_finish(len(APP2), zlib.crc32(APP2))
        self.assertEqual(LIB.model_boot(), 1)
        self.assertEqual(LIB.model_boot(), NONE)  # Unconfirmed recovery trial.

    def test_crc_and_ecc_readback_faults_reject_candidate(self):
        for fault in (False, True):
            with self.subTest(fault=fault):
                provision()
                LIB.model_boot()
                stage()
                if fault:
                    LIB.model_fault(BANK + BOOT + 0x120)
                    crc = zlib.crc32(APP2)
                else:
                    crc = zlib.crc32(APP2) ^ 1
                self.assertFalse(LIB.model_finish(len(APP2), crc))
                LIB.model_restore_power()
                self.assertEqual(LIB.model_boot(), 0)

    def test_unreadable_journal_record_uses_prior_committed_record(self):
        state = load()
        state.boot_id = 123
        self.assertTrue(LIB.model_save(C.byref(state)))
        LIB.model_fault(JOURNAL + 64 + 8)
        self.assertEqual(load().boot_id, 0)

    def test_power_cuts_at_every_journal_word_and_byte(self):
        for operation in range(8):
            for byte in range(9):
                with self.subTest(operation=operation, byte=byte):
                    provision()
                    state = load()
                    state.boot_id = 123
                    LIB.model_cut(operation, byte)
                    self.assertFalse(LIB.model_save(C.byref(state)))
                    LIB.model_restore_power()
                    state = load()
                    self.assertIn(state.boot_id, (0, 123))
                    self.assertEqual(state.confirmed, 0)

    def test_power_cuts_during_journal_page_rollover(self):
        cuts = [(0, byte) for byte in (0, 1, 7, 8, 512, 1023, 1024)]
        cuts += [(operation, byte) for operation in range(1, 9) for byte in range(9)]
        for operation, byte in cuts:
            with self.subTest(operation=operation, byte=byte):
                provision()
                state = load()
                for _ in range(15):
                    state.boot_id += 1
                    self.assertTrue(LIB.model_save(C.byref(state)))
                self.assertEqual(state.generation, 16)
                state.boot_id = 123
                LIB.model_cut(operation, byte)
                self.assertFalse(LIB.model_save(C.byref(state)))
                LIB.model_restore_power()
                self.assertIn(load().boot_id, (15, 123))

    def test_power_cuts_during_inactive_programming_preserve_working_image(self):
        for operation in range(28):
            for byte in (0, 1, 7, 8):
                with self.subTest(operation=operation, byte=byte):
                    provision()
                    LIB.model_boot()
                    original = physical(0)
                    self.assertTrue(LIB.model_begin(len(APP2)))
                    LIB.model_cut(operation, byte)
                    self.assertFalse(LIB.model_write(0, array(APP2[:224]), 224))
                    LIB.model_restore_power()
                    self.assertEqual(physical(0), original)
                    self.assertEqual(LIB.model_boot(), 0)

    def test_power_cuts_during_begin_invalidation_and_sector_erase(self):
        count = 8 + (len(APP2) + 1023) // 1024
        for operation in range(count):
            for byte in (0, 1, 7, 8, 1023, 1024):
                with self.subTest(operation=operation, byte=byte):
                    provision()
                    LIB.model_boot()
                    original = physical(0)
                    LIB.model_cut(operation, byte)
                    self.assertFalse(LIB.model_begin(len(APP2)))
                    LIB.model_restore_power()
                    self.assertEqual(physical(0), original)
                    self.assertEqual(LIB.model_boot(), 0)

    def test_generated_provisioning_journal_is_readable_by_production_c(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        from commission import initial_journal
        LIB.model_seed_journal(array(initial_journal(APP)))
        state = load()
        self.assertEqual((state.generation, state.confirmed, state.previous), (1, 0, 1))
        self.assertEqual(state.crc[0], zlib.crc32(APP))

    def test_power_cuts_during_candidate_publication_and_confirmation(self):
        for phase in ('verified', 'trial', 'confirmed'):
            for operation in range(8):
                for byte in (0, 1, 7, 8):
                    with self.subTest(phase=phase, operation=operation, byte=byte):
                        provision()
                        LIB.model_boot()
                        stage()
                        if phase != 'verified':
                            self.assertTrue(LIB.model_finish(len(APP2), zlib.crc32(APP2)))
                        if phase == 'confirmed':
                            self.assertEqual(LIB.model_boot(), 1)
                        LIB.model_cut(operation, byte)
                        if phase == 'verified':
                            LIB.model_finish(len(APP2), zlib.crc32(APP2))
                        elif phase == 'trial':
                            LIB.model_boot()
                        else:
                            LIB.model_confirm(load().boot_id)
                        LIB.model_restore_power()
                        result = LIB.model_boot()
                        self.assertIn(result, (0, 1))
                        if result == 1 and load().phase == 2:
                            self.assertEqual(LIB.model_boot(), 0)

    def test_actual_host_full_backend_and_lost_acknowledgments(self):
        for drop in (None, 0x83, 0x84, 0x87):
            with self.subTest(drop=drop):
                bus = ModelBus()
                if drop:
                    bus.drop_once.add(drop)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                     patch.object(flash.time, 'monotonic', lambda: bus.now), \
                     patch.object(flash.time, 'sleep', bus.advance):
                    flash.flash(bus, 1, APP2)
                self.assertEqual(load().confirmed, 1)
                self.assertEqual(LIB.model_programs(), 48 + (len(APP2) + 7) // 8)
                self.assertEqual(LIB.model_boot(), 1)


if __name__ == '__main__':
    unittest.main()
