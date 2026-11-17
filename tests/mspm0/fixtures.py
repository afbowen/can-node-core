"""Synthetic NONMAIN with valid BCR/BSL CRCs; contains no board passwords."""
import struct
import zlib


def nonmain(schema):
    data = bytearray(schema.ljust(2048, b'\xff'))
    struct.pack_into('<I', data, 0x100, 0x04000000)
    struct.pack_into('<I', data, 0x154, zlib.crc32(data[0x100:0x154]) ^ 0xffffffff)
    return bytes(data)
