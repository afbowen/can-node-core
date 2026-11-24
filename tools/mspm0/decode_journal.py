#!/usr/bin/env python3
"""Decode a read-only 2 KiB boot-journal dump. Does not access hardware.

Invalid records are not evidence of erased flash. Match journal.c's committed
record checks and modular generation comparison; retain physical record order.
"""
import argparse
import json
from pathlib import Path
import struct
import zlib

NONE = 0xffffffff
BASE = 0x41d03800


def generation_after(a, b):
    return 0 < ((a - b) & NONE) < 0x80000000


def decode(data):
    if len(data) != 2048:
        raise ValueError('Expected exactly 2048 journal bytes')
    records, invalid = [], []
    latest = None
    for offset in range(0, len(data), 64):
        raw = data[offset:offset + 64]
        words = struct.unpack('<16I', raw)
        (generation, boot_id, size0, size1, crc0, crc1, valid_mask,
         confirmed, previous, candidate, phase, attempt0, attempt1,
         reserved, checksum, commit) = words
        valid = (commit == 0x414d4a31 and reserved == 0 and valid_mask <= 3
                 and phase <= 2 and all(s in (0, 1, NONE) for s in
                                       (confirmed, previous, candidate))
                 and ((phase == 0) == (candidate == NONE))
                 and all(not valid_mask & (1 << slot) or 0x120 <= size <= 0x3c000
                         for slot, size in enumerate((size0, size1)))
                 and checksum == zlib.crc32(raw[:56]))
        if not valid:
            invalid.append(hex(BASE + offset))
            continue
        record = dict(address=hex(BASE + offset), generation=generation,
                      boot_id=boot_id, size=[size0, size1], crc=[crc0, crc1],
                      valid_mask=valid_mask, confirmed=confirmed, previous=previous,
                      candidate=candidate, phase=phase, attempts=[attempt0, attempt1],
                      reserved=reserved, record_crc=checksum, commit=commit)
        records.append(record)
        if latest is None or generation_after(generation, latest['generation']):
            latest = record
    return dict(latest=latest, records=records, invalid_record_addresses=invalid,
                note='Invalid/uncommitted records do not establish physical blank state')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dump', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = json.dumps(decode(args.dump.read_bytes()), indent=2) + '\n'
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end='')


if __name__ == '__main__':
    main()
