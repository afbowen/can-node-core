"""The local test must reject raw CAN errors even when counters stay unchanged."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

import can

from paths import ROOT, BUILD, SUPPORT
sys.path.insert(0, str(SUPPORT))
import test_can_update as host


class HostTransportTests(unittest.TestCase):
    def run_interruption(self, inject_error):
        channel = str(uuid.uuid4())
        bus_factory = can.Bus
        session = Mock()
        session.image = bytes(448)
        session.cmd_id, session.data_id = 0x601, 0x641
        session.ping.return_value = SimpleNamespace(pending=False, boot_id=12, uptime=20)
        session.response.side_effect = [(0, 0), (0, 224)]

        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            injector = stack.enter_context(bus_factory(interface='virtual', channel=channel))

            def send(command_id, data):
                if inject_error and data[0] == host.Command.BEGIN:
                    injector.send(can.Message(arbitration_id=4, is_error_frame=True,
                                              is_extended_id=False, data=bytes(8)))

            session.send.side_effect = send
            report = Path(directory) / 'report.json'
            image = Path(directory) / 'image.bin'
            image.write_bytes(session.image)
            stack.enter_context(patch.object(sys, 'argv', [
                'test_can_update.py', 'interrupt', str(image), '--report', str(report)]))
            stack.enter_context(patch.object(host.can, 'Bus', side_effect=lambda **kwargs:
                bus_factory(interface='virtual', channel=channel)))
            stack.enter_context(patch.object(host, 'FlashSession', return_value=session))
            stack.enter_context(patch.object(host, 'interface_status', return_value={
                'linkinfo': {'info_xstats': {}}, 'stats64': {}}))
            stack.enter_context(patch.object(host.subprocess, 'run', return_value=
                SimpleNamespace(stdout='', stderr='')))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            if inject_error:
                with self.assertRaisesRegex(RuntimeError, 'CAN error frames observed'):
                    host.main()
            else:
                host.main()
            return json.loads(report.read_text())

    def test_unchanged_counters_do_not_hide_error_frame(self):
        report = self.run_interruption(True)
        self.assertEqual(report['result'], 'FAIL')
        self.assertEqual(report['can_error_frames'][0]['arbitration_id'], '0x4')
        self.assertEqual(report['can_error_frames'][0]['data'], '00' * 8)

    def test_no_error_frame_passes(self):
        report = self.run_interruption(False)
        self.assertEqual(report['result'], 'PASS')
        self.assertEqual(report['can_error_frames'], [])

    def run_service_watchdog(self, started=True, recovered=True, inject_error=False):
        channel = str(uuid.uuid4())
        bus_factory = can.Bus
        session = Mock()
        before = SimpleNamespace(pending=False, boot_id=12, uptime=20)
        trial = SimpleNamespace(pending=started, boot_id=13, uptime=0)
        fallback = SimpleNamespace(pending=False, boot_id=14 if recovered else 13, uptime=2)
        session.ping.side_effect = [before, trial, trial, fallback]

        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            injector = stack.enter_context(bus_factory(interface='virtual', channel=channel))
            if inject_error:
                session.transfer.side_effect = lambda: injector.send(can.Message(
                    arbitration_id=4, is_error_frame=True, is_extended_id=False, data=bytes(8)))
            report = Path(directory) / 'report.json'
            image = Path(directory) / 'image.bin'
            image.write_bytes(bytes(448))
            stack.enter_context(patch.object(sys, 'argv', [
                'test_can_update.py', 'service-watchdog', str(image), '--report', str(report)]))
            stack.enter_context(patch.object(host.can, 'Bus', side_effect=lambda **kwargs:
                bus_factory(interface='virtual', channel=channel)))
            stack.enter_context(patch.object(host, 'FlashSession', return_value=session))
            stack.enter_context(patch.object(host, 'interface_status', return_value={
                'linkinfo': {'info_xstats': {}}, 'stats64': {}}))
            stack.enter_context(patch.object(host.subprocess, 'run', return_value=
                SimpleNamespace(stdout='', stderr='')))
            # Keep real virtual-bus listener scheduling, without an eight-second wait.
            stack.enter_context(patch.object(host, 'time', SimpleNamespace(
                time=time.time, sleep=lambda seconds: time.sleep(min(seconds, 0.01)))))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            if not started or not recovered or inject_error:
                with self.assertRaises(RuntimeError):
                    host.main()
            else:
                host.main()
            session.confirm.assert_not_called()
            return json.loads(report.read_text())

    def test_service_watchdog_requires_trial_then_confirmed_fallback(self):
        report = self.run_service_watchdog()
        self.assertEqual(report['result'], 'PASS')
        self.assertEqual(len(report['service_trial_pings']), 2)
        self.assertEqual(report['watchdog_recovery_boot']['boot_id'], 14)

    def test_service_watchdog_rejects_missing_pending_trial(self):
        self.assertEqual(self.run_service_watchdog(started=False)['result'], 'FAIL')

    def test_service_watchdog_rejects_missing_fallback_reset(self):
        self.assertEqual(self.run_service_watchdog(recovered=False)['result'], 'FAIL')

    def test_service_watchdog_preserves_raw_error_rejection(self):
        report = self.run_service_watchdog(inject_error=True)
        self.assertEqual(report['result'], 'FAIL')
        self.assertEqual(report['can_error_frames'][0]['arbitration_id'], '0x4')
