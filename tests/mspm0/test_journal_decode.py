"""Forensic decoder agrees with the production C loader, including wrap/tears."""
import ctypes as C
import struct
import sys
import unittest
import zlib

from paths import SUPPORT
sys.path.insert(0, str(SUPPORT))
from decode_journal import decode, NONE
from test_storage import LIB, State, array


def record(generation, boot_id=22, phase=0, candidate=NONE):
    body = struct.pack('<14I', generation, boot_id, 10616, 20280, 123, 456,
                       3, 1, 0, candidate, phase, 0, 0, 0)
    return body + struct.pack('<II', zlib.crc32(body), 0x414d4a31)


class JournalDecodeTests(unittest.TestCase):
    def compare_loader(self, raw):
        LIB.model_reset()
        LIB.model_seed_journal(array(raw))
        state = State()
        loaded = LIB.model_load(C.byref(state))
        decoded = decode(raw)
        self.assertEqual(bool(decoded['latest']), loaded)
        if loaded:
            latest = decoded['latest']
            self.assertEqual(latest['generation'], state.generation)
            self.assertEqual(latest['boot_id'], state.boot_id)
            self.assertEqual(latest['confirmed'], state.confirmed)
            self.assertEqual(latest['attempts'], list(state.attempts))
        return decoded

    def test_wrap_and_physical_order_match_production(self):
        raw = b''.join(record(g) for g in (0xfffffffe, 0xffffffff, 0, 1))
        decoded = self.compare_loader(raw.ljust(2048, b'\xff'))
        self.assertEqual(decoded['latest']['generation'], 1)
        self.assertEqual(len(decoded['records']), 4)

    def test_torn_commit_and_bad_crc_cannot_supersede_confirmation(self):
        committed = record(100)
        torn = record(101)[:60] + b'\xff' * 4
        corrupt = bytearray(record(102))
        corrupt[4] ^= 1
        decoded = self.compare_loader((committed + torn + corrupt).ljust(2048, b'\xff'))
        self.assertEqual(decoded['latest']['generation'], 100)
        self.assertEqual(len(decoded['records']), 1)

    def test_valid_crc_with_inconsistent_phase_is_rejected(self):
        invalid = record(101, phase=2, candidate=NONE)
        decoded = self.compare_loader((record(100) + invalid).ljust(2048, b'\xff'))
        self.assertEqual(decoded['latest']['generation'], 100)

    def test_no_valid_record_does_not_claim_erased_flash(self):
        for raw in (b'\xff' * 2048, b'\x00' * 2048):
            decoded = self.compare_loader(raw)
            self.assertIsNone(decoded['latest'])
            self.assertEqual(len(decoded['invalid_record_addresses']), 32)
            self.assertNotIn('blank', decoded)

    def test_wrong_dump_length_is_rejected(self):
        with self.assertRaises(ValueError):
            decode(record(1))


if __name__ == '__main__':
    unittest.main()
