"""Commissioning safety gates and staged writes, without USB/CAN or target access."""
import contextlib
import io
import json
from pathlib import Path
import re
import shlex
import struct
import sys
import subprocess
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from paths import ROOT, BUILD, SUPPORT, EXAMPLE
sys.path.insert(0, str(ROOT / 'tools'))
import commission as c


class CommissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.snapshot = self.root / 'snapshot'
        self.snapshot.mkdir()
        self.output = self.root / 'plan'
        schema = (BUILD / 'nonmain-baseline/bcr.bin').read_bytes()
        factory = bytearray(b'\xff' * 128)
        struct.pack_into('<I', factory, 0x18, 0x40801200)
        self.original = {'main.bin': b'\xff' * 0x80000, 'data.bin': b'\xff' * 0x4000,
                         'nonmain.bin': schema.ljust(2048, b'\xff'), 'factory.bin': bytes(factory)}
        self.board = json.loads((EXAMPLE / 'board/commission.json').read_text())
        self.info = {'board': self.board, 'probe': '822001368', 'secstatus': 4, 'blank_status': [3] * 256,
                     'files': {n: c.sha(v) for n, v in self.original.items()}}
        self.save_snapshot()

    def save_snapshot(self):
        for name, data in self.original.items():
            (self.snapshot / name).write_bytes(data)
        self.info['files'] = {n: c.sha(v) for n, v in self.original.items()}
        c.write_json(self.snapshot / 'snapshot.json', self.info)

    def make_plan(self):
        with contextlib.redirect_stdout(io.StringIO()):
            c.plan(self.snapshot, self.output, BUILD / 'boot.bin',
                   BUILD / 'app.bin', BUILD / 'nonmain-baseline/bcr.bin', self.board)
        return c.sha((self.output / 'plan.json').read_bytes())

    def test_board_profile_and_artifact_selection(self):
        for key, value in [('device', 'MSPM0G3507'), ('layout', 'other'),
                           ('node', 0), ('node', True), ('boot_sha256', 'unknown')]:
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    c.validate_board(dict(self.board, **{key: value}))
        other = dict(self.board, name='Another board')
        with self.assertRaisesRegex(ValueError, 'different board'):
            c.plan(self.snapshot, self.output, BUILD / 'boot.bin', BUILD / 'app.bin',
                   BUILD / 'nonmain-baseline/bcr.bin', other)
        self.board['boot_sha256'] = '0' * 64
        self.info['board'] = self.board
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'CSC differs'):
            self.make_plan()

    def test_displayed_scope_must_match_programmed_scope(self):
        self.make_plan()
        manifest = json.loads((self.output / 'plan.json').read_text())
        manifest['build_id'] = 999
        c.write_json(self.output / 'plan.json', manifest)
        with self.assertRaisesRegex(ValueError, 'inconsistent'):
            c.load_plan(self.output)
        manifest['build_id'] = 1
        manifest['writes'][0]['address'] = '0x40000'
        c.write_json(self.output / 'plan.json', manifest)
        with self.assertRaisesRegex(ValueError, 'Review scope'):
            c.load_plan(self.output)

    def test_jlink_log_gate_rejects_wrong_probe_voltage_and_missing_verification(self):
        for serial, voltage, verifies in [('999999', '3.300', 0),
                                          ('822001368', '0.000', 0),
                                          ('822001368', '3.300', 1)]:
            log = f'S/N: {serial}\nVTref={voltage}V\n'
            result = SimpleNamespace(stdout=log, stderr='', check_returncode=lambda: None)
            with patch.object(c.subprocess, 'run', return_value=result):
                with self.assertRaises(ValueError):
                    c.run_jlink('822001368', self.root / f'bad-{serial}-{voltage}-{verifies}',
                                [], '', verifies)
        result = SimpleNamespace(stdout='S/N: 822001368\nVTref=3.300V\n', stderr='',
                                 check_returncode=lambda: None)
        with patch.object(c.subprocess, 'run', return_value=result) as runner:
            c.run_jlink('822001368', self.root / 'good', ['h'], '')
            argv = runner.call_args.args[0]
            self.assertEqual(argv[argv.index('-USB') + 1], '822001368')

    def test_jlink_timeout_retains_log_and_never_retries(self):
        directory = self.root / 'timeout'
        with patch.object(c.subprocess, 'run', side_effect=subprocess.TimeoutExpired(
                'JLinkExe', 120, output=b'partial log', stderr=b' detail')) as runner:
            with self.assertRaises(subprocess.TimeoutExpired):
                c.run_jlink('822001368', directory, [], '')
            self.assertEqual(runner.call_count, 1)
        self.assertIn('partial log detail', (directory / 'jlink.log').read_text())

    def test_exact_scope_and_initial_record(self):
        approval = self.make_plan()
        manifest, states = c.load_plan(self.output, approval)
        self.assertEqual([s['address'] for s in manifest['writes']],
                         ['0x0', '0x40000', '0x44000', '0x4000', '0x41d03800', '0x41c00000'])
        self.assertEqual(len((self.output / 'journal-record.bin').read_bytes()), 64)
        self.assertEqual(states[-1]['data.bin'][:0x3800], self.original['data.bin'][:0x3800])
        self.assertEqual(states[-1]['data.bin'][0x3840:], b'\xff' * (0x4000 - 0x3840))
        self.assertEqual(states[-1]['factory.bin'], self.original['factory.bin'])
        changes = {i for i, (a, b) in enumerate(zip(states[0]['nonmain.bin'], states[-1]['nonmain.bin'])) if a != b}
        self.assertLessEqual(changes, set(range(24, 28)) | set(range(180, 184)))
        for index, (_, name, address) in enumerate(c.STAGES):
            with self.subTest(stage=index):
                if address < 0x80000:
                    length = (self.output / name).stat().st_size
                    for region in c.REGIONS:
                        if region != 'main.bin':
                            self.assertEqual(states[index][region], states[index + 1][region])
                    self.assertEqual(states[index]['main.bin'][:address], states[index + 1]['main.bin'][:address])
                    self.assertEqual(states[index]['main.bin'][address + length:], states[index + 1]['main.bin'][address + length:])

    def test_rejects_working_board_before_creating_plan(self):
        self.original['main.bin'] = b'\0' + self.original['main.bin'][1:]
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'not empty'):
            self.make_plan()
        self.assertFalse(self.output.exists())

    def test_all_ones_with_programmed_ecc_is_rejected(self):
        self.info['blank_status'][8] = 0x21
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'ECC occupancy'):
            self.make_plan()

    def test_rejects_wrong_geometry_mapping_and_journal(self):
        for change in ('geometry', 'mapping', 'journal'):
            with self.subTest(change=change):
                original, info = dict(self.original), dict(self.info)
                if change == 'geometry':
                    self.original['factory.bin'] = bytes(128)
                elif change == 'mapping':
                    self.info['secstatus'] = 0x1405
                else:
                    self.original['data.bin'] = b'\xff' * 0x3800 + bytes(2048)
                self.save_snapshot()
                with self.assertRaises(ValueError):
                    self.make_plan()
                self.original, self.info = original, info

    def test_changed_artifact_guard_or_approval_is_rejected(self):
        approval = self.make_plan()
        with self.assertRaises(ValueError):
            c.load_plan(self.output, '0' * 64)
        app = self.output / 'app.bin'
        saved = app.read_bytes()
        app.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, 'artifact changed'):
            c.load_plan(self.output, approval)
        app.write_bytes(saved)
        manifest = json.loads((self.output / 'plan.json').read_text())
        key = next(iter(manifest['helpers']))
        manifest['helpers'][key] = '0' * 64
        c.write_json(self.output / 'plan.json', manifest)
        with self.assertRaisesRegex(ValueError, 'Tool/guard changed'):
            c.load_plan(self.output)

    def test_modified_journal_or_nonmain_is_rejected_even_with_updated_hash(self):
        self.make_plan()
        for name in ('journal-record.bin', 'nonmain-proposed.bin'):
            with self.subTest(name=name):
                path = self.output / name
                original = path.read_bytes()
                path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
                manifest = json.loads((self.output / 'plan.json').read_text())
                manifest['files'][name] = c.sha(path.read_bytes())
                c.write_json(self.output / 'plan.json', manifest)
                with self.assertRaises(ValueError):
                    c.load_plan(self.output)
                path.write_bytes(original)
                manifest['files'][name] = c.sha(original)
                c.write_json(self.output / 'plan.json', manifest)

    def test_original_guard_and_reset_body_are_retained(self):
        for bootstrap in (False, True):
            guard = c.programming_guard(bootstrap, (BUILD / 'boot.bin').read_bytes())
            original = (SUPPORT / 'flash_guard.JLinkScript').read_text().replace(
                'HandleBeforeFlashProg', 'OriginalFlashGuard')
            self.assertIn(original, guard)
            self.assertEqual(guard.count('ResetCount = 1;'), 1)
            self.assertIn('if (ResetCount != 0)', guard)
            self.assertIn('0xFFFFFFFE' if bootstrap else '0x0000170C', guard)
            self.assertIn('JLINK_MEM_ReadU32(0x400B2048) != 4', guard)
            self.assertIn('int HandleBeforeFlashProg(void) { return CheckProgrammingState(); }', guard)

    def test_missing_verification_and_error_status_stop(self):
        for log in ('Failed prepare script file', 'Error: Cannot connect', 'Verify successful.\n'):
            with self.subTest(log=log):
                with self.assertRaises(ValueError):
                    c.check_log(log, 8)
        c.check_log('Verify successful.\n' * 8, 8)
        with self.assertRaises(ValueError):
            c.blank_status('400CE3D0 = 00000003\n' * 255)
        with self.assertRaises(ValueError):
            c.blank_status('400CE3D0 = 00000001\n' * 256)
        with self.assertRaises(ValueError):
            c.check_blank([0x21] * 256, True)

    def test_program_requires_explicit_approval_and_probe_binding(self):
        approval = self.make_plan()
        with patch.object(c, 'run_jlink') as runner:
            with self.assertRaises(ValueError):
                c.program(self.output, '822001368', None, True)
            for probe, permission in (('999999', True), ('822001368', False)):
                with self.assertRaises(ValueError):
                    c.program(self.output, probe, approval, permission)
            runner.assert_not_called()

    def simulate_program(self, fault=None):
        approval = self.make_plan()
        hardware = dict(self.original)
        writes = []

        def inspect(probe, directory, board):
            directory.mkdir(parents=True)
            for name, data in hardware.items():
                (directory / name).write_bytes(data)
            (directory / 'secstatus.bin').write_bytes(struct.pack('<I', 4))
            (directory / 'dhcsr.bin').write_bytes(struct.pack('<I', 0x30003))
            occupied = hardware['data.bin'][0x3800:0x3840] != b'\xff' * 64
            statuses = [0x21] * 8 + [3] * 248 if occupied else [3] * 256
            if fault == 'padding-ecc' and occupied:
                statuses[8] = 0x21
            c.write_json(directory / 'snapshot.json', {'secstatus': 4, 'blank_status': statuses})

        def runner(probe, directory, commands, script, verifies):
            self.assertLess(commands.index('exec SetEnableMemCache = 0'), commands.index('connect'))
            self.assertEqual(commands.count('r'), 1)
            self.assertNotIn('g', commands)
            self.assertFalse(any(re.match(r'(?i)erase|w[1248] ', cmd) for cmd in commands))
            loads = [cmd for cmd in commands if cmd.startswith('loadfile')]
            self.assertEqual(len(loads), 1)
            self.assertEqual(verifies, 8)
            for command in commands:
                parts = shlex.split(command)
                if parts[0] == 'verifybin':
                    address = int(parts[2], 16)
                    region = next(name for name, (base, _) in c.REGIONS.items() if base == address)
                    self.assertEqual(Path(parts[1]).read_bytes(), hardware[region])
                elif parts[0] == 'loadfile':
                    self.assertEqual(parts[3], 'noreset')
                    address = int(parts[2], 16)
                    data = Path(parts[1]).read_bytes()
                    if address < 0x80000:
                        region, offset = 'main.bin', address
                    elif address == c.JOURNAL:
                        region, offset = 'data.bin', 0x3800
                        self.assertEqual(len(data), 64)
                    else:
                        self.assertEqual(address, 0x41c00000)
                        region, offset = 'nonmain.bin', 0
                    updated = bytearray(hardware[region])
                    updated[offset:offset + len(data)] = data
                    hardware[region] = bytes(updated)
                    writes.append(address)
                    if fault == 'unexpected-write' and len(writes) == 1:
                        hardware['data.bin'] = b'\0' + hardware['data.bin'][1:]
                elif parts[0] == 'savebin':
                    address = int(parts[2], 16)
                    if address == 0x400b2048:
                        data = struct.pack('<I', 0x405 if fault == 'execution' else 4)
                    elif address == 0xe000edf0:
                        data = struct.pack('<I', 0x30003)
                    else:
                        region = next(name for name, (base, _) in c.REGIONS.items() if base == address)
                        data = hardware[region]
                    Path(parts[1]).write_bytes(data)

        with patch.object(c, 'inspect', side_effect=inspect), patch.object(c, 'run_jlink', side_effect=runner):
            with contextlib.redirect_stdout(io.StringIO()):
                if fault:
                    with self.assertRaises((ValueError, AssertionError)):
                        c.program(self.output, '822001368', approval, True)
                else:
                    c.program(self.output, '822001368', approval, True)
        return writes, hardware

    def test_full_staged_program_verifies_before_advancing(self):
        writes, hardware = self.simulate_program()
        self.assertEqual(writes, [0, 0x40000, 0x44000, 0x4000, c.JOURNAL, 0x41c00000])
        self.assertEqual(hardware['factory.bin'], self.original['factory.bin'])

    def test_unexpected_write_prevents_second_stage(self):
        writes, _ = self.simulate_program('unexpected-write')
        self.assertEqual(writes, [0])

    def test_unexpected_execution_prevents_second_stage(self):
        writes, _ = self.simulate_program('execution')
        self.assertEqual(writes, [0])

    def test_nonblank_padding_prevents_nonmain_provisioning(self):
        writes, _ = self.simulate_program('padding-ecc')
        self.assertEqual(writes[-1], c.JOURNAL)
        self.assertNotIn(0x41c00000, writes)


if __name__ == '__main__':
    unittest.main()
