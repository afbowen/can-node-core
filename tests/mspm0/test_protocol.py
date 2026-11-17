"""Exercise production C using the existing, unmodified flash.py client.

Only transport, flash and reboot hardware are faked. This does not prove that
MSPM0 bank switching, watchdog resets or interrupted flash writes work.
"""
import contextlib
import ctypes
import io
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

from paths import ROOT, BUILD, SUPPORT, EXAMPLE
UPDATE_REPO = ROOT
sys.path.insert(0, str(UPDATE_REPO / 'host'))
import flash
from can_fw_update_protocol import Command, ResultCode, BLOCK_SIZE

LIB = ctypes.CDLL(str(BUILD / 'libprotocol_test.so'))
BYTE = ctypes.c_uint8
LIB.test_init.argtypes = [BYTE, ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
LIB.test_time.argtypes = [ctypes.c_uint32]
LIB.test_frame.argtypes = [ctypes.c_uint16, ctypes.POINTER(BYTE), BYTE,
                          ctypes.c_bool, ctypes.c_bool, ctypes.c_bool]
LIB.test_frame.restype = ctypes.c_bool
LIB.test_response.argtypes = [ctypes.POINTER(BYTE)]
LIB.test_response.restype = BYTE
LIB.test_read.argtypes = [ctypes.c_uint32, ctypes.POINTER(BYTE), ctypes.c_uint16]
LIB.test_failures.argtypes = [ctypes.c_bool] * 3
for name in ('writes', 'reboots', 'rollbacks', 'confirmations', 'feeds', 'committed', 'state', 'reply_id'):
    getattr(LIB, 'test_' + name).restype = ctypes.c_uint32


def frame(data, identifier=0x601, extended=False, remote=False, fd=False):
    array = (BYTE * len(data))(*data)
    handled = LIB.test_frame(identifier, array, len(data), extended, remote, fd)
    buffer = (BYTE * 8)()
    size = LIB.test_response(buffer)
    return handled, bytes(buffer[:size])


class Bus:
    """A python-can-shaped bus connected to the real C protocol engine."""
    def __init__(self):
        self.now = 0.0
        self.queue = []
        self.drop_once = set()
        self.boot_id = 100
        self.completed_writes = 0
        self.completed_confirmations = 0
        self.break_boot = False
        self.reboot_during_verification = False
        self.pending_pings = 0
        LIB.test_init(1, self.boot_id, False, 0)

    def advance(self, seconds):
        self.now += seconds
        LIB.test_time(int(self.now * 1000))
        if LIB.test_reboots() and not self.break_boot:
            self.completed_writes = LIB.test_writes()
            self.boot_id += 1
            LIB.test_init(1, self.boot_id, True, int(self.now * 1000))
        if LIB.test_rollbacks():
            self.boot_id += 1
            LIB.test_init(1, self.boot_id, False, int(self.now * 1000))

    def send(self, message, timeout=None):
        if self.reboot_during_verification and message.data[0] == Command.PING and LIB.test_state() == 3:
            self.pending_pings += 1
            if self.pending_pings == 2:
                self.boot_id += 1
                LIB.test_init(1, self.boot_id, False, int(self.now * 1000))
        _, response = frame(bytes(message.data), message.arbitration_id,
                            message.is_extended_id, message.is_remote_frame, message.is_fd)
        if response:
            command = response[0]
            if command in self.drop_once:
                self.drop_once.remove(command)
            else:
                self.queue.append(flash.can.Message(arbitration_id=LIB.test_reply_id(),
                    is_extended_id=False, data=response))
        self.completed_confirmations = LIB.test_confirmations()

    def recv(self, timeout=0):
        if self.queue:
            return self.queue.pop(0)
        if timeout:
            self.advance(timeout)
        return None


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        LIB.test_init(1, 100, False, 0)

    def transfer(self, image, bus=None, **options):
        bus = bus or Bus()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
             patch.object(flash.time, 'monotonic', lambda: bus.now), \
             patch.object(flash.time, 'sleep', bus.advance):
            flash.flash(bus, 1, image, **options)
        return bus

    def test_unmodified_host_multi_block_partial_tail_and_crc(self):
        image = bytes(range(256)) * 3 + b'partial tail'
        bus = self.transfer(image, verify_seconds=2)
        data = (BYTE * len(image))()
        LIB.test_read(0, data, len(image))
        self.assertEqual(bytes(data), image)
        self.assertEqual(bus.completed_writes, (len(image) + 223) // 224)
        self.assertEqual(bus.completed_confirmations, 1)
        self.assertEqual(LIB.test_state(), 0)

    def test_lost_data_end_and_confirm_ack(self):
        for command in (Command.DATA, Command.END, Command.CONFIRM):
            with self.subTest(command=command):
                bus = Bus()
                bus.drop_once.add(command)
                self.transfer(bytes(range(224)) * 2 + b'x', bus)
                self.assertEqual(bus.completed_writes, 3)
                self.assertEqual(bus.completed_confirmations, 1)

    def test_extended_host_observation(self):
        bus = self.transfer(b'firmware' * 56, verify_reflash=True)
        self.assertEqual(bus.completed_confirmations, 1)

    def test_host_rejects_failed_boot(self):
        bus = Bus()
        bus.break_boot = True
        with self.assertRaises(TimeoutError):
            self.transfer(b'firmware' * 32, bus)
        self.assertEqual(bus.completed_confirmations, 0)

    def test_host_rejects_reboot_during_observation(self):
        bus = Bus()
        bus.reboot_during_verification = True
        with self.assertRaises(RuntimeError):
            self.transfer(b'firmware' * 32, bus, verify_seconds=2)
        self.assertEqual(bus.completed_confirmations, 0)

    def test_node_and_frame_types(self):
        LIB.test_init(31, 100, False, 0)
        self.assertFalse(frame(bytes([Command.PING]), 0x601)[0])
        for arguments in ({'extended': True}, {'remote': True}, {'fd': True}):
            self.assertFalse(frame(bytes([Command.PING]), 0x61f, **arguments)[0])
        self.assertEqual(frame(bytes([Command.PING]), 0x61f)[1], struct.pack('<BBIH', Command.PING, 0, 100, 0))
        self.assertEqual(LIB.test_reply_id(), 0x69f)

    def test_sequence_failure_and_block_retry(self):
        frame(struct.pack('<BI', Command.BEGIN, BLOCK_SIZE))
        frame(struct.pack('<BIH', Command.BLOCK, 0, BLOCK_SIZE))
        response = frame(b'\x01abcdefg', 0x641)[1]
        self.assertEqual(response[:2], bytes([Command.DATA, ResultCode.BAD_SEQUENCE]))
        self.assertEqual(LIB.test_writes(), 0)
        response = frame(struct.pack('<BIH', Command.BLOCK, 0, BLOCK_SIZE))[1]
        self.assertEqual(response[:2], bytes([Command.BLOCK, ResultCode.OK]))

    def test_timeout_and_restart(self):
        frame(struct.pack('<BI', Command.BEGIN, 224))
        frame(struct.pack('<BIH', Command.BLOCK, 0, 224))
        frame(b'\x00abcdefg', 0x641)
        LIB.test_time(10000)
        self.assertEqual(LIB.test_state(), 0)
        self.assertEqual(LIB.test_writes(), 0)
        self.assertEqual(frame(struct.pack('<BI', Command.BEGIN, 224))[1][1], ResultCode.OK)

    def test_crc_and_flash_failure_do_not_reboot(self):
        for write_fail, finish_fail, crc in ((True, False, zlib.crc32(b'abc')),
                                           (False, True, zlib.crc32(b'abc')),
                                           (False, False, 0)):
            with self.subTest(write_fail=write_fail, finish_fail=finish_fail, crc=crc):
                LIB.test_init(1, 100, False, 0)
                LIB.test_failures(write_fail, finish_fail, False)
                frame(struct.pack('<BI', Command.BEGIN, 3))
                frame(struct.pack('<BIH', Command.BLOCK, 0, 3))
                data_reply = frame(b'\x00abc', 0x641)[1]
                if write_fail:
                    self.assertEqual(data_reply[1], ResultCode.FLASH_ERROR)
                else:
                    response = frame(struct.pack('<BI', Command.END, crc))[1]
                    self.assertEqual(response[1], ResultCode.FLASH_ERROR if finish_fail else ResultCode.CRC_ERROR)
                LIB.test_time(2000)
                self.assertEqual(LIB.test_reboots(), 0)
                self.assertEqual(LIB.test_state(), 0)

    def test_pending_absolute_deadline_and_no_watchdog_feed_on_rollback(self):
        LIB.test_init(1, 200, True, 0)
        for now in (30000, 60000, 119999):
            LIB.test_time(now)
            self.assertEqual(frame(bytes([Command.PING]))[1][1], 1)
        feeds = LIB.test_feeds()
        LIB.test_time(120000)
        self.assertEqual(LIB.test_state(), 4)
        self.assertGreater(LIB.test_rollbacks(), 0)
        self.assertEqual(LIB.test_feeds(), feeds)
        self.assertEqual(frame(struct.pack('<BI', Command.CONFIRM, 200))[1][1], ResultCode.BAD_STATE)

    def test_confirmation_is_boot_specific_and_idempotent(self):
        LIB.test_init(1, 200, True, 0)
        self.assertEqual(frame(struct.pack('<BI', Command.CONFIRM, 199))[1][1], ResultCode.BAD_STATE)
        LIB.test_failures(False, False, True)
        self.assertEqual(frame(struct.pack('<BI', Command.CONFIRM, 200))[1][1], ResultCode.FLASH_ERROR)
        self.assertEqual(LIB.test_state(), 3)
        LIB.test_failures(False, False, False)
        for _ in range(2):
            self.assertEqual(frame(struct.pack('<BI', Command.CONFIRM, 200))[1][1], ResultCode.OK)
        self.assertEqual(LIB.test_confirmations(), 1)

    def test_pending_rejects_transfer(self):
        LIB.test_init(1, 200, True, 0)
        self.assertEqual(frame(struct.pack('<BI', Command.BEGIN, 224))[1][1], ResultCode.BAD_STATE)
        self.assertEqual(LIB.test_writes(), 0)

    def test_invalid_sizes_and_malformed_frames(self):
        for size in (0, 8193):
            self.assertEqual(frame(struct.pack('<BI', Command.BEGIN, size))[1][1], ResultCode.FLASH_ERROR)
        self.assertFalse(frame(bytes(9))[0])
        frame(struct.pack('<BI', Command.BEGIN, 224))
        for size in (0, 225):
            self.assertEqual(frame(struct.pack('<BIH', Command.BLOCK, 0, size))[1][1], ResultCode.BAD_STATE)
        frame(struct.pack('<BIH', Command.BLOCK, 0, 224))
        self.assertEqual(frame(b'\x00abc', 0x641)[1][1], ResultCode.BAD_SEQUENCE)
        self.assertEqual(LIB.test_writes(), 0)

    def test_abort_is_idempotent_and_restarts_from_zero(self):
        frame(struct.pack('<BI', Command.BEGIN, 3))
        frame(struct.pack('<BIH', Command.BLOCK, 0, 3))
        frame(b'\x00abc', 0x641)
        for _ in range(2):
            self.assertEqual(frame(bytes([Command.ABORT]))[1], struct.pack('<BBI', Command.ABORT, ResultCode.OK, 0))
        self.assertEqual(LIB.test_state(), 0)
        self.assertEqual(frame(struct.pack('<BI', Command.BEGIN, 3))[1][1], ResultCode.OK)

    def test_clock_wrap_and_saturated_uptime(self):
        started = 0xfffffff0
        LIB.test_init(1, 200, True, started)
        LIB.test_time((started + 120000) & 0xffffffff)
        self.assertEqual(LIB.test_state(), 4)
        LIB.test_init(1, 200, False, 0)
        LIB.test_time(70000000)
        self.assertEqual(struct.unpack('<BBIH', frame(bytes([Command.PING]))[1])[3], 65535)


if __name__ == '__main__':
    unittest.main()
