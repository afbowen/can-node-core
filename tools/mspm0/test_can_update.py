#!/usr/bin/env python3
"""Controlled CAN interruption/update/rollback checks using the existing host."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
import can

ROOT = Path(__file__).resolve().parent
UPDATE_REPO = ROOT.parents[1]
sys.path.insert(0, str(UPDATE_REPO / 'host'))
from flash import FlashSession
from can_fw_update_protocol import Command, ResultCode, BLOCK_SIZE, CONFIRMATION_TIMEOUT_MS
from test_can import interface_status, error_counters


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['interrupt', 'confirm', 'trial', 'rollback',
                                        'watchdog', 'service-watchdog'])
    parser.add_argument('image', type=Path)
    parser.add_argument('--channel', default='can0')
    parser.add_argument('--node', type=int, default=1)
    parser.add_argument('--reboot-silence', type=float, default=0,
                        help='Diagnostic pause after END before sending PINGs; seconds')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = {'result': 'FAIL', 'mode': args.mode, 'image': str(args.image)}
    before = interface_status(args.channel)
    report['before_interface'] = before
    report['reboot_silence_seconds'] = args.reboot_silence
    error_frames = []

    def record_error(message):
        if message.is_error_frame:
            error_frames.append({'timestamp': message.timestamp,
                                 'arbitration_id': hex(message.arbitration_id),
                                 'data': message.data.hex()})

    # The shared host ignores error frames. A separate receive-only socket
    # preserves them without competing with its response receiver.
    monitor = can.Bus(interface='socketcan', channel=args.channel,
                      receive_own_messages=False, local_loopback=False, fd=False)
    notifier = can.Notifier(monitor, [record_error], timeout=0.1)
    try:
        with can.Bus(interface='socketcan', channel=args.channel, receive_own_messages=False,
                     local_loopback=False, fd=False) as bus:
            session = FlashSession(bus, args.node, args.image.read_bytes(), verify_seconds=10)
            session.prepare()
            report['before_boot'] = vars(session.ping())
            if args.mode == 'interrupt':
                session.send(session.cmd_id, struct.pack('<BI', Command.BEGIN, len(session.image)))
                error, offset = session.response(Command.BEGIN, 10)
                if error != ResultCode.OK or offset != 0:
                    raise RuntimeError(f'BEGIN rejected: {error}, {offset}')
                session.transfer_block(0, session.image[:BLOCK_SIZE])
                session.send(session.cmd_id, struct.pack('<BIH', Command.BLOCK, BLOCK_SIZE, BLOCK_SIZE))
                error, offset = session.response(Command.BLOCK)
                if error != ResultCode.OK or offset != BLOCK_SIZE:
                    raise RuntimeError(f'Second BLOCK rejected: {error}, {offset}')
                for seq in range(5):
                    start = BLOCK_SIZE + seq * 7
                    session.send(session.data_id, bytes([seq]) + session.image[start:start + 7])
                    time.sleep(0.00002)
                report['committed_bytes'] = BLOCK_SIZE
                report['unfinished_block_bytes'] = 35
                report['interruption'] = 'Socket closed without END or ABORT'
            else:
                session.transfer()
                report['end_ack_time'] = time.time()
                report['after_transfer_interface'] = interface_status(args.channel)
                if error_counters(before) != error_counters(report['after_transfer_interface']):
                    raise RuntimeError('CAN errors occurred during transfer before reboot')
                if args.mode in ('watchdog', 'service-watchdog'):
                    if args.mode == 'service-watchdog':
                        # stalled_app.c reports progress once, then suspends its
                        # app task. Prove the service still answers before the
                        # one-second health lease expires; never confirm it.
                        time.sleep(1.2)  # Existing one-second reboot delay + boot.
                        report['service_trial_pings'] = []
                        for _ in range(2):
                            status = session.ping()
                            expected = (report['before_boot']['boot_id'] + 1) & 0xffffffff
                            if not status.pending or status.boot_id != expected:
                                raise RuntimeError(f'Stalled app service did not start: {status}')
                            report['service_trial_pings'].append({**vars(status),
                                'seconds_after_end': time.time() - report['end_ack_time']})
                            time.sleep(0.25)
                    # Avoid transmitting while the watchdog resets our only
                    # other ACK-capable node. The startup-hang fixture has no
                    # service; the service-stall fixture loses its health lease.
                    time.sleep(8)
                    report['watchdog_quiet_seconds'] = 8
                    status = session.ping()
                    expected = (report['before_boot']['boot_id'] + 2) & 0xffffffff
                    if status.pending or status.boot_id != expected:
                        raise RuntimeError(f'Watchdog did not restore the confirmed image: {status}')
                    report['watchdog_recovery_boot'] = vars(status)
                    after = interface_status(args.channel)
                    report['after_interface'] = after
                    if error_counters(before) != error_counters(after):
                        raise RuntimeError('CAN error counters changed during watchdog recovery')
                    report['result'] = 'PASS'
                    return
                if args.reboot_silence:
                    time.sleep(args.reboot_silence)
                session.wait_for_boot()
                report['pending_boot_time'] = time.time()
                report['trial_boot'] = vars(session.ping())
                session.verify()
                if args.mode == 'confirm':
                    session.confirm()
                    status = session.ping()
                    if status.pending or status.boot_id != session.status.boot_id:
                        raise RuntimeError(f'Confirmation not retained: {status}')
                    report['confirmed_boot'] = vars(status)
                elif args.mode == 'rollback':
                    # Leave the real 120-second confirmation deadline in control.
                    deadline = time.monotonic() + 130
                    while time.monotonic() < deadline:
                        try:
                            status = session.ping()
                        except TimeoutError:
                            continue
                        if status.boot_id != session.status.boot_id:
                            if status.pending:
                                raise RuntimeError(f'Unexpected new pending boot: {status}')
                            report['rollback_boot'] = vars(status)
                            break
                        if not status.pending:
                            raise RuntimeError('Trial auto-confirmed without host confirmation')
                        remaining = CONFIRMATION_TIMEOUT_MS / 1000 - status.uptime
                        # Avoid transmitting while this two-node bench intentionally
                        # restarts its only other ACK-capable node.
                        time.sleep(remaining + 1.5 if remaining <= 2 else 0.25)
                    else:
                        raise TimeoutError('No rollback after confirmation deadline')
                else:
                    report['unconfirmed_boot'] = vars(session.ping())
        after = interface_status(args.channel)
        report['before_interface'], report['after_interface'] = before, after
        if error_counters(before) != error_counters(after):
            raise RuntimeError('CAN error counters changed')
        report['result'] = 'PASS'
    except Exception as error:
        report['result'] = 'FAIL'
        report['error'] = str(error)
        raise
    finally:
        time.sleep(0.1)
        notifier.stop()
        monitor.shutdown()
        report['can_error_frames'] = error_frames
        transport_failed = bool(error_frames) or notifier.exception is not None
        if transport_failed:
            report['result'] = 'FAIL'
            report['transport_error'] = str(notifier.exception or 'CAN error frames observed')
        status = subprocess.run(['ip', '-details', '-statistics', 'link', 'show',
                                 'dev', args.channel], capture_output=True, text=True)
        report['final_interface_text'] = status.stdout + status.stderr
        args.report.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2), flush=True)
        if transport_failed:
            raise RuntimeError(report['transport_error'])


if __name__ == '__main__':
    main()
