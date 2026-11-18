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
from fixtures import nonmain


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
                         'nonmain.bin': nonmain(schema), 'factory.bin': bytes(factory)}
        self.original['main.blank'] = b'\x01' * 65536
        self.original['data.blank'] = b'\x01' * 2048
        nmap = bytearray(b'\x01' * 256)
        nmap[:23] = bytes(23)
        nmap[32:43] = bytes(11)
        self.original['nonmain.blank'] = bytes(nmap)
        self.board = json.loads((EXAMPLE / 'board/commission.json').read_text())
        self.info = {'format': 2, 'board': self.board, 'probe': '822001368', 'secstatus': 1, 'blank_status': [3] * 256,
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

    def test_factory_status_one_is_read_only_valid_input(self):
        self.info['secstatus'] = 1
        self.save_snapshot()
        self.make_plan()
        self.assertEqual(c.load_plan(self.output)[0]['node'], 1)

    def test_factory_plan_rejects_csc_enabled_or_ambiguous_security_states(self):
        for state in (0, 4, 5, 0x401, 0x1001):
            with self.subTest(state=state):
                self.info['secstatus'] = state
                self.save_snapshot()
                with self.assertRaisesRegex(ValueError, 'Factory provisioning requires'):
                    self.make_plan()
                self.assertFalse(self.output.exists())

    def test_factory_qualification_is_read_only_and_requires_success_marker(self):
        def runner(probe, directory, commands, script):
            self.assertIn('exec DisableFlashDL', commands)
            self.assertEqual(commands.count('r'), 1)
            self.assertFalse(any(cmd.startswith(('loadfile', 'erase', 'w4 ', 'g')) for cmd in commands))
            self.assertIn('int HandleBeforeFlashProg(void) { return -1; }', script)
            return 'FACTORY RESET QUALIFIED\n'
        with patch.object(c, 'run_jlink', side_effect=runner):
            with contextlib.redirect_stdout(io.StringIO()):
                c.qualify_factory('822001368', self.root / 'qualify', BUILD / 'boot.bin')
        with patch.object(c, 'run_jlink', return_value=''):
            with self.assertRaisesRegex(ValueError, 'did not complete'):
                c.qualify_factory('822001368', self.root / 'incomplete', BUILD / 'boot.bin')

    def test_programmed_ff_main_is_not_a_fresh_board(self):
        self.original['main.blank'] = b'\0' + self.original['main.blank'][1:]
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'not empty'):
            self.make_plan()

    def test_old_raw_snapshot_is_rejected(self):
        self.info.pop('format')
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'blank-aware'):
            self.make_plan()

    def test_bad_bsl_crc_stops_before_plan_creation(self):
        data = bytearray(self.original['nonmain.bin'])
        data[0x108] ^= 1
        self.original['nonmain.bin'] = bytes(data)
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'BSL'):
            self.make_plan()
        self.assertFalse(self.output.exists())

    def test_script_preflight_never_connects_to_mcu(self):
        calls = []
        def probe_only(probe, directory, commands, script, **kwargs):
            self.assertEqual(commands, ['ShowHWStatus'])
            self.assertTrue(kwargs['probe_only'])
            self.assertIn('HandleBeforeFlashProg', script)
            calls.append(directory.name)
        with patch.object(c, 'run_jlink', side_effect=probe_only):
            with contextlib.redirect_stdout(io.StringIO()):
                c.check_scripts('822001368', self.root / 'syntax', BUILD / 'boot.bin')
        self.assertEqual(calls, ['capture', 'factory-readonly', 'factory-blank', 'factory-installed', 'csc-repair'])

    def test_probe_only_accepts_disconnected_target_but_rejects_target_commands(self):
        result = SimpleNamespace(stdout='S/N: 822001368\nVTref=0.000V\n', stderr='',
                                 check_returncode=lambda: None)
        with patch.object(c.subprocess, 'run', return_value=result) as runner:
            c.run_jlink('822001368', self.root / 'probe-only', ['ShowHWStatus'], '', probe_only=True)
            self.assertEqual(runner.call_count, 1)
            with self.assertRaisesRegex(ValueError, 'ShowHWStatus only'):
                c.run_jlink('822001368', self.root / 'unsafe', ['connect'], '', probe_only=True)
            self.assertEqual(runner.call_count, 1)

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
        self.original['main.blank'] = b'\0' + self.original['main.blank'][1:]
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'not empty'):
            self.make_plan()
        self.assertFalse(self.output.exists())

    def test_all_ones_with_programmed_ecc_is_rejected(self):
        self.info['blank_status'][8] = 0x21
        mask = bytearray(self.original['data.blank'])
        mask[0x3800 // 8 + 8] = 0
        self.original['data.blank'] = bytes(mask)
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'Journal'):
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
                    self.original['data.blank'] = b'\x01' * (0x3800 // 8) + bytes(256)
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
        map_path = self.snapshot / 'main.blank'
        map_path.write_bytes(b'\x01')
        with self.assertRaisesRegex(ValueError, 'blank map'):
            c.read_regions(self.snapshot)
        map_path.write_bytes(b'\x02' * 65536)
        with self.assertRaisesRegex(ValueError, 'blank map'):
            c.read_regions(self.snapshot)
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

        def locate(address):
            if address < 0x80000:
                return 'main.bin', address
            if 0x41d00000 <= address < 0x41d04000:
                return 'data.bin', address - 0x41d00000
            self.assertTrue(0x41c00000 <= address < 0x41c00800)
            return 'nonmain.bin', address - 0x41c00000

        def runner(probe, directory, commands, script, verifies=0):
            if commands == ['ShowHWStatus']:
                if fault == 'voltage':
                    raise ValueError('Bad VTref')
                return 'probe OK'
            self.assertLess(commands.index('exec SetEnableMemCache = 0'), commands.index('connect'))
            self.assertEqual(commands.count('r'), 1)
            self.assertNotIn('g', commands)
            self.assertFalse(any(re.match(r'(?i)erase|w[1248] ', cmd) for cmd in commands))
            self.assertEqual(sum(cmd.startswith('loadfile') for cmd in commands), 1)
            self.assertEqual(verifies, 1)
            # Models the actual callbacks; the script itself is exercised in
            # test_jlink_flash.py with changing blank reads and real file I/O.
            if directory.name == 'nonmain' and isinstance(fault, tuple):
                region, offset = fault
                corrupted = bytearray(hardware[region])
                corrupted[offset] ^= 1
                hardware[region] = bytes(corrupted)
            self.assertEqual(c.read_regions(directory / 'expected-before'), hardware)
            for command in commands:
                parts = shlex.split(command)
                if parts[0] == 'loadfile':
                    self.assertEqual(parts[3], 'noreset')
                    address = int(parts[2], 16)
                    data = Path(parts[1]).read_bytes()
                    region, offset = locate(address)
                    updated = bytearray(hardware[region])
                    updated[offset:offset + len(data)] = data
                    hardware[region] = bytes(updated)
                    mask = bytearray(hardware[c.map_name(region)])
                    mask[offset // 8:(offset + len(data) + 7) // 8] = bytes((len(data) + 7) // 8)
                    hardware[c.map_name(region)] = bytes(mask)
                    writes.append(address)
                    if fault == 'unexpected-write' and len(writes) == 1:
                        hardware['data.bin'] = b'\0' + hardware['data.bin'][1:]
                        hardware['data.blank'] = b'\0' + hardware['data.blank'][1:]
                    if fault == 'padding-ecc' and address == c.JOURNAL:
                        mask = bytearray(hardware['data.blank'])
                        mask[0x3840 // 8] = 0
                        hardware['data.blank'] = bytes(mask)
                    self.assertEqual(c.read_regions(directory / 'expected-after'), hardware)
                elif parts[0] == 'verifybin':
                    region, offset = locate(int(parts[2], 16))
                    data = Path(parts[1]).read_bytes()
                    self.assertEqual(data, hardware[region][offset:offset + len(data)])
                elif parts[0] == 'savebin':
                    address = int(parts[2], 16)
                    if address == 0x400b2048:
                        data = struct.pack('<I', 0x405 if fault == 'execution' else 1)
                    elif address == 0xe000edf0:
                        data = struct.pack('<I', 0x30003)
                    else:
                        region, offset = locate(address)
                        data = hardware[region][offset:offset + int(parts[3], 16)]
                    Path(parts[1]).write_bytes(data)
            return 'PRESERVATION BEFORE OK\nPRESERVATION AFTER OK\n'

        with patch.object(c, 'run_jlink', side_effect=runner):
            with contextlib.redirect_stdout(io.StringIO()):
                if fault:
                    with self.assertRaises((ValueError, AssertionError)):
                        c.program(self.output, '822001368', approval, True)
                else:
                    c.program(self.output, '822001368', approval, True)
        return writes, hardware

    def test_bad_probe_voltage_prevents_any_target_download(self):
        writes, _ = self.simulate_program('voltage')
        self.assertEqual(writes, [])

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

    def test_both_boot_and_app_copies_and_journal_are_required_before_nonmain(self):
        for region, offset in [('main.bin', 0), ('main.bin', 0x40000),
                               ('main.bin', 0x4000), ('main.bin', 0x44000),
                               ('data.bin', 0x3800)]:
            with self.subTest(region=region, offset=hex(offset)):
                # Each run has its own plan and state sequence.
                self.output = self.root / f'plan-{region}-{offset:x}'
                writes, _ = self.simulate_program((region, offset))
                self.assertEqual(writes, [0, 0x40000, 0x44000, 0x4000, c.JOURNAL])
        self.assertNotIn(0x41c00000, writes)


if __name__ == '__main__':
    unittest.main()
