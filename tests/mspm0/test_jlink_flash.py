"""Run the actual host J-Link verifier as C against changing erased reads."""
import ctypes as C
from pathlib import Path
import subprocess
import tempfile
import unittest
from paths import ROOT, SUPPORT


class JLinkFlashTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        binary = Path(cls.work.name) / 'verifier.so'
        subprocess.run(['gcc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                        '-Wno-pointer-sign', '-fPIC', '-shared', '-I' + str(SUPPORT),
                        str(ROOT / 'tests/mspm0/jlink_flash_model.c'), '-o', str(binary)],
                       check=True, capture_output=True, text=True)
        cls.lib = C.CDLL(str(binary))
        cls.lib.model_init.argtypes = [C.c_uint32] * 2
        cls.lib.model_word.argtypes = [C.c_uint32] * 4
        cls.lib.FlashRegion.argtypes = [C.c_uint32] * 3 + [C.c_char_p, C.c_char_p, C.c_int]
        cls.lib.FlashRegion.restype = C.c_int

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'data.bin'
        self.mask = Path(self.temp.name) / 'data.blank'
        self.data.write_bytes(b'')
        self.mask.write_bytes(b'')
        self.lib.model_init(0, 1024)
        C.c_int.in_dll(self.lib, 'VerifyStarted').value = 0

    def scan(self, compare=0, size=1024):
        return self.lib.FlashRegion(0, 0, size, str(self.data).encode(), str(self.mask).encode(), compare)

    def test_erased_words_use_controller_not_raw_bytes(self):
        self.assertEqual(self.scan(), 0)
        self.assertEqual(self.data.read_bytes(), b'\xff' * 1024)
        self.assertEqual(self.mask.read_bytes(), b'\x01' * 128)
        self.assertEqual(self.lib.model_blank_reads(), 0)
        self.assertEqual(self.scan(1), 0)
        self.assertEqual(self.lib.model_blank_reads(), 0)
        self.assertEqual(self.lib.model_bad_commands(), 0)

    def test_programmed_all_ones_remains_occupied(self):
        self.lib.model_word(3, 0xffffffff, 0xffffffff, 0)
        self.assertEqual(self.scan(), 0)
        self.assertEqual(self.data.read_bytes(), b'\xff' * 1024)
        self.assertEqual(self.mask.read_bytes()[3], 0)
        self.assertEqual(self.scan(1), 0)
        self.lib.model_word(3, 0xffffffff, 0xffffffff, 1)
        self.assertLess(self.scan(1), 0)

    def test_programmed_bytes_require_exact_match(self):
        self.lib.model_word(0, 0x12345678, 0xaabbccdd, 0)
        self.assertEqual(self.scan(), 0)
        self.assertEqual(self.data.read_bytes()[:8], bytes.fromhex('78563412ddccbbaa'))
        self.lib.model_word(0, 0x12345679, 0xaabbccdd, 0)
        self.assertLess(self.scan(1), 0)

    def test_new_programmed_ff_in_erased_area_is_rejected(self):
        self.assertEqual(self.scan(), 0)
        self.lib.model_word(4, 0xffffffff, 0xffffffff, 0)
        self.assertLess(self.scan(1), 0)

    def test_unstable_programmed_reads_are_rejected(self):
        self.lib.model_word(0, 1, 2, 0)
        self.lib.model_glitch(1)
        self.assertLess(self.scan(), 0)

    def test_error_timeout_and_incomplete_references_fail_closed(self):
        self.lib.model_status(0x41)
        self.assertLess(self.scan(), 0)
        self.lib.model_status(0)
        self.lib.model_time(45001)
        self.assertLess(self.scan(), 0)
        self.lib.model_time(0)
        self.assertLess(self.scan(1), 0)
        self.assertEqual(self.lib.model_bad_commands(), 0)

    def test_data_alias_and_two_kib_nonmain(self):
        for address, read_address, size in [(0x41d00000, 0x41e00000, 16384),
                                             (0x41c00000, 0x41c00000, 2048)]:
            with self.subTest(address=hex(address)):
                self.data.write_bytes(b'')
                self.mask.write_bytes(b'')
                self.lib.model_init(address, size)
                self.lib.model_word(size // 8 - 1, 0x12345678, 0xabcdef01, 0)
                arguments = (address, read_address, size, str(self.data).encode(),
                             str(self.mask).encode())
                self.assertEqual(self.lib.FlashRegion(*arguments, 0), 0)
                self.assertEqual(len(self.mask.read_bytes()), size // 8)
                self.assertEqual(self.lib.FlashRegion(*arguments, 1), 0)
                self.assertEqual(self.lib.model_blank_reads(), 0)

    def test_complete_main_geometry_covered(self):
        self.lib.model_init(0, 0x80000)
        self.lib.model_word(0xffff, 0x01020304, 0x05060708, 0)
        self.assertEqual(self.scan(size=0x80000), 0)
        self.assertEqual(len(self.mask.read_bytes()), 65536)
        self.assertEqual(self.mask.read_bytes()[-1], 0)
        self.assertEqual(self.scan(1, size=0x80000), 0)
        self.assertEqual(self.lib.model_blank_reads(), 0)
