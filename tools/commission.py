#!/usr/bin/env python3
"""Inspect, plan and commission a fresh MSPM0G3519. Never use on a working board."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import zlib


ROOT = Path(__file__).resolve().parent
SUPPORT = ROOT / "mspm0"
BOOT = 0x4000
NONMAIN_CONFIG_SIZE = 0x400  # The second 1 KiB is read-only OTP after INITDONE.
BCR_SIZE, BCR_CRC, CSC_OFFSET, SWAP_OFFSET = 184, 180, 24, 26
BANK = 0x40000
JOURNAL = 0x41D03800
REGIONS = {'main.bin': (0, 0x80000), 'data.bin': (0x41E00000, 0x4000),
           'nonmain.bin': (0x41C00000, 0x800), 'factory.bin': (0x41C40000, 0x80)}
STAGES = [('lower-csc', 'boot.bin', 0), ('upper-csc', 'boot.bin', BANK),
          ('app-b', 'app.bin', BANK + 0x4000), ('app-a', 'app.bin', 0x4000),
          ('journal', 'journal-record.bin', JOURNAL),
          ('nonmain', 'nonmain-proposed.bin', 0x41C00000)]
HELPERS = [ROOT / 'commission.py', SUPPORT / 'reset_halt.JLinkScript',
           SUPPORT / 'flash_guard.JLinkScript', SUPPORT / 'debug_attach.JLinkScript',
           SUPPORT / 'flash_verify.JLinkScript']
UNIFLASH_HELPERS = [ROOT / 'commission.py', ROOT / 'commission_uniflash.py',
                   SUPPORT / 'uniflash_factory.js', SUPPORT / 'blank_check.c',
                   SUPPORT / 'blank_check.lds', SUPPORT / 'mspm0g3519-xds110.ccxml']


def plan_helpers(programmer):
    if programmer == 'jlink':
        return HELPERS
    if programmer == 'uniflash':
        return UNIFLASH_HELPERS
    raise ValueError('Unknown programmer')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def patch_nonmain(original, schema):
    if len(original) != 2048 or len(schema) != BCR_SIZE:
        raise ValueError('Expected 2 KiB NONMAIN and SDK 184-byte GX51x BCR schema')
    for data in (original[:BCR_SIZE], schema):
        if struct.unpack_from('<I', data)[0] != 0x04000000 or \
                struct.unpack_from('<I', data, BCR_CRC)[0] != (zlib.crc32(data[:BCR_CRC]) ^ 0xffffffff):
            raise ValueError('BCR signature/CRC differs from the reviewed GX51x format')
    for offset, expected in ((4, 0xaabb), (6, 0xaabb), (22, 0xaabb),
                             (CSC_OFFSET, 0xaabb), (SWAP_OFFSET, 0xaabb), (134, 0xffff)):
        if struct.unpack_from('<H', original, offset)[0] != expected:
            raise ValueError(f'Unexpected existing boot/debug policy at offset {offset:#x}; review manually')
    if original[12:20] != bytes([255]) * 8 or original[176:180] != bytes([255]) * 4:
        raise ValueError('Existing main-flash static protection needs separate review')
    bsl = original[0x100:0x158]
    if struct.unpack_from('<I', bsl)[0] != 0x04000000 or \
            struct.unpack_from('<I', bsl, 84)[0] != (zlib.crc32(bsl[:84]) ^ 0xffffffff):
        raise ValueError('Original BSL signature/CRC is invalid; never provision it')
    patched = bytearray(original)
    struct.pack_into('<HH', patched, CSC_OFFSET, 0xffff, 0xffff)
    struct.pack_into('<I', patched, BCR_CRC, zlib.crc32(patched[:BCR_CRC]) ^ 0xffffffff)
    allowed = set(range(CSC_OFFSET, SWAP_OFFSET + 2)) | set(range(BCR_CRC, BCR_CRC + 4))
    if any(a != b and i not in allowed for i, (a, b) in enumerate(zip(original, patched))):
        raise AssertionError('Unrelated NONMAIN byte changed')
    return bytes(patched)


def initial_journal(image):
    crc = zlib.crc32(image)
    body = struct.pack('<14I', 1, 0, len(image), len(image), crc, crc,
                       3, 0, 1, 0xffffffff, 0, 0, 0, 0)
    record = body + struct.pack('<II', zlib.crc32(body), 0x414d4a31)
    return record + bytes([255]) * (2048 - len(record))


def validate_image(image):
    if not 0x120 <= len(image) <= BANK - BOOT:
        raise ValueError('Application exceeds slot or lacks header')
    stack, reset = struct.unpack_from('<II', image)
    header = struct.unpack_from('<8I', image, 0x100)
    if stack != 0x2020ff00 or not reset & 1 or not BOOT + 0x120 <= reset & ~1 < BOOT + len(image):
        raise ValueError('Unexpected application vectors')
    if header[:3] != (0x414c4331, 1, BOOT) or not 1 <= header[3] <= 31 or header[5:] != (0, 0, 0):
        raise ValueError('Unexpected image board/format header')
    return header[3], header[4]


def validate_boot(boot):
    if not 0x120 <= len(boot) <= BOOT:
        raise ValueError('CSC exceeds reservation or lacks vectors')
    stack, reset = struct.unpack_from('<II', boot)
    if stack != 0x2020ff00 or not reset & 1 or not 0x120 <= reset & ~1 < len(boot):
        raise ValueError('Unexpected CSC vectors')


def validate_board(board):
    if not isinstance(board, dict) or set(board) != {'name', 'device', 'layout', 'node', 'boot_sha256'}:
        raise ValueError('Board profile requires name, device, layout, node, boot_sha256')
    if board['device'] != 'MSPM0G3519' or board['layout'] != 'g3519-dual-bank-v1':
        raise ValueError('Only the reviewed MSPM0G3519 layout is supported')
    if not isinstance(board['name'], str) or not board['name'].strip():
        raise ValueError('Board name is required')
    if type(board['node']) is not int or not 1 <= board['node'] <= 31:
        raise ValueError('Node must be 1..31')
    if not isinstance(board['boot_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', board['boot_sha256']):
        raise ValueError('Require a reviewed CSC SHA256')
    return board


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def quoted(path):
    text = path.resolve().as_posix()
    if any(ord(c) < 32 or c in ('"', chr(92)) for c in text):
        raise ValueError('J-Link paths cannot contain quotes/control characters')
    return '"' + text + '"'


def map_name(name):
    return name.replace('.bin', '.blank')


def read_regions(directory):
    result = {name: (directory / name).read_bytes() for name in REGIONS}
    for name, (_, size) in REGIONS.items():
        if len(result[name]) != size:
            raise ValueError('Incomplete read: ' + name)
        if name != 'factory.bin':
            mask = (directory / map_name(name)).read_bytes()
            lengths = {size // 8}
            if name == 'nonmain.bin':
                lengths.add(NONMAIN_CONFIG_SIZE // 8)  # OTP is preserved by readback, never blank-scanned.
            if len(mask) not in lengths or any(value not in (0, 1) for value in mask):
                raise ValueError('Incomplete/invalid hardware blank map: ' + name)
            for word, blank in enumerate(mask):
                if blank and result[name][word * 8:word * 8 + 8] != b'\xff' * 8:
                    raise ValueError('Noncanonical blank word: ' + name)
            result[map_name(name)] = mask
    return result


def flash_calls(directory, compare):
    calls = []
    for name, (read_address, size) in REGIONS.items():
        if name == 'factory.bin':
            continue
        address = 0x41d00000 if name == 'data.bin' else read_address
        calls.append(f'    if (FlashRegion(0x{address:08X}, 0x{read_address:08X}, 0x{size:X}, '
                     f'{quoted(directory / name)}, {quoted(directory / map_name(name))}, {int(compare)}) < 0) {{ return -1; }}')
    return '\n'.join(calls)


def verification_script(before, after):
    return (SUPPORT / 'flash_verify.JLinkScript').read_text() + f"""
int CheckBefore(void) {{
    VerifyStarted = JLINK_GetTime();
{flash_calls(before, True)}
    if (FixedReference(0x41C40000, 128, {quoted(before / 'factory.bin')}) < 0) {{ return -1; }}
    JLINK_SYS_Report("PRESERVATION BEFORE OK");
    return 0;
}}
int CheckAfter(void) {{
    VerifyStarted = JLINK_GetTime();
{flash_calls(after, True)}
    if (FixedReference(0x41C40000, 128, {quoted(after / 'factory.bin')}) < 0) {{ return -1; }}
    JLINK_SYS_Report("PRESERVATION AFTER OK");
    return 0;
}}
"""


def check_blank(values, journal_written):
    expected = [0x21] * 8 + [3] * 248 if journal_written else [3] * 256
    if values != expected:
        raise ValueError('Journal ECC occupancy differs; do not erase or retry')


def check_log(log, verifies=0):
    if re.search(r'error:|failed|cannot|refusing|could not|unexpected|stop;', log, re.I):
        raise ValueError('J-Link reported an error; inspect the retained log')
    if log.count('Verify successful.') != verifies:
        raise ValueError('Missing J-Link verification results')


def run_jlink(probe, directory, commands, script, verifies=0, probe_only=False):
    if probe_only and commands != ['ShowHWStatus']:
        raise ValueError('Probe-only validation permits ShowHWStatus only')
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    command_file = directory / 'commands.jlink'
    command_file.write_text('\n'.join(commands + ['exit', '']))
    script_file = directory / 'guard.JLinkScript'
    script_file.write_text(script)
    try:
        result = subprocess.run([
            os.environ.get('JLINK_EXE', 'JLinkExe'), '-USB', probe,
            '-device', 'MSPM0G3519', '-if', 'SWD', '-speed', '1000',
            '-AutoConnect', '0', '-NoGui', '1', '-ExitOnError', '1',
            '-JLinkScriptFile', str(script_file), '-CommandFile', str(command_file)],
            capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired as error:
        output = error.stdout or b''
        errors = error.stderr or b''
        if isinstance(output, bytes):
            output = output.decode(errors='replace')
        if isinstance(errors, bytes):
            errors = errors.decode(errors='replace')
        (directory / 'jlink.log').write_text(output + errors + '\nTIMEOUT; no retry/reset issued.\n')
        raise
    log = result.stdout + result.stderr
    (directory / 'jlink.log').write_text(log)
    result.check_returncode()
    check_log(log, verifies)
    if not re.search(r'S/N\s*:\s*' + re.escape(probe) + r'\b', log):
        raise ValueError('Selected probe serial was not confirmed')
    if probe_only:
        if 'Connecting to target' in log:
            raise ValueError('Unexpected target access during script validation')
        return log
    voltages = [float(v) for v in re.findall(r'VTref\s*=\s*([0-9.]+)V', log)]
    if not voltages or any(not 3.0 <= v <= 3.6 for v in voltages):
        raise ValueError('Expected a powered 3.3 V target; inspect VTref')
    return log


def attach_commands():
    return ['exec SetRestartOnClose = 0', 'exec SetSkipDebugDeInit = 1',
            'exec InhibitConnectRetries = 1', 'exec DisableFlashBPs',
            'exec SetEnableMemCache = 0', 'connect', 'h']


def capture_script(directory):
    script = (SUPPORT / 'debug_attach.JLinkScript').read_text()
    script += (SUPPORT / 'flash_verify.JLinkScript').read_text()
    script += f"""
int Captured = 0;
U32 CaptureSecurity = 0;
int AfterHalt(void) {{
    U32 State;
    if (Captured) {{ return 0; }}
    State = JLINK_MEM_ReadU32(0x400B2048);
    if ((JLINK_MEM_ReadU32(0xE000EDF0) & 0x20003) != 0x20003 ||
        (State != 0 && State != 1 && State != 4 && State != 5)) {{ return -1; }}
    CaptureSecurity = State;
    VerifyStarted = JLINK_GetTime();
{flash_calls(directory, False)}
    if (JLINK_MEM_ReadU32(0x400B2048) != State) {{ return -1; }}
    Captured = 1;
    JLINK_SYS_Report1("CAPTURE SECSTATUS: ", State);
    JLINK_SYS_Report("BLANK-AWARE CAPTURE COMPLETE");
    return 0;
}}
int HandleBeforeFlashProg(void) {{ return -1; }}
"""
    return script


def inspect(probe, directory, board):
    validate_board(board)
    directory.mkdir(parents=True, mode=0o700)
    # JLINK_FILE_Write requires existing files. They remain invalid until all
    # sizes, maps, state and the final marker have been checked.
    for name in REGIONS:
        if name != 'factory.bin':
            (directory / name).write_bytes(b'')
            (directory / map_name(name)).write_bytes(b'')
    commands = attach_commands()
    commands.insert(4, 'exec DisableFlashDL')
    commands += [f'savebin {quoted(directory / "factory.bin")} 0x41c40000 128',
                 f'savebin {quoted(directory / "factory-after.bin")} 0x41c40000 128',
                 f'savebin {quoted(directory / "secstatus.bin")} 0x400b2048 4',
                 f'savebin {quoted(directory / "dhcsr.bin")} 0xe000edf0 4']
    script = capture_script(directory)
    log = run_jlink(probe, directory, commands, script)
    if log.count('BLANK-AWARE CAPTURE COMPLETE') != 1:
        raise ValueError('Hardware blank scan did not complete')
    contents = read_regions(directory)
    status = (directory / 'secstatus.bin').read_bytes()
    captures = re.findall(r'CAPTURE SECSTATUS: 0x([0-9A-Fa-f]{8})', log)
    if len(status) != 4 or captures != [f'{int.from_bytes(status, "little"):08X}']:
        raise ValueError('Security/bank mapping changed during inspection')
    halt = (directory / 'dhcsr.bin').read_bytes()
    if len(halt) != 4 or int.from_bytes(halt, 'little') & 0x20003 != 0x20003:
        raise ValueError('Target is not halted')
    if contents['factory.bin'] != (directory / 'factory-after.bin').read_bytes():
        raise ValueError('Factory data reads differ')
    journal_map = contents['data.blank'][0x3800 // 8:]
    write_json(directory / 'snapshot.json', {
        'format': 2, 'probe': probe, 'board': board,
        'secstatus': int.from_bytes(status, 'little'), 'target_left_halted': True,
        'blank_status': [3 if blank else 0x21 for blank in journal_map],
        'representation': 'Bytes of hardware-blank words are canonical FF, not raw readback',
        'files': {name: sha(data) for name, data in contents.items()}})
    print('Blank-aware snapshot saved; target HALTED:', directory)


def validate_fresh(contents, snapshot):
    if snapshot.get('format') != 2:
        raise ValueError('Require a complete hardware blank-aware snapshot')
    if snapshot['secstatus'] != 1:
        raise ValueError('Factory provisioning requires CSC disabled, INITDONE set and normal mapping')
    if contents['main.blank'] != b'\x01' * (0x80000 // 8):
        raise ValueError('Main flash is not empty; working boards are never commissioned')
    if contents['data.blank'][0x3800 // 8:] != b'\x01' * 256:
        raise ValueError('Journal pages contain data')
    check_blank(snapshot['blank_status'], False)
    if snapshot['blank_status'] != [3 if b else 0x21 for b in contents['data.blank'][0x3800 // 8:]]:
        raise ValueError('Journal blank summary disagrees with its map')
    geometry = struct.unpack_from('<I', contents['factory.bin'], 0x18)[0]
    if (geometry & 0xfff, ((geometry >> 12) & 3) + 1,
            (geometry >> 16) & 0x3ff, geometry >> 26) != (512, 2, 128, 16):
        raise ValueError('Factory flash/SRAM geometry is not MSPM0G3519-compatible')


def expected_states(original, boot, app, journal, nonmain, programmer='jlink'):
    states = [dict(original)]
    images = {'boot.bin': boot, 'app.bin': app, 'journal-record.bin': journal,
              'nonmain-proposed.bin': nonmain}
    for _, name, address in STAGES:
        state = dict(states[-1])
        region, offset = ('main.bin', address) if address < 0x80000 else (
            ('data.bin', 0x3800) if address == JOURNAL else ('nonmain.bin', 0))
        data = bytearray(state[region])
        data[offset:offset + len(images[name])] = images[name]
        state[region] = bytes(data)
        mask = bytearray(state[map_name(region)])
        mask[offset // 8:(offset + len(images[name]) + 7) // 8] = bytes((len(images[name]) + 7) // 8)
        if programmer == 'uniflash':
            # SLAU846F 6.3.6: programming all ones may still pass BLANKVERIFY.
            # Expected-only value 2 requires raw readback and accepts either result.
            for start in range(0, len(images[name]), 8):
                if images[name][start:start + 8] == b'\xff' * 8:
                    mask[(offset + start) // 8] = 2
        state[map_name(region)] = bytes(mask)
        states.append(state)
    return states


def write_scope(directory, programmer='jlink'):
    return [{'stage': stage, 'address': hex(address),
             'length': (directory / name).stat().st_size,
             'erase_sectors': [] if programmer == 'uniflash' and address == JOURNAL else
                 [hex(a) for a in range(address, address + (directory / name).stat().st_size, 1024)]}
            for stage, name, address in STAGES]


def nonmain_changes(original, proposed):
    return [{'address': hex(0x41c00000 + offset),
             'before': hex(struct.unpack_from(fmt, original, offset)[0]),
             'after': hex(struct.unpack_from(fmt, proposed, offset)[0])}
            for offset, fmt in ((24, '<H'), (26, '<H'), (180, '<I'))]


def plan(snapshot_dir, directory, boot_path, app_path, schema_path, board):
    validate_board(board)
    snapshot = json.loads((snapshot_dir / 'snapshot.json').read_text())
    programmer = snapshot.get('programmer', 'jlink')
    helpers = plan_helpers(programmer)
    if snapshot['board'] != board:
        raise ValueError('Snapshot belongs to a different board profile')
    contents = read_regions(snapshot_dir)
    if snapshot['files'] != {n: sha(v) for n, v in contents.items()}:
        raise ValueError('Snapshot hashes do not match')
    validate_fresh(contents, snapshot)
    if programmer == 'uniflash' and len(contents['nonmain.blank']) != NONMAIN_CONFIG_SIZE // 8:
        raise ValueError('Native NONMAIN blank map must exclude the read-only OTP sector')
    boot, app = boot_path.read_bytes(), app_path.read_bytes()
    if sha(boot) != board['boot_sha256']:
        raise ValueError('CSC differs from the reviewed board profile')
    validate_boot(boot)
    node, build = validate_image(app)
    if node != board['node']:
        raise ValueError('Application node differs from the board/CSC profile')
    nonmain = patch_nonmain(contents['nonmain.bin'], schema_path.read_bytes())[:NONMAIN_CONFIG_SIZE]
    directory.mkdir(parents=True, mode=0o700)
    backup = directory / 'original'
    backup.mkdir()
    for name, data in contents.items():
        (backup / name).write_bytes(data)
    write_json(directory / 'snapshot.json', snapshot)
    for name, data in {'boot.bin': boot, 'app.bin': app,
                       'journal-record.bin': initial_journal(app)[:64],
                       'nonmain-proposed.bin': nonmain,
                       'schema.bin': schema_path.read_bytes()}.items():
        (directory / name).write_bytes(data)
    if programmer == 'uniflash':
        from commission_uniflash import validate_helper
        validate_helper(snapshot_dir)
        for name in ('blank_check.elf', 'blank_check.bin'):
            data = (snapshot_dir / name).read_bytes()
            if sha(data) != snapshot['helper_sha256'][name]:
                raise ValueError('RAM diagnostic changed since inspection')
            (directory / name).write_bytes(data)
    manifest = {
        'format': 2, 'status': 'FRESH BOARD PLAN; no hardware writes performed',
        'probe': snapshot['probe'], 'board': board, 'node': node, 'build_id': build,
        'programmer': programmer,
        'helpers': {str(p.relative_to(ROOT.parent)): sha(p.read_bytes()) for p in helpers},
        'files': {str(p.relative_to(directory)): sha(p.read_bytes())
                  for p in sorted(directory.rglob('*')) if p.is_file()},
        'nonmain_changes': nonmain_changes(contents['nonmain.bin'], nonmain),
        'writes': write_scope(directory, programmer),
        'precautions': ['Initial bootstrap lower CSC first: empty boards only.',
                        'One noreset load per verified BOOTRST; leave halted.',
                        'Only 64 journal bytes; NONMAIN preserved patch last.',
                        'No automatic retry, erase command or recovery of a torn write.',
                        'Factory CSC remains disabled through verification; enable NONMAIN last.']}
    if programmer == 'uniflash':
        manifest['precautions'][1] = 'TI native flash loader with auto-run/reset options disabled; verified diagnostic before writes, halted native algorithm after; private SRAM parking before disconnect.'
    write_json(directory / 'plan.json', manifest)
    digest = sha((directory / 'plan.json').read_bytes())
    (directory / 'APPROVAL.txt').write_text(digest + '\n')
    print('Review:', directory / 'plan.json')
    print('Plan SHA256:', digest)


def load_plan(directory, approval=None):
    manifest_bytes = (directory / 'plan.json').read_bytes()
    if approval is not None and approval != sha(manifest_bytes):
        raise ValueError('Explicit approval must equal the complete plan SHA256')
    manifest = json.loads(manifest_bytes)
    programmer = manifest.get('programmer', 'jlink')
    helpers = plan_helpers(programmer)
    if manifest['format'] != 2:
        raise ValueError('Unknown plan format')
    required = {'original/' + name for name in list(REGIONS) + [map_name(n) for n in REGIONS if n != 'factory.bin']} | {
        'snapshot.json', 'boot.bin', 'app.bin', 'journal-record.bin',
        'nonmain-proposed.bin', 'schema.bin'}
    if programmer == 'uniflash':
        required |= {'blank_check.elf', 'blank_check.bin'}
    if set(manifest['files']) != required:
        raise ValueError('Incomplete/unexpected plan artifacts')
    for name, digest in manifest['helpers'].items():
        if name not in {str(p.relative_to(ROOT.parent)) for p in helpers}:
            raise ValueError('Unknown helper in plan')
        if sha((ROOT.parent / name).read_bytes()) != digest:
            raise ValueError('Tool/guard changed since review: ' + name)
    if set(manifest['helpers']) != {str(p.relative_to(ROOT.parent)) for p in helpers}:
        raise ValueError('Incomplete guard references')
    for name, digest in manifest['files'].items():
        path = (directory / name).resolve()
        if not path.is_relative_to(directory.resolve()) or sha(path.read_bytes()) != digest:
            raise ValueError('Plan artifact changed: ' + name)
    original = read_regions(directory / 'original')
    snapshot = json.loads((directory / 'snapshot.json').read_text())
    if snapshot.get('programmer', 'jlink') != programmer:
        raise ValueError('Snapshot programmer differs from plan')
    if programmer == 'uniflash':
        from commission_uniflash import validate_helper
        validate_helper(directory)
        if snapshot['helper_sha256'] != {n: sha((directory / n).read_bytes())
                                       for n in ('blank_check.elf', 'blank_check.bin')}:
            raise ValueError('RAM diagnostic differs from inspection')
    validate_fresh(original, snapshot)
    if programmer == 'uniflash' and len(original['nonmain.blank']) != NONMAIN_CONFIG_SIZE // 8:
        raise ValueError('Native NONMAIN blank map must exclude the read-only OTP sector')
    if manifest['probe'] != snapshot['probe'] or snapshot['files'] != {n: sha(v) for n, v in original.items()}:
        raise ValueError('Snapshot identity/hash references changed')
    board = validate_board(manifest['board'])
    if board != snapshot['board'] or manifest['node'] != board['node']:
        raise ValueError('Inconsistent board/node references')
    if sha((directory / 'boot.bin').read_bytes()) != board['boot_sha256']:
        raise ValueError('Unrecognized CSC')
    validate_boot((directory / 'boot.bin').read_bytes())
    app = (directory / 'app.bin').read_bytes()
    if validate_image(app) != (board['node'], manifest['build_id']) or (directory / 'journal-record.bin').read_bytes() != initial_journal(app)[:64]:
        raise ValueError('Application node or initial journal is inconsistent')
    if (directory / 'nonmain-proposed.bin').read_bytes() != patch_nonmain(
            original['nonmain.bin'], (directory / 'schema.bin').read_bytes())[:NONMAIN_CONFIG_SIZE]:
        raise ValueError('NONMAIN patch differs from the reviewed fields')
    if manifest['writes'] != write_scope(directory, programmer) or manifest['nonmain_changes'] != nonmain_changes(
            original['nonmain.bin'], (directory / 'nonmain-proposed.bin').read_bytes()):
        raise ValueError('Review scope differs from actual programming operations')
    return manifest, expected_states(original, (directory / 'boot.bin').read_bytes(),
                                     (directory / 'app.bin').read_bytes(),
                                     (directory / 'journal-record.bin').read_bytes(),
                                     (directory / 'nonmain-proposed.bin').read_bytes(), programmer)


def programming_guard(bootstrap, boot, before=None, after=None):
    # Reuse the established ROM reset body and original flash guard verbatim.
    reset = (SUPPORT / 'reset_halt.JLinkScript').read_text().split('int HandleBeforeFlashProg(void)')[0]
    reset = reset.replace('    if ((JLINK_MEM_ReadU32(0xE000EDF0)', '''    if (ResetCount != 0) { return -1; }
    ResetCount = 1;
    if ((JLINK_MEM_ReadU32(0xE000EDF0)''', 1)
    guard = (SUPPORT / 'flash_guard.JLinkScript').read_text().replace(
        'HandleBeforeFlashProg', 'OriginalFlashGuard')
    # No installed CSC exists at bootstrap. Only this first load permits blank
    # vectors; the full empty-main/factory/NONMAIN preimage is verified first.
    entry = 0xfffffffe if bootstrap else struct.unpack_from('<I', boot, 4)[0] & ~1
    vector_check = '''
    if (FlashBlankWord(0) != 1 || FlashBlankWord(8) != 1) { return -1; }
    return 0;''' if bootstrap else '\n    return OriginalFlashGuard();'
    prefix = verification_script(before, after) if before is not None else (SUPPORT / 'flash_verify.JLinkScript').read_text()
    hooks = '' if before is None else '''
int HandleAfterFlashProg(void) {
    if (ResetCount != 1 || JLINK_MEM_ReadU32(0x400B2048) != 4 ||
        (JLINK_MEM_ReadU32(0xE000EDF0) & 0x20003) != 0x20003) { return -1; }
    return CheckAfter();
}
'''
    precheck = 'return CheckProgrammingState();' if before is None else 'if (CheckProgrammingState() < 0 || CheckBefore() < 0) { return -1; } return CheckProgrammingState();'
    return prefix + 'int ResetCount = 0;\n' + reset + '\n' + guard + f'''
int CheckProgrammingState(void) {{
    U32 pc;
    int count;
    if (ResetCount != 1 || JLINK_MEM_ReadU32(0x400B2048) != 4 ||
        (JLINK_MEM_ReadU32(0xE000EDF0) & 0x20003) != 0x20003 ||
        JLINK_MEM_ReadU32(0x400B2000) != 0 || JLINK_MEM_ReadU32(0x400B2014) != 0) {{
        return -1;
    }}
    JLINK_MEM_WriteU32(0xE000EDF4, 15);
    count = 0;
    while ((JLINK_MEM_ReadU32(0xE000EDF0) & 0x10000) == 0 && count < 10) {{
        JLINK_SYS_Sleep(1);
        count += 1;
    }}
    pc = JLINK_MEM_ReadU32(0xE000EDF8);
    JLINK_SYS_Report1("Commission PC: ", pc);
    JLINK_SYS_Report1("Commission SECSTATUS: ", JLINK_MEM_ReadU32(0x400B2048));
    if (count == 10 || pc != 0x{entry:08X}) {{ return -1; }}
    {vector_check}
}}
int AfterResetTarget(void) {{ return CheckProgrammingState(); }}
int HandleBeforeFlashProg(void) {{ {precheck} }}
''' + hooks


def factory_guard(bootstrap, boot, before=None, after=None):
    """Factory provisioning only; the installed-CSC reset/repair path is unchanged."""
    # Reuse TI's proven DSSM/NRST handshake, with the factory boot policy.
    reset = (SUPPORT / 'reset_halt.JLinkScript').read_text().split('int HandleBeforeFlashProg(void)')[0]
    reset = reset.replace('    if ((JLINK_MEM_ReadU32(0xE000EDF0)', """    if (FactoryResetCount != 0) { return -1; }
    FactoryResetCount = 1;
    if (JLINK_MEM_ReadU32(0x41C00018) != 0xAABBAABB ||
        JLINK_MEM_ReadU32(0x400B2048) != 1) { return -1; }
    if ((JLINK_MEM_ReadU32(0xE000EDF0)""", 1)
    reset = reset.replace('JLINK_MEM_ReadU32(0x400B2048) != 4',
                          'JLINK_MEM_ReadU32(0x400B2048) != 1')
    reset = reset.replace('Pre-CSC security state not established.',
                          'Factory security state not established.')
    # Blank MAIN uses the observed ROM reset halt. Once lower CSC is installed,
    # TI boot loads its valid reset vector, but CSC remains disabled in NONMAIN.
    entry = 0x01000004 if bootstrap else struct.unpack_from('<I', boot, 4)[0] & ~1
    prefix = verification_script(before, after) if before is not None else ''
    precheck = 'return -1;' if before is None else """
    if (FactoryProgramCount != 0 || CheckFactoryState() < 0 || CheckBefore() < 0 ||
        CheckFactoryState() < 0) { return -1; }
    FactoryProgramCount = 1;
    return 0;"""
    postcheck = 'return -1;' if after is None else """
    if (FactoryProgramCount != 1 || CheckFactoryPermissions() < 0) { return -1; }
    return CheckAfter();"""
    return prefix + 'int FactoryResetCount = 0;\nint FactoryProgramCount = 0;\n' + reset + f"""
int CheckFactoryPermissions(void) {{
    if (FactoryResetCount != 1 || JLINK_MEM_ReadU32(0x400B2048) != 1 ||
        (JLINK_MEM_ReadU32(0xE000EDF0) & 0x20003) != 0x20003 ||
        JLINK_MEM_ReadU32(0x400B2000) != 0 || JLINK_MEM_ReadU32(0x400B2014) != 0) {{
        return -1;
    }}
    return 0;
}}
int CheckFactoryState(void) {{
    U32 pc;
    int count;
    if (CheckFactoryPermissions() < 0 ||
        JLINK_MEM_ReadU32(0x41C00018) != 0xAABBAABB) {{ return -1; }}
    JLINK_MEM_WriteU32(0xE000EDF4, 15);
    count = 0;
    while ((JLINK_MEM_ReadU32(0xE000EDF0) & 0x10000) == 0 && count < 10) {{
        JLINK_SYS_Sleep(1);
        count += 1;
    }}
    pc = JLINK_MEM_ReadU32(0xE000EDF8);
    JLINK_SYS_Report1("Factory PC: ", pc);
    JLINK_SYS_Report1("Factory SECSTATUS: ", JLINK_MEM_ReadU32(0x400B2048));
    if (count == 10 || pc != 0x{entry:08X}) {{ return -1; }}
    return 0;
}}
int AfterResetTarget(void) {{
    if (CheckFactoryState() < 0) {{ return -1; }}
    JLINK_SYS_Report("FACTORY RESET QUALIFIED");
    return 0;
}}
int HandleBeforeFlashProg(void) {{ {precheck} }}
int HandleAfterFlashProg(void) {{ {postcheck} }}
"""


def qualify_factory(probe, directory, boot_path):
    """Exercise the factory reset guard without any permitted flash download."""
    boot = boot_path.read_bytes()
    validate_boot(boot)
    commands = attach_commands()
    commands.insert(4, 'exec DisableFlashDL')
    commands += ['r', 'regs', 'mem32 0x400b2048 1', 'mem32 0x400b2000 1',
                 'mem32 0x400b2014 1']
    log = run_jlink(probe, directory, commands, factory_guard(True, boot))
    if log.count('FACTORY RESET QUALIFIED') != 1:
        raise ValueError('Factory reset qualification did not complete')
    print('Factory reset/halt qualified without flash programming:', directory)


def write_references(directory, contents):
    directory.mkdir()
    for name, data in contents.items():
        (directory / name).write_bytes(data)


def check_factory_post_state(directory):
    security = (directory / 'secstatus.bin').read_bytes()
    halt = (directory / 'dhcsr.bin').read_bytes()
    if security != b'\x01\0\0\0' or len(halt) != 4 or int.from_bytes(halt, 'little') & 0x20003 != 0x20003:
        raise ValueError('Unexpected execution/security change after programming')


def program(directory, probe, approval, allow_nonmain, stage=None):
    if approval is None:
        raise ValueError('Require an explicit reviewed plan SHA256')
    manifest, states = load_plan(directory, approval)
    if manifest.get('programmer', 'jlink') == 'uniflash':
        from commission_uniflash import program as native_program
        return native_program(directory, probe, allow_nonmain, stage, manifest, states)
    if probe != manifest['probe'] or not allow_nonmain:
        raise ValueError('Require matching probe and explicit --allow-nonmain for reviewed provisioning')
    run = directory / ('run-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    run.mkdir(mode=0o700)
    indices = [i for i, s in enumerate(STAGES) if s[0] == stage] if stage else range(len(STAGES))
    for index in indices:
        label, filename, address = STAGES[index]
        operation = run / label
        operation.mkdir()
        before, after = operation / 'expected-before', operation / 'expected-after'
        write_references(before, states[index])
        write_references(after, states[index + 1])
        # Check probe/VTref before the target session can issue a download.
        run_jlink(probe, operation / 'probe', ['ShowHWStatus'], '')
        commands = attach_commands() + ['r', 'exec SetDisableSkipBlankDataOnProg = 1']
        commands += [f'loadfile {quoted(directory / filename)} 0x{address:08x} noreset',
                     f'verifybin {quoted(directory / filename)} 0x{address:08x}',
                     f'savebin {quoted(operation / "readback.bin")} 0x{address:08x} 0x{(directory / filename).stat().st_size:x}',
                     f'savebin {quoted(operation / "secstatus.bin")} 0x400b2048 4',
                     f'savebin {quoted(operation / "dhcsr.bin")} 0xe000edf0 4']
        log = run_jlink(probe, operation, commands, factory_guard(
            index == 0, (directory / 'boot.bin').read_bytes(), before, after), verifies=1)
        if log.count('PRESERVATION BEFORE OK') != 1 or log.count('PRESERVATION AFTER OK') != 1:
            raise ValueError('Incomplete controller/readback verification')
        check_factory_post_state(operation)
        if (operation / 'readback.bin').read_bytes() != (directory / filename).read_bytes():
            raise ValueError('Programmed image readback differs')
        print('Blank state and exact programmed data verified; target HALTED:', label)
    print('No application started. Review logs before a deliberate normal boot:', run)


def check_scripts(probe, directory, boot_path):
    """Compile every script variant using the USB probe, without MCU access."""
    boot = boot_path.read_bytes()
    validate_boot(boot)
    scripts = {
        'capture': capture_script(directory / 'capture-reference'),
        'factory-readonly': factory_guard(True, boot),
        'factory-blank': factory_guard(True, boot, directory / 'before', directory / 'after'),
        'factory-installed': factory_guard(False, boot, directory / 'before', directory / 'after'),
        'csc-repair': programming_guard(False, boot, directory / 'before', directory / 'after'),
    }
    for name, script in scripts.items():
        run_jlink(probe, directory / name, ['ShowHWStatus'], script, probe_only=True)
        print('J-Link script compilation passed; MCU not accessed:', name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    scripts = sub.add_parser('check-scripts', help='compile scripts using USB probe only; no connector hold')
    scripts.add_argument('--probe', required=True)
    scripts.add_argument('--boot', type=Path, required=True)
    scripts.add_argument('--output', type=Path, required=True)
    qualify = sub.add_parser('qualify-factory', help='read-only factory reset/halt; no flash download')
    qualify.add_argument('--probe', required=True)
    qualify.add_argument('--boot', type=Path, required=True)
    qualify.add_argument('--output', type=Path, required=True)
    capture = sub.add_parser('inspect', help='read-only flash snapshot and journal BLANKVERIFY; leaves halted')
    capture.add_argument('--board', type=Path, required=True)
    capture.add_argument('--probe', required=True)
    capture.add_argument('--output', type=Path, required=True)
    capture.add_argument('--programmer', choices=['jlink', 'uniflash'], default='jlink')
    capture.add_argument('--helper', type=Path, help='directory containing reviewed SRAM-only blank_check.elf/.bin')
    prepare = sub.add_parser('plan', help='offline fresh-board plan; no hardware access')
    prepare.add_argument('--board', type=Path, required=True)
    prepare.add_argument('--snapshot', type=Path, required=True)
    prepare.add_argument('--output', type=Path, required=True)
    prepare.add_argument('--boot', type=Path, required=True)
    prepare.add_argument('--app', type=Path, required=True)
    prepare.add_argument('--schema', type=Path, required=True)
    flash = sub.add_parser('program', help='WRITE approved fresh-board plan; leaves halted, no retries')
    flash.add_argument('--plan', type=Path, required=True)
    flash.add_argument('--probe', required=True)
    flash.add_argument('--approve-plan', required=True, help='full SHA256 of reviewed plan.json')
    flash.add_argument('--allow-nonmain', action='store_true')
    flash.add_argument('--stage', choices=[s[0] for s in STAGES], help='one exact known stage; otherwise all')
    args = parser.parse_args()
    if args.command == 'qualify-factory':
        if not args.probe.isdecimal():
            parser.error('--probe must be a numeric J-Link serial')
        qualify_factory(args.probe, args.output.resolve(), args.boot)
    elif args.command == 'check-scripts':
        if not args.probe.isdecimal():
            parser.error('--probe must be a numeric J-Link serial')
        check_scripts(args.probe, args.output.resolve(), args.boot)
    elif args.command == 'inspect':
        if args.programmer == 'uniflash':
            if args.helper is None:
                parser.error('UniFlash inspection requires --helper')
            from commission_uniflash import inspect as native_inspect
            native_inspect(args.probe, args.output.resolve(), args.helper.resolve(),
                           validate_board(json.loads(args.board.read_text())))
        elif not args.probe.isdecimal():
            parser.error('--probe must be a numeric J-Link serial')
        else:
            inspect(args.probe, args.output.resolve(), validate_board(json.loads(args.board.read_text())))
    elif args.command == 'plan':
        plan(args.snapshot.resolve(), args.output.resolve(), args.boot, args.app, args.schema,
             validate_board(json.loads(args.board.read_text())))
    else:
        if not args.probe.isalnum():
            parser.error('--probe must be a programmer serial')
        manifest = json.loads((args.plan / 'plan.json').read_text())
        if manifest.get('programmer', 'jlink') == 'jlink' and not args.probe.isdecimal():
            parser.error('--probe must be a numeric J-Link serial')
        program(args.plan.resolve(), args.probe, args.approve_plan, args.allow_nonmain, args.stage)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f'STOP: {error}. Keep power stable; no automatic retry/reset.') from error
