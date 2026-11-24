#!/usr/bin/env python3
"""Passively display can-fw-update application heartbeats on SocketCAN."""
import argparse
import math
import sys
import time

from heartbeat_protocol import DIRTY, RECOVERY, PENDING, NodeMonitor, decode_heartbeat


def format_table(monitor, now, timeout):
    lines = ['NODE  TYPE   REVISION  BUILD  RECOVERY PENDING COUNT  AGE(s)  STATUS']
    for identifier, node in sorted(monitor.nodes.items()):
        hb = node.heartbeat
        lines.append(f'{identifier:>4}  {hb.node_type:>5}  {hb.revision}  '
                     f'{"dirty" if hb.flags & DIRTY else "clean":5}  '
                     f'{"yes" if hb.flags & RECOVERY else "no":8} '
                     f'{"yes" if hb.flags & PENDING else "no":7} '
                     f'{hb.counter:>5}  {max(0, now - node.last_seen):>6.1f}  '
                     f'{"online" if node.online(now, timeout) else "offline"}')
    if not monitor.nodes:
        lines.append('Waiting for heartbeats...')
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel', default='can0')
    parser.add_argument('--offline-timeout', type=float, default=3.0,
                        help='Seconds without a heartbeat before offline (default: 3)')
    args = parser.parse_args(argv)
    if not math.isfinite(args.offline_timeout) or args.offline_timeout <= 0:
        parser.error('--offline-timeout must be finite and positive')
    try:
        import can
    except ImportError:
        print('Heartbeat monitor requires python-can: python3 -m pip install python-can',
              file=sys.stderr)
        return 1
    monitor = NodeMonitor()
    next_display = 0.0
    terminal = sys.stdout.isatty()
    try:
        with can.Bus(interface='socketcan', channel=args.channel,
                     receive_own_messages=False, local_loopback=False, fd=False,
                     can_filters=[{'can_id': 0x6c0, 'can_mask': 0x7e0,
                                   'extended': False}]) as bus:
            while True:
                message = bus.recv(timeout=0.2)
                now = time.monotonic()
                if message is not None:
                    hb = decode_heartbeat(message.arbitration_id, message.data,
                        extended=message.is_extended_id, remote=message.is_remote_frame,
                        fd=message.is_fd, error=message.is_error_frame, dlc=message.dlc)
                    monitor.observe(hb, now)
                if now >= next_display:
                    print(('\033[2J\033[H' if terminal else '') +
                          format_table(monitor, now, args.offline_timeout), flush=True)
                    next_display = now + 1.0
    except KeyboardInterrupt:
        return 0
    except (OSError, can.CanError, ValueError) as error:
        print(f'Heartbeat monitor: cannot receive on {args.channel}: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
