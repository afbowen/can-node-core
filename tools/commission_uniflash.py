"""TI-native G3519 factory operations for commission.py; no installed-CSC repair."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess

import commission as review


def validate_helper(directory):
    elf = (directory / 'blank_check.elf').read_bytes()
    binary = (directory / 'blank_check.bin').read_bytes()
    if elf[:7] != b'\x7fELF\x01\x01\x01' or not binary or len(binary) % 4:
        raise ValueError('Require little-endian ARM ELF32 and aligned RAM binary')
    if struct.unpack_from('<H', elf, 18)[0] != 40:
        raise ValueError('RAM diagnostic is not ARM')
    entry, offset = struct.unpack_from('<II', elf, 24)
    size, count = struct.unpack_from('<HH', elf, 42)
    covered = bytearray(len(binary))
    if not entry & 1 or not 0x20211000 <= entry & ~1 < 0x20211000 + len(binary):
        raise ValueError('Unexpected RAM diagnostic entry')
    for i in range(count):
        kind, source, virtual, physical, length, memory, _, _ = struct.unpack_from('<8I', elf, offset + i * size)
        if kind != 1 or not memory:
            continue
        if virtual != physical or not 0x20200000 <= physical <= physical + memory <= 0x2021ff00:
            raise ValueError('RAM diagnostic contains a non-SRAM load')
        if length:
            start = physical - 0x20211000
            if start < 0 or start + length > len(binary) or binary[start:start + length] != elf[source:source + length]:
                raise ValueError('RAM binary differs from ELF load ranges')
            covered[start:start + length] = b'\x01' * length
    if 0 in covered:
        raise ValueError('RAM binary contains unreviewed gaps/extra bytes')


def run_native(probe, helper, output, operation, extra=()):
    validate_helper(helper)
    install = Path(os.environ.get('UNIFLASH_DIR', str(Path.home() / 'ti/uniflash_9.7.1')))
    base = install / 'deskdb/content/TICloudAgent/linux/ccs_base'
    env = os.environ.copy()
    env['PATH'] = str(base / 'common/bin') + os.pathsep + env.get('PATH', '')
    env['LD_LIBRARY_PATH'] = str(base / 'common/bin') + os.pathsep + str(base / 'DebugServer/bin')
    env['TI_APPDATA_DIR'] = str(output / 'ti-appdata')
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    enum = subprocess.run([str(base / 'common/uscif/xds110/xdsdfu'), '-e'],
                          capture_output=True, text=True, env=env, timeout=10)
    (output / 'probe.log').write_text(enum.stdout + enum.stderr)
    serials = re.findall(r'Serial Num(?:ber)?\s*:\s*(\S+)', enum.stdout)
    if enum.returncode or serials != [probe]:
        raise ValueError('Require exactly the reviewed XDS110 serial; inspect probe.log')
    command = ['bash', str(base / 'scripting/bin/dss.sh'), '-dss.workspace', str(output / 'workspace'),
               str(review.SUPPORT / 'uniflash_factory.js'), operation,
               str(review.SUPPORT / 'mspm0g3519-xds110.ccxml'),
               str(helper / 'blank_check.elf'), str(helper / 'blank_check.bin'), str(output), *map(str, extra)]
    if any(re.search(r'\s', value) for value in command[1:]):
        raise ValueError("TI's bundled dss.sh requires paths without whitespace")
    review.write_json(output / 'command.json', command)
    try:
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=45)
    except subprocess.TimeoutExpired as error:
        (output / 'native.log').write_bytes((error.stdout or b'') + (error.stderr or b''))
        raise ValueError('TI-native operation timed out; no retry/reset issued') from error
    log = result.stdout + result.stderr
    (output / 'native.log').write_text(log)
    if result.returncode:
        raise ValueError('TI-native operation failed; inspect native.log; no retry/reset issued')
    return log


def inspect(probe, directory, helper, board):
    review.validate_board(board)
    validate_helper(helper)
    directory.mkdir(parents=True, mode=0o700)
    for name in ('blank_check.elf', 'blank_check.bin'):
        shutil.copyfile(helper / name, directory / name)
    log = run_native(probe, directory, directory, 'capture')
    if log.count('BLANK-AWARE CAPTURE COMPLETE:') != 1:
        raise ValueError('Incomplete native capture')
    contents = review.read_regions(directory)
    review.check_factory_post_state(directory)
    snapshot = {'format': 2, 'programmer': 'uniflash', 'probe': probe, 'board': board,
                'secstatus': 1, 'application_not_started': True,
                'post_disconnect': 'Halted or spinning in the verified private RAM parking loop',
                'blank_status': [3 if b else 0x21 for b in contents['data.blank'][0x3800 // 8:]],
                'representation': 'Hardware-blank words are canonical FF; occupied words have exact native readback',
                'helper_sha256': {n: review.sha((directory / n).read_bytes())
                                  for n in ('blank_check.elf', 'blank_check.bin')},
                'files': {n: review.sha(b) for n, b in contents.items()}}
    review.write_json(directory / 'snapshot.json', snapshot)
    review.validate_fresh(contents, snapshot)
    print('TI-native fresh-board snapshot verified; application held in RAM parking loop:', directory)


def verify_capture(directory, expected):
    actual = review.read_regions(directory)
    for name, reference in expected.items():
        captured = actual[name]
        if name.endswith('.blank'):
            # Only explicitly programmed all-FF words have expected value 2.
            matches = len(captured) == len(reference) and all(
                a == b or b == 2 for a, b in zip(captured, reference))
        else:
            matches = captured == reference
        if not matches:
            raise ValueError('Native complete-state readback differs: ' + name)
    review.check_factory_post_state(directory)


def program(directory, probe, allow_nonmain, stage, manifest, states):
    if probe != manifest['probe'] or not allow_nonmain:
        raise ValueError('Require matching probe and explicit --allow-nonmain')
    run = directory / ('uniflash-run-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    run.mkdir(mode=0o700)
    indices = [i for i, s in enumerate(review.STAGES) if s[0] == stage] if stage else range(len(review.STAGES))
    for index in indices:
        label, filename, _ = review.STAGES[index]
        operation = run / label
        operation.mkdir()
        before, after = operation / 'expected-before', operation / 'expected-after'
        review.write_references(before, states[index])
        review.write_references(after, states[index + 1])
        log = run_native(probe, directory, operation, 'program',
                         (before, after, directory / filename, index))
        if log.count('STAGE VERIFIED: ' + str(index)) != 1:
            raise ValueError('Missing native stage verification')
        for captured, expected in ((operation / 'before', states[index]), (operation / 'after', states[index + 1])):
            verify_capture(captured, expected)
        print('TI-native complete state verified; application held in RAM parking loop:', label, flush=True)
    print('No application started. Deliberate BOOTRST/cold boot remains:', run)
