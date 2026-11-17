#!/usr/bin/env python3
"""Observe a stable confirmed boot using the existing host and CAN echo test."""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
import can

ROOT = Path(__file__).resolve().parent
UPDATE_REPO = ROOT.parents[1]
sys.path.insert(0, str(UPDATE_REPO / 'host'))
from flash import FlashSession
from test_can import interface_status, error_counters, run_test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True, help='Application artifact for the host session')
    parser.add_argument('--boot-id', type=int, required=True)
    parser.add_argument('--seconds', type=float, default=12)
    parser.add_argument('--channel', default='can0')
    parser.add_argument('--node', type=int, default=1)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error('--seconds must be finite and positive')
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = {'result': 'FAIL', 'boot_id': args.boot_id, 'pings': [], 'exchanges': []}
    error_frames = []

    def record_error(message):
        if message.is_error_frame and len(error_frames) < 64:
            error_frames.append({'timestamp': message.timestamp,
                                 'arbitration_id': hex(message.arbitration_id),
                                 'data': message.data.hex()})

    try:
        before = interface_status(args.channel)
        # Keep error observation independent of the shared host's PING receiver.
        with can.Bus(interface='socketcan', channel=args.channel, receive_own_messages=False,
                     local_loopback=False, fd=False) as monitor:
            notifier = can.Notifier(monitor, [record_error], timeout=0.1)
            try:
                with can.Bus(interface='socketcan', channel=args.channel, receive_own_messages=False,
                             local_loopback=False, fd=False) as bus:
                    session = FlashSession(bus, args.node, args.image.read_bytes())
                    deadline = time.monotonic() + args.seconds
                    previous_uptime = 0
                    while time.monotonic() < deadline:
                        status = session.ping()
                        if status.pending or status.boot_id != args.boot_id or status.uptime < previous_uptime:
                            raise RuntimeError(f'Unexpected boot identity/state: {status}')
                        if error_frames:
                            raise RuntimeError('CAN error frames observed')
                        previous_uptime = status.uptime
                        report['pings'].append(vars(status))
                        time.sleep(0.25)
                after = interface_status(args.channel)
                if error_counters(before) != error_counters(after):
                    raise RuntimeError('CAN errors changed during boot observation')
                if error_frames:
                    raise RuntimeError('CAN error frames observed')
                report['ping_before'], report['ping_after'] = before, after
                run_test(args.channel, 20, 1, report)
                # A fresh socket cannot consume old replies queued during echo.
                with can.Bus(interface='socketcan', channel=args.channel, receive_own_messages=False,
                             local_loopback=False, fd=False) as bus:
                    session = FlashSession(bus, args.node, args.image.read_bytes())
                    status = session.ping()
                report['final_boot'] = vars(status)
                if status.pending or status.boot_id != args.boot_id or status.uptime < previous_uptime:
                    raise RuntimeError(f'Unexpected final boot identity/state: {status}')
                final = interface_status(args.channel)
                report['final_interface'] = final
                if error_counters(before) != error_counters(final):
                    raise RuntimeError('CAN errors changed during final observation')
            finally:
                time.sleep(0.1)
                notifier.stop()
                if notifier.exception:
                    raise RuntimeError(f'CAN monitor failed: {notifier.exception}')
                if error_frames:
                    raise RuntimeError('CAN error frames observed')
        print('Stable confirmed boot observed:', args.boot_id, flush=True)
    except Exception as error:
        report['result'] = 'FAIL'
        report['error'] = str(error)
        raise
    finally:
        report['can_error_frames'] = error_frames
        args.report.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
