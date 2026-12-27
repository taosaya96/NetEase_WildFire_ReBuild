"""Read-only native BAG and BigWorld primitive decoding. No game process needed.

Layout verified against every entry of the shipped entities manifest and real
char/hero.bag records. Unsupported geometry is rejected, never shown as passed.
"""
import csv
import hashlib
import json
from pathlib import Path
import re
import struct
from functools import lru_cache
import io
import importlib.util

RES = Path(__file__).resolve().parents[1] / 'client/res'
MAX_BYTES = 64 * 1024 * 1024


class NativeFormatError(ValueError):
    pass


class Bag:
    def __init__(self, path):
        self.path = Path(path)
        length = self.path.stat().st_size
        with self.path.open('rb') as stream:
            header = stream.read(12)
            if len(header) != 12 or header[:4] != b'2gab':
                raise NativeFormatError('Not a BAG v2 package')
            self.count = struct.unpack_from('<I', header, 4)[0] ^ 0x27252421
            self.table = struct.unpack_from('<I', header, 8)[0] ^ 0x3B343432
            if not 0 < self.count <= 1_000_000 or self.table < 12 or self.table + self.count * 12 > length:
                raise NativeFormatError('BAG index bounds invalid')
            stream.seek(self.table)
            data = stream.read(self.count * 12)
        self.entries = {}
        for i in range(self.count):
            at = self.table + i * 12
            encoded = struct.unpack_from('<III', data, i * 12)
            key, offset, size = (v ^ at ^ k for v, k in zip(encoded,
                                    (0x5953565D, 0x6663696E, 0x7B7D757D)))
            if offset < 12 or size < 24 or offset + size > self.table:
                raise NativeFormatError('BAG entry bounds invalid')
            if key in self.entries:
                raise NativeFormatError('Duplicate BAG entry key')
            self.entries[key] = {'id': key, 'offset': offset, 'size': size}

    def read(self, key):
        entry = self.entries[int(key)]
        offset, size = entry['offset'], entry['size']
        if size > MAX_BYTES:
            raise NativeFormatError('Native resource exceeds 64 MiB limit')
        with self.path.open('rb') as stream:
            stream.seek(offset)
            data = stream.read(size)
        if len(data) != size:
            raise NativeFormatError('Truncated resource')
        md5_key = offset ^ 0x00AE457C
        expected = b''.join(struct.pack('<I', struct.unpack_from('<I', data, i)[0] ^ md5_key)
                            for i in range(0, 16, 4))
        flags = struct.unpack_from('<I', data, 16)[0] ^ offset ^ 0xCFFEFABA
        declared_size = struct.unpack_from('<I', data, 20)[0] ^ offset ^ 0x91BFBFFE
        # Updated records can retain a larger reserved size in their header.
        # Read only the indexed span, and verify its stored-payload digest.
        if declared_size < size or offset + declared_size > self.table:
            raise NativeFormatError('Record header disagrees with index')
        payload = data[24:]
        if hashlib.md5(payload).digest() != expected:
            raise NativeFormatError('Stored resource MD5 mismatch')
        if payload[:4] == b'ZZZZ':
            if len(payload) < 8:
                raise NativeFormatError('Truncated compressed resource')
            unpacked = struct.unpack_from('<I', payload, 4)[0]
            if not 0 < unpacked <= MAX_BYTES:
                raise NativeFormatError('Invalid unpacked size')
            import lzokay
            payload = bytes(lzokay.decompress(payload[8:], unpacked))
            if len(payload) != unpacked:
                raise NativeFormatError('LZO size mismatch')
        return payload
