"""Exercise the client against a deterministic CAN target, without hardware."""
import contextlib
import io
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
import flash
from can_fw_update_protocol import Command, ResultCode, BLOCK_SIZE


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Target:
    """Model the protocol, including a reboot and optional dropped replies."""

    def __init__(self, clock):
        self.clock = clock
        self.queue = []
        self.boot_id = 100
        self.pending = False
        self.boot_at = None
        self.boot_started = 0
        self.committed = 0
        self.block_end = 0
        self.block_data = bytearray()
        self.image = bytearray()
        self.sent = []
        self.drop_once = set()
        self.silent_commands = set()
        self.fail_end = False
        self.fail_confirm = False
        self.skip_pending = False
        self.reboot_during_verify = False
        self.uptime_backwards = False
        self.old_pending_pings = 0
        self.data_delay = 0.05
        self.initial_uptime = 0
        self.transfer_active = False
        self.last_activity = 0
        self.drop_committed_block_replies = 0

    def reply(self, command, result=ResultCode.OK, value=None):
        if value is None:
            value = self.committed
        self.enqueue(command, struct.pack('<BBI', command, result, value))

    def enqueue(self, command, data):
        if command == Command.BLOCK and self.committed and self.drop_committed_block_replies:
            self.drop_committed_block_replies -= 1
            return
        if command in self.silent_commands:
            return
        if command in self.drop_once:
            self.drop_once.remove(command)
            return
        self.queue.append(flash.can.Message(
            arbitration_id=flash.STATUS_ID_BASE + 1,
            is_extended_id=False, data=data))

    def send(self, message, timeout):
        self.sent.append(message)
        if self.transfer_active and self.clock.now - self.last_activity >= 30:
            self.transfer_active = False
            self.committed = 0
        if message.arbitration_id == flash.DATA_ID_BASE + 1:
            self.last_activity = self.clock.now
            self.block_data.extend(message.data[1:])
            if len(self.block_data) == self.block_end - self.committed:
                self.image.extend(self.block_data)
                self.committed = self.block_end
                self.clock.sleep(self.data_delay)
                self.reply(Command.DATA)
            return
        command = Command(message.data[0])
        if command == Command.PING:
            if self.boot_at is not None and self.clock.now >= self.boot_at:
                self.boot_at = None
                self.boot_started = self.clock.now
                self.boot_id += 1
                self.pending = not self.skip_pending
            if self.pending:
                self.old_pending_pings += 1
                if self.reboot_during_verify and self.old_pending_pings > 1:
                    self.boot_id += 1
                    self.pending = False
            uptime = int(self.clock.now - self.boot_started) + self.initial_uptime
            if self.uptime_backwards and self.old_pending_pings > 1:
                uptime = 0
            self.enqueue(command, struct.pack('<BBIH', command, self.pending, self.boot_id, uptime))
        elif command == Command.BEGIN:
            self.transfer_active = True
            self.last_activity = self.clock.now
            self.reply(command)
        elif command == Command.BLOCK:
            offset, length = struct.unpack_from('<IH', message.data, 1)
            if not self.transfer_active:
                self.reply(command, ResultCode.BAD_STATE)
            elif offset != self.committed:
                self.reply(command, ResultCode.BAD_OFFSET)
            else:
                self.block_end = offset + length
                self.block_data = bytearray()
                self.last_activity = self.clock.now
                self.reply(command)
        elif command == Command.END:
            if self.fail_end:
                self.reply(command, ResultCode.CRC_ERROR)
            else:
                self.reply(command)
                self.transfer_active = False
                self.boot_at = self.clock.now + 1
        elif command == Command.CONFIRM:
            requested_boot = struct.unpack_from('<I', message.data, 1)[0]
            result = ResultCode.BAD_STATE if self.fail_confirm or requested_boot != self.boot_id else ResultCode.OK
            if result == ResultCode.OK:
                self.pending = False
            self.reply(command, result, self.boot_id)
        elif command == Command.ABORT:
            self.transfer_active = False

    def recv(self, timeout):
        if self.queue:
            return self.queue.pop(0)
        self.clock.sleep(timeout)
        return None

    def command_count(self, command):
        return sum(m.arbitration_id == flash.CMD_ID_BASE + 1 and m.data[0] == command for m in self.sent)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.target = Target(self.clock)
        self.image = bytes(range(256)) + b'partial last block'
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.session = None

    def run_session(self, **options):
        with patch.object(flash.time, 'monotonic', self.clock.monotonic), \
             patch.object(flash.time, 'sleep', self.clock.sleep), \
             contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            self.session = flash.FlashSession(self.target, 1, self.image, **options)
            self.session.run()

    def assert_failed_without_confirmation(self):
        self.assertEqual(self.session.status.state, flash.SessionState.FAILED)
        self.assertNotIn('Success;', self.stdout.getvalue())
        self.assertEqual(self.target.command_count(Command.CONFIRM), 0)

    def test_default_round_trip_and_confirmation(self):
        self.run_session()
        self.assertEqual(self.target.image, self.image)
        self.assertFalse(self.target.pending)
        self.assertEqual(self.session.status.state, flash.SessionState.COMPLETE)
        self.assertEqual(self.target.command_count(Command.CONFIRM), 1)
        self.assertIn('Success;', self.stdout.getvalue())
        self.assertIn(f'{len(self.image)}/{len(self.image)} bytes', self.stderr.getvalue())
        self.assertIn('Waiting for boot', self.stderr.getvalue())
        self.assertIn('Confirming', self.stderr.getvalue())

    def test_lost_data_ack_does_not_double_count(self):
        self.target.drop_once.add(Command.DATA)
        self.run_session()
        self.assertEqual(self.target.image, self.image)
        self.assertEqual(self.target.command_count(Command.BLOCK), 3)
        self.assertEqual(self.session.status.completed, len(self.image))
        self.assertLess(self.session.status.transfer_duration, 10)

    def test_lost_block_ack_restarts_same_block(self):
        self.target.drop_once.add(Command.BLOCK)
        self.run_session()
        self.assertEqual(self.target.image, self.image)
        self.assertEqual(self.target.command_count(Command.BLOCK), 3)

    def test_last_attempt_fits_transfer_inactivity_deadline(self):
        self.target.drop_once.add(Command.DATA)
        self.target.drop_committed_block_replies = 3
        self.run_session()
        self.assertEqual(self.target.image, self.image)
        self.assertGreaterEqual(self.session.status.transfer_duration, 12)
        self.assertLess(self.session.status.transfer_duration, 30)
        self.assertEqual(self.target.command_count(Command.BLOCK), 6)

    def test_exhausted_block_retries_abort(self):
        self.target.silent_commands.add(Command.BLOCK)
        with self.assertRaisesRegex(RuntimeError, 'failed after 5 attempts'):
            self.run_session()
        self.assert_failed_without_confirmation()
        self.assertEqual(self.target.command_count(Command.ABORT), 1)
        self.assertFalse(self.target.transfer_active)

    def test_lost_end_ack_still_requires_pending_boot(self):
        self.target.drop_once.add(Command.END)
        self.run_session()
        self.assertIn('END acknowledgment lost', self.stderr.getvalue())
        self.assertEqual(self.target.command_count(Command.CONFIRM), 1)

    def test_lost_confirm_ack_retries_same_boot(self):
        self.target.drop_once.add(Command.CONFIRM)
        self.run_session()
        self.assertEqual(self.target.command_count(Command.CONFIRM), 2)
        self.assertFalse(self.target.pending)

    def test_explicit_verification_period(self):
        self.run_session(verify_seconds=2)
        self.assertGreaterEqual(self.clock.now - self.session.status.verification_started, 2)
        self.assertGreater(self.target.old_pending_pings, 2)
        output = self.stderr.getvalue()
        self.assertIn('Transfer complete. Checking new firmware over CAN for 2s', output)
        lines = [line for line in output.split('\r')
                 if line.startswith('Checking new firmware over CAN |')]
        self.assertTrue(any('2.0s remaining before confirmation' in line for line in lines))
        self.assertTrue(any('1.5s remaining before confirmation' in line for line in lines))
        self.assertTrue(all('bytes' not in line and '[###' not in line for line in lines))

    def test_zero_verification_period_still_checks_boot_and_confirms(self):
        self.run_session(verify_seconds=0)
        self.assertEqual(self.target.old_pending_pings, 1)
        self.assertEqual(self.target.command_count(Command.CONFIRM), 1)
        self.assertFalse(self.target.pending)
        self.assertIn('confirming without an observation delay', self.stderr.getvalue())

    def test_reflash_period_measured_from_transfer(self):
        self.run_session(verify_reflash=True)
        self.assertAlmostEqual(self.session.status.verification_duration,
                               self.session.status.transfer_duration * 1.5)

    def test_reboot_during_verification(self):
        self.target.reboot_during_verify = True
        with self.assertRaisesRegex(RuntimeError, 'rebooted'):
            self.run_session(verify_seconds=2)
        self.assert_failed_without_confirmation()

    def test_decreasing_uptime(self):
        self.target.initial_uptime = 10
        self.target.uptime_backwards = True
        with self.assertRaisesRegex(RuntimeError, 'rebooted'):
            self.run_session(verify_seconds=2)
        self.assert_failed_without_confirmation()

    def test_nonpending_boot_is_never_confirmed(self):
        self.target.skip_pending = True
        with self.assertRaisesRegex(RuntimeError, 'not pending'):
            self.run_session()
        self.assert_failed_without_confirmation()

    def test_can_disconnection_after_transfer(self):
        original_send = self.target.send
        def send(message, timeout):
            original_send(message, timeout)
            if message.arbitration_id == flash.CMD_ID_BASE + 1 and message.data[0] == Command.END:
                self.target.silent_commands.add(Command.PING)
        self.target.send = send
        with self.assertRaises(TimeoutError):
            self.run_session()
        self.assert_failed_without_confirmation()
        self.assertEqual(self.target.command_count(Command.ABORT), 0)

    def test_confirmation_refusal(self):
        self.target.fail_confirm = True
        with self.assertRaisesRegex(RuntimeError, 'CONFIRM failed'):
            self.run_session()
        self.assertNotIn('Success;', self.stdout.getvalue())

    def test_confirmation_ack_timeout_reports_uncertainty(self):
        self.target.silent_commands.add(Command.CONFIRM)
        with self.assertRaisesRegex(TimeoutError, 'status is unknown'):
            self.run_session()
        self.assertNotIn('Success;', self.stdout.getvalue())

    def test_failed_transfer_aborts_original_image(self):
        self.target.fail_end = True
        with self.assertRaisesRegex(RuntimeError, 'END failed'):
            self.run_session()
        self.assert_failed_without_confirmation()
        self.assertEqual(self.target.command_count(Command.ABORT), 1)

    def test_unsupported_original_image_does_not_start_transfer(self):
        self.target.silent_commands.add(Command.PING)
        with self.assertRaisesRegex(RuntimeError, 'did not answer PING'):
            self.run_session()
        self.assertEqual(self.target.command_count(Command.BEGIN), 0)
        self.assert_failed_without_confirmation()

    def test_verification_must_fit_pending_deadline(self):
        self.target.initial_uptime = 115
        with self.assertRaisesRegex(RuntimeError, 'remaining 120-second'):
            self.run_session(verify_seconds=3)
        self.assert_failed_without_confirmation()

    def test_invalid_verification_settings(self):
        for duration in (-1, float('nan'), float('inf'), 117):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                flash.FlashSession(self.target, 1, self.image, verify_seconds=duration)

    def test_cancelled_transfer_aborts(self):
        original_send = self.target.send
        def send(message, timeout):
            if message.arbitration_id == flash.DATA_ID_BASE + 1:
                raise KeyboardInterrupt()
            original_send(message, timeout)
        self.target.send = send
        with self.assertRaises(KeyboardInterrupt):
            self.run_session()
        self.assert_failed_without_confirmation()
        self.assertEqual(self.target.command_count(Command.ABORT), 1)

    def test_cancelled_verification_leaves_image_pending(self):
        original_send = self.target.send
        def send(message, timeout):
            if self.target.pending and message.data[0] == Command.PING:
                raise KeyboardInterrupt()
            original_send(message, timeout)
        self.target.send = send
        with self.assertRaises(KeyboardInterrupt):
            self.run_session(verify_seconds=2)
        self.assert_failed_without_confirmation()
        self.assertEqual(self.target.command_count(Command.ABORT), 0)
        self.assertTrue(self.target.pending)


if __name__ == '__main__':
    unittest.main()
