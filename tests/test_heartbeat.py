"""Wire compatibility, scheduling, passive monitoring and infrastructure IDs."""
import contextlib
import ctypes as C
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import can

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'host'))
import heartbeat
from heartbeat_protocol import HEARTBEAT_ID_BASE, NodeMonitor, decode_heartbeat


class WireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        library = Path(cls.directory.name) / 'heartbeat.so'
        subprocess.run(['gcc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                        '-fPIC', '-shared', str(ROOT / 'common/heartbeat.c'),
                        '-o', str(library)], check=True, capture_output=True)
        cls.lib = C.CDLL(str(library))
        cls.lib.fw_heartbeat_encode.argtypes = [C.POINTER(C.c_uint8), C.c_uint16,
                                               C.c_uint32, C.c_uint8, C.c_uint8]
        cls.lib.fw_heartbeat_due.argtypes = [C.POINTER(C.c_uint32), C.c_uint32]
        cls.lib.fw_heartbeat_due.restype = C.c_bool

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_c_encoder_python_decoder_byte_order_and_flags(self):
        data = (C.c_uint8 * 8)()
        self.lib.fw_heartbeat_encode(data, 0x1234, 0x89abcdef, 5, 255)
        self.assertEqual(bytes(data), bytes.fromhex('3412efcdab8905ff'))
        value = decode_heartbeat(0x6c1, bytes(data))
        self.assertEqual((value.node_id, value.node_type, value.revision,
                          value.flags, value.counter), (1, 0x1234, '89abcdef', 5, 255))
        for flags in range(8):
            self.lib.fw_heartbeat_encode(data, 0xffff, 0x00000001, flags | 0xf8, 0)
            value = decode_heartbeat(0x6df, bytes(data))
            self.assertEqual((value.node_id, value.node_type, value.revision, value.flags),
                             (31, 65535, '00000001', flags))

    def test_due_deadline_missed_intervals_and_wrap(self):
        last = C.c_uint32(100)
        for now, due in ((1099, False), (1100, True), (1100, False),
                         (9000, True), (9001, False), (9999, False), (10000, True)):
            self.assertEqual(self.lib.fw_heartbeat_due(C.byref(last), now), due)
        last.value = 0xffffff00
        self.assertFalse(self.lib.fw_heartbeat_due(C.byref(last), 0x2e7))
        self.assertTrue(self.lib.fw_heartbeat_due(C.byref(last), 0x2e8))

    def test_allocation_matches_real_protocol_and_has_no_collisions(self):
        protocol = json.loads((ROOT / 'protocol.json').read_text())
        bases = [int(protocol['can_ids'][name], 0)
                 for name in ('CMD_ID_BASE', 'DATA_ID_BASE', 'STATUS_ID_BASE')]
        self.assertEqual(bases, [0x600, 0x640, 0x680])
        header = (ROOT / 'common/heartbeat.h').read_text()
        base = int(re.search(r'FW_HEARTBEAT_ID_BASE\s+(0x[0-9a-f]+)', header)[1], 16)
        self.assertEqual(base, HEARTBEAT_ID_BASE)
        ids = [base + node for base in [*bases, base] for node in range(1, 32)]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(set(ids).isdisjoint({0x500, 0x501}))
        self.assertLess(max(ids), 0x800)


class MonitorTests(unittest.TestCase):
    def frame(self, node=1, counter=0):
        return decode_heartbeat(0x6c0 + node, struct.pack('<HIBB', 65535, 0x1234abcd, 0, counter))

    def test_multiple_nodes_discovery_timeout_and_return(self):
        monitor = NodeMonitor()
        monitor.observe(self.frame(1, 255), 10)
        monitor.observe(self.frame(31), 11)
        self.assertEqual(set(monitor.nodes), {1, 31})
        self.assertTrue(monitor.nodes[1].online(12.999, 3))
        self.assertFalse(monitor.nodes[1].online(13, 3))
        self.assertTrue(monitor.nodes[31].online(13, 3))
        monitor.observe(self.frame(1, 0), 20)  # Wrap or reboot rediscovered normally.
        self.assertTrue(monitor.nodes[1].online(20, 3))
        self.assertEqual(monitor.nodes[1].heartbeat.counter, 0)
        self.assertFalse(monitor.nodes[1].online(21, 0.5))

    def test_malformed_frames_are_rejected(self):
        data = bytes(8)
        for identifier in (0, 0x6c0, 0x6e0, 0x800, 0x16c1):
            self.assertIsNone(decode_heartbeat(identifier, data))
        for field in ('extended', 'remote', 'fd', 'error'):
            self.assertIsNone(decode_heartbeat(0x6c1, data, **{field: True}))
        for length in (0, 7, 9):
            self.assertIsNone(decode_heartbeat(0x6c1, bytes(length)))
            self.assertIsNone(decode_heartbeat(0x6c1, data, dlc=length))
        self.assertIsNone(decode_heartbeat(0x6c1, bytes(6) + b'\x08\x00'))

    def test_display_unknown_type_flags_and_offline_status(self):
        monitor = NodeMonitor()
        value = decode_heartbeat(0x6c1, struct.pack('<HIBB', 65535, 1, 7, 42))
        monitor.observe(value, 10)
        text = heartbeat.format_table(monitor, 14, 3)
        for expected in ('65535', '00000001', 'dirty', 'yes', '42', 'offline'):
            self.assertIn(expected, text)
        self.assertIn('Waiting', heartbeat.format_table(NodeMonitor(), 0, 3))

    def test_cli_receives_only_and_interrupts_cleanly(self):
        bus = MagicMock()
        bus.__enter__.return_value = bus
        bus.recv.side_effect = [can.Message(arbitration_id=0x6c1, is_extended_id=False,
                                           data=bytes(8)), KeyboardInterrupt]
        with patch.object(can, 'Bus', return_value=bus) as factory, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(heartbeat.main(['--channel', 'can0']), 0)
        bus.send.assert_not_called()
        self.assertIn('online', output.getvalue())
        options = factory.call_args.kwargs
        self.assertFalse(options['fd'])
        self.assertFalse(options['receive_own_messages'])
        self.assertEqual(options['can_filters'][0]['can_mask'], 0x7e0)

    def test_missing_interface_reports_error_without_traceback(self):
        with patch.object(can, 'Bus', side_effect=can.CanOperationError('No such device')), \
                contextlib.redirect_stderr(io.StringIO()) as output:
            self.assertEqual(heartbeat.main(['--channel', 'missing0']), 1)
        self.assertIn('cannot receive on missing0', output.getvalue())

    def test_invalid_offline_timeout(self):
        for value in ('0', '-1', 'nan', 'inf'):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                heartbeat.main(['--offline-timeout', value])


if __name__ == '__main__':
    unittest.main()
