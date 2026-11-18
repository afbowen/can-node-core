"""Native provisioning plan binding and safety stops, without target access."""
import contextlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from paths import ROOT, BUILD, EXAMPLE
from fixtures import nonmain
sys.path.insert(0, str(ROOT / 'tools'))
import commission as review
import commission_uniflash as native


def helper(directory):
    code = b'\xfe\xe7\x00\xbf'
    header = struct.pack('<16sHHIIIIIHHHHHH', b'\x7fELF\x01\x01\x01' + bytes(9),
                         2, 40, 1, 0x20211001, 52, 0, 0, 52, 32, 1, 0, 0, 0)
    segment = struct.pack('<8I', 1, 84, 0x20211000, 0x20211000, 4, 4, 5, 4)
    (directory / 'blank_check.elf').write_bytes(header + segment + code)
    (directory / 'blank_check.bin').write_bytes(code)


class UniFlashTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.snapshot = self.root / 'snapshot'
        self.snapshot.mkdir()
        self.plan = self.root / 'plan'
        helper(self.snapshot)
        schema = (BUILD / 'nonmain-baseline/bcr.bin').read_bytes()
        factory = bytearray(b'\xff' * 128)
        struct.pack_into('<I', factory, 0x18, 0x40801200)
        nmap = bytearray(b'\x01' * 128)
        nmap[:23] = bytes(23)
        nmap[32:43] = bytes(11)
        self.original = {'main.bin': b'\xff' * 0x80000, 'main.blank': b'\x01' * 65536,
                         'data.bin': b'\xff' * 0x4000, 'data.blank': b'\x01' * 2048,
                         'nonmain.bin': nonmain(schema), 'nonmain.blank': bytes(nmap),
                         'factory.bin': bytes(factory)}
        for name, data in self.original.items():
            (self.snapshot / name).write_bytes(data)
        self.board = json.loads((EXAMPLE / 'board/commission.json').read_text())
        info = {'format': 2, 'programmer': 'uniflash', 'board': self.board,
                'probe': 'MG000001', 'secstatus': 1, 'blank_status': [3] * 256,
                'helper_sha256': {n: review.sha((self.snapshot / n).read_bytes())
                                  for n in ('blank_check.elf', 'blank_check.bin')},
                'files': {n: review.sha(b) for n, b in self.original.items()}}
        review.write_json(self.snapshot / 'snapshot.json', info)

    def make_plan(self):
        with contextlib.redirect_stdout(io.StringIO()):
            review.plan(self.snapshot, self.plan, BUILD / 'boot.bin', BUILD / 'app.bin',
                        BUILD / 'nonmain-baseline/bcr.bin', self.board)
        return review.sha((self.plan / 'plan.json').read_bytes())

    def test_ram_diagnostic_rejects_flash_load_or_binary_difference(self):
        native.validate_helper(self.snapshot)
        path = self.snapshot / 'blank_check.elf'
        elf = bytearray(path.read_bytes())
        struct.pack_into('<II', elf, 52 + 8, 0, 0)
        path.write_bytes(elf)
        with self.assertRaisesRegex(ValueError, 'non-SRAM'):
            native.validate_helper(self.snapshot)
        helper(self.snapshot)
        (self.snapshot / 'blank_check.bin').write_bytes(b'\x00' * 4)
        with self.assertRaisesRegex(ValueError, 'differs'):
            native.validate_helper(self.snapshot)

    def test_native_plan_binds_programmer_and_journal_has_no_erase(self):
        approval = self.make_plan()
        manifest, states = review.load_plan(self.plan, approval)
        self.assertEqual(manifest['programmer'], 'uniflash')
        self.assertEqual(manifest['writes'][4]['length'], 64)
        self.assertEqual(manifest['writes'][4]['erase_sectors'], [])
        self.assertEqual(states[5]['data.blank'][0x3800 // 8:], bytes(8) + b'\x01' * 248)
        self.assertEqual(states[5]['nonmain.bin'], self.original['nonmain.bin'])
        self.assertEqual(manifest['writes'][-1]['address'], '0x41c00000')
        self.assertEqual(manifest['writes'][-1]['length'], 1024)
        self.assertEqual(manifest['writes'][-1]['erase_sectors'], ['0x41c00000'])
        self.assertEqual(states[6]['nonmain.bin'][1024:], self.original['nonmain.bin'][1024:])

    def test_helper_change_after_inspection_rejects_plan(self):
        (self.snapshot / 'blank_check.bin').write_bytes(b'\x00' * 4)
        with self.assertRaises(ValueError):
            self.make_plan()

    def test_nonmain_otp_contents_never_enter_programming_payload(self):
        otp = bytes(range(256)) * 4
        self.original['nonmain.bin'] = self.original['nonmain.bin'][:1024] + otp
        (self.snapshot / 'nonmain.bin').write_bytes(self.original['nonmain.bin'])
        info = json.loads((self.snapshot / 'snapshot.json').read_text())
        info['files']['nonmain.bin'] = review.sha(self.original['nonmain.bin'])
        review.write_json(self.snapshot / 'snapshot.json', info)
        approval = self.make_plan()
        _, states = review.load_plan(self.plan, approval)
        self.assertEqual((self.plan / 'nonmain-proposed.bin').stat().st_size, 1024)
        self.assertEqual(states[-1]['nonmain.bin'][1024:], otp)

    def test_nonmain_payload_including_otp_is_rejected_before_target_access(self):
        approval = self.make_plan()
        path = self.plan / 'nonmain-proposed.bin'
        path.write_bytes(path.read_bytes() + b'\xff' * 1024)
        with patch.object(native, 'run_native') as runner:
            with self.assertRaises(ValueError):
                review.program(self.plan, 'MG000001', approval, True)
            runner.assert_not_called()

    def test_helper_change_after_review_prevents_hardware_access(self):
        approval = self.make_plan()
        (self.plan / 'blank_check.bin').write_bytes(b'\x00' * 4)
        with patch.object(native, 'run_native') as runner:
            with self.assertRaises(ValueError):
                review.program(self.plan, 'MG000001', approval, True)
            runner.assert_not_called()

    def test_native_program_requires_approval_probe_and_nonmain_gate(self):
        approval = self.make_plan()
        with patch.object(native, 'run_native') as runner:
            for probe, digest, allow in [('OTHER', approval, True),
                                          ('MG000001', approval, False),
                                          ('MG000001', '0' * 64, True)]:
                with self.assertRaises(ValueError):
                    review.program(self.plan, probe, digest, allow)
            runner.assert_not_called()

    def test_unexpected_blank_occupancy_stops_before_next_stage(self):
        approval = self.make_plan()
        _, states = review.load_plan(self.plan, approval)

        def run(probe, helper_dir, output, operation, extra=()):
            self.assertEqual(int(extra[-1]), 0)
            review.write_references(output / 'before', states[0])
            review.write_references(output / 'after', states[1])
            path = output / 'after/main.blank'
            data = bytearray(path.read_bytes())
            data[-1] = 0  # Unexpected occupied FF word outside the write scope.
            path.write_bytes(data)
            for name in ('before', 'after'):
                (output / name / 'secstatus.bin').write_bytes(struct.pack('<I', 1))
                (output / name / 'dhcsr.bin').write_bytes(struct.pack('<I', 0x20003))
            return 'STAGE VERIFIED: 0\n'

        with patch.object(native, 'run_native', side_effect=run) as runner:
            with self.assertRaisesRegex(ValueError, 'complete-state'):
                review.program(self.plan, 'MG000001', approval, True)
            self.assertEqual(runner.call_count, 1)


if __name__ == '__main__':
    unittest.main()
