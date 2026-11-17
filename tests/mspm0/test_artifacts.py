"""Validate linked address ranges and review artifacts without target access."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import unittest
import zlib

from paths import ROOT, BUILD, SUPPORT, EXAMPLE
sys.path.insert(0, str(ROOT / 'tools'))
import commission as review
from fixtures import nonmain


class ArtifactTests(unittest.TestCase):
    def test_elf_loads_only_into_reserved_main_flash(self):
        for name, base, size in (('boot', 0, 0x4000), ('app', 0x4000, 0x3c000),
                                 ('app2', 0x4000, 0x3c000)):
            with self.subTest(name=name):
                elf = (BUILD / (name + '.elf')).read_bytes()
                self.assertEqual(elf[:6], b'\x7fELF\x01\x01')
                offset = struct.unpack_from('<I', elf, 28)[0]
                entry_size, count = struct.unpack_from('<HH', elf, 42)
                binary = (BUILD / (name + '.bin')).read_bytes()
                ranges = []
                for index in range(count):
                    kind, file_offset, virtual, physical, file_size, _, _, _ = struct.unpack_from('<8I', elf, offset + index * entry_size)
                    if kind == 1 and file_size:
                        self.assertGreaterEqual(physical, base)
                        self.assertLessEqual(physical + file_size, base + size)
                        if base <= virtual < base + size:
                            self.assertEqual(physical, virtual,
                                'Flash code/data must load at its linked execution address')
                        self.assertEqual(binary[physical - base:physical - base + file_size],
                                         elf[file_offset:file_offset + file_size])
                        ranges.append((physical, physical + file_size))
                ranges.sort()
                for first, second in zip(ranges, ranges[1:]):
                    self.assertLessEqual(first[1], second[0], 'Flash load ranges overlap')
                self.assertLessEqual(len(binary), size)
                if name != 'boot':
                    node, build_id = review.validate_image(binary)
                    self.assertEqual(node, 1)
                    self.assertEqual(build_id, 2 if name == 'app2' else 1)

    def test_bcr_crc_and_only_requested_fields_change(self):
        schema = (BUILD / 'nonmain-baseline/bcr.bin').read_bytes()
        original = nonmain(schema)
        result = review.patch_nonmain(original, schema)
        changed = {i for i, (a, b) in enumerate(zip(original, result)) if a != b}
        self.assertEqual(changed, set(range(24, 28)) | set(range(180, 184)))
        self.assertEqual(struct.unpack_from('<HH', result, 24), (0xffff, 0xffff))
        self.assertEqual(struct.unpack_from('<I', result, 180)[0], zlib.crc32(result[:180]) ^ 0xffffffff)
        self.assertEqual(result[256:], original[256:])  # BSL and remaining NONMAIN.

    def test_unexpected_security_configuration_is_not_overwritten(self):
        schema = (BUILD / 'nonmain-baseline/bcr.bin').read_bytes()
        for offset, value in ((4, 0xffff), (6, 0xffff), (22, 0xffff),
                              (24, 0xffff), (134, 0xaabb)):
            with self.subTest(offset=offset):
                original = bytearray(nonmain(schema))
                struct.pack_into('<H', original, offset, value)
                struct.pack_into('<I', original, 180, zlib.crc32(original[:180]) ^ 0xffffffff)
                with self.assertRaises(ValueError):
                    review.patch_nonmain(original, schema)

    def test_validated_runtime_and_binary_equivalence(self):
        reference = json.loads((EXAMPLE / 'validated.json').read_text())
        for name, digest in reference['source_sha256'].items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest, name)
        for name, digest in reference['binary_sha256'].items():
            self.assertEqual(hashlib.sha256((BUILD / name).read_bytes()).hexdigest(), digest, name)


if __name__ == '__main__':
    unittest.main()
