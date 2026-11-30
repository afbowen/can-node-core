#!/usr/bin/env python3
"""Generate deterministic application identity from the consuming Git repository."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


def git(repository, *arguments):
    return subprocess.check_output(
        ['git', '-C', str(repository), *arguments], text=True,
        stderr=subprocess.PIPE).strip()


def metadata(repository, revision=None, dirty=None):
    try:
        head = git(repository, 'rev-parse', '--verify', 'HEAD')
        changed = bool(git(repository, 'status', '--porcelain=v1',
                           '--untracked-files=no', '--ignore-submodules=none'))
    except (OSError, subprocess.CalledProcessError) as error:
        if not revision:
            raise ValueError('Git metadata unavailable; set FW_REVISION to a full '
                             'commit SHA (and FW_DIRTY=0 or 1)') from error
        head, changed = None, True  # Unknown source cleanliness is never "clean".
    full = (revision or head).lower()
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', full):
        raise ValueError('Revision must be a full 40- or 64-digit hexadecimal commit SHA')
    if dirty is not None and dirty not in (0, 1):
        raise ValueError('Dirty override must be 0 or 1')
    return {'revision': full, 'short_revision': full[:8],
            'dirty': changed if dirty is None else bool(dirty),
            'source': 'override' if revision else 'git'}


def write_changed(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def generate(repository, header, manifest, revision=None, dirty=None):
    identity = metadata(repository, revision, dirty)
    write_changed(header, '\n'.join([
        '/* Generated application identity. Do not edit. */',
        '#ifndef FW_BUILD_METADATA_H', '#define FW_BUILD_METADATA_H',
        f'#define FW_GIT_HASH 0x{identity["short_revision"]}U',
        f'#define FW_GIT_DIRTY {int(identity["dirty"])}U',
        '#endif', '']))
    write_changed(manifest, json.dumps(identity, indent=2, sort_keys=True) + '\n')
    return identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, required=True)
    parser.add_argument('--header', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--revision', default='')
    parser.add_argument('--dirty', choices=('', '0', '1'), default='')
    args = parser.parse_args()
    try:
        generate(args.repository, args.header, args.manifest,
                 args.revision or None, int(args.dirty) if args.dirty else None)
    except (ValueError, OSError) as error:
        parser.exit(1, f'Git metadata: {error}\n')


if __name__ == '__main__':
    main()
