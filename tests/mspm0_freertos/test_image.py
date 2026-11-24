"""Check the actual GCC artifact against CSC's placement and vector contract."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(os.environ.get('MSPM0_FREERTOS_BUILD_DIR', ROOT / 'examples/Mspm0FreeRTOS/build'))
sys.path.insert(0, str(ROOT / 'tools'))
import commission


class ImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = (BUILD / 'app.bin').read_bytes()
        cls.elf = (BUILD / 'app.elf').read_bytes()
        prefix = os.environ.get('CROSS_COMPILE', 'arm-none-eabi-')
        output = subprocess.check_output([prefix + 'nm', '-n', str(BUILD / 'app.elf')], text=True)
        cls.symbols = {}
        for line in output.splitlines():
            fields = line.split()
            if len(fields) == 3:
                address, kind, name = fields
                cls.symbols[name] = (int(address, 16), kind)

    def test_existing_commissioning_image_validator_accepts_application(self):
        node, build_id = commission.validate_image(self.binary)
        self.assertEqual((node, build_id), (1, int(os.environ.get('FW_BUILD_ID', '1'))))
        self.assertEqual(struct.unpack_from('<I', self.binary)[0], 0x2020ff00)

    def test_load_segments_preserve_csc_journal_nonmain_and_handoff(self):
        elf = self.elf
        self.assertEqual(elf[:6], b'\x7fELF\x01\x01')
        offset = struct.unpack_from('<I', elf, 28)[0]
        entry_size, count = struct.unpack_from('<HH', elf, 42)
        flash_ranges = []
        for index in range(count):
            kind, file_offset, virtual, physical, file_size, memory_size, _, _ = \
                struct.unpack_from('<8I', elf, offset + index * entry_size)
            if kind != 1:
                continue
            if file_size:
                self.assertGreaterEqual(physical, 0x4000)
                self.assertLessEqual(physical + file_size, 0x40000)
                self.assertEqual(self.binary[physical - 0x4000:physical - 0x4000 + file_size],
                                 elf[file_offset:file_offset + file_size])
                flash_ranges.append((physical, physical + file_size))
            if memory_size and virtual >= 0x20200000:
                self.assertLessEqual(virtual + memory_size, 0x2020ff00)
        self.assertTrue(flash_ranges)
        flash_ranges.sort()
        for first, second in zip(flash_ranges, flash_ranges[1:]):
            self.assertLessEqual(first[1], second[0])
        self.assertLessEqual(len(self.binary), 0x3c000)
        self.assertLess(self.symbols['__bss_end__'][0] + 0x1000, 0x2020ff00)

    def test_vectors_use_strong_freertos_handlers_at_application_vtor(self):
        for vector, name in ((2, 'NMI_Handler'), (3, 'HardFault_Handler'),
                             (11, 'SVC_Handler'), (14, 'PendSV_Handler'), (15, 'SysTick_Handler')):
            with self.subTest(name=name):
                address, kind = self.symbols[name]
                self.assertEqual(kind, 'T')
                self.assertEqual(struct.unpack_from('<I', self.binary, vector * 4)[0], address | 1)
                self.assertNotEqual(address, self.symbols['Default_Handler'][0])
        self.assertIn('xTaskCreateStatic', self.symbols)
        self.assertIn('vTaskStartScheduler', self.symbols)
        self.assertNotIn('hw_time_start', self.symbols)
        self.assertNotIn('hw_run', self.symbols)
        self.assertNotIn('hw_jump', self.symbols)

    def test_node_type_does_not_change_header_reserved_words(self):
        address, kind = self.symbols['fw_node_type']
        self.assertEqual(kind, 'R')
        self.assertEqual(struct.unpack_from('<H', self.binary, address - 0x4000)[0], 1)
        self.assertEqual(self.binary[0x114:0x120], bytes(12))


if __name__ == '__main__':
    unittest.main()
