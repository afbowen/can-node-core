"""Boot observation must reject raw errors and a reboot during echo testing."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

import can

from paths import ROOT, BUILD, SUPPORT
sys.path.insert(0, str(SUPPORT))
import test_boot_can as host


class BootObservationTests(unittest.TestCase):
    def observe(self, inject_error=False, final_boot=43):
        channel = str(uuid.uuid4())
        bus_factory = can.Bus
        session = Mock()
        calls = 0

        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            injector = stack.enter_context(bus_factory(interface='virtual', channel=channel))

            def ping():
                nonlocal calls
                calls += 1
                if inject_error and calls == 1:
                    injector.send(can.Message(arbitration_id=4, is_error_frame=True,
                                              is_extended_id=False, data=bytes(8)))
                return SimpleNamespace(pending=False,
                    boot_id=43 if calls == 1 else final_boot, uptime=20 + calls)

            def echo(channel, count, timeout, report):
                report['exchanges'] = [{} for _ in range(count)]
                report['result'] = 'PASS'

            session.ping.side_effect = ping
            report = Path(directory) / 'report.json'
            stack.enter_context(patch.object(sys, 'argv', [
                'test_boot_can.py', '--image', str(BUILD / 'app.bin'), '--boot-id', '43', '--seconds', '0.01',
                '--report', str(report)]))
            stack.enter_context(patch.object(host.can, 'Bus', side_effect=lambda **kwargs:
                bus_factory(interface='virtual', channel=channel)))
            stack.enter_context(patch.object(host, 'FlashSession', return_value=session))
            stack.enter_context(patch.object(host, 'interface_status', return_value={
                'linkinfo': {'info_xstats': {}}, 'stats64': {}}))
            stack.enter_context(patch.object(host, 'run_test', side_effect=echo))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            if inject_error:
                with self.assertRaisesRegex(RuntimeError, 'CAN error frames observed'):
                    host.main()
            elif final_boot != 43:
                with self.assertRaisesRegex(RuntimeError, 'Unexpected final boot'):
                    host.main()
            else:
                host.main()
            return json.loads(report.read_text())

    def test_raw_error_during_ping_fails_with_unchanged_counters(self):
        report = self.observe(inject_error=True)
        self.assertEqual(report['result'], 'FAIL')
        self.assertEqual(report['can_error_frames'][0]['arbitration_id'], '0x4')

    def test_boot_change_after_echo_overrides_echo_pass(self):
        report = self.observe(final_boot=44)
        self.assertEqual(len(report['exchanges']), 20)
        self.assertEqual(report['result'], 'FAIL')
        self.assertEqual(report['final_boot']['boot_id'], 44)

    def test_same_confirmed_boot_without_errors_passes(self):
        report = self.observe()
        self.assertEqual(report['result'], 'PASS')
        self.assertEqual(report['final_boot']['boot_id'], 43)
        self.assertEqual(report['can_error_frames'], [])


if __name__ == '__main__':
    unittest.main()
