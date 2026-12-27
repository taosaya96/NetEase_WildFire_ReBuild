"""Offline reference reader for the supplied X9 AS and AP image records.

SRC: gui.bag resources referenced by research/ENTITIES_PY/client/rcdata.py,
particularly COMMON_BG_DUMMY, COMMON_BG_BLACK_HALF, HP_BASE_RED_L and
SYSTEM_LOGON_NEW2_BTN_YES. Frame order is the order in the file.
"""
from dataclasses import dataclass
import struct


HEADER = struct.Struct("<2s5H2h")
TILE = 16
MAX_PIXELS = 4096 * 4096


@dataclass(frozen=True)
class Frame:
    flags: bytes
    pixels: memoryview


class Sprite:
    def __init__(self, data):
        if len(data) < HEADER.size:
            raise ValueError("truncated WAP header")
        signature, length, self.directions, self.frames, self.width, self.height, self.x, self.y = HEADER.unpack_from(data)
        if signature not in (b"AS", b"AP") or length < 12 or length + 4 > len(data):
            raise ValueError("unsupported WAP variant")
        self.pixel_bytes = 4 if signature == b"AS" else 2
        self.extra = data[HEADER.size:4 + length]
        if self.extra and (signature != b"AP" or len(self.extra) != self.frames):
            raise ValueError("unsupported WAP extension")
        if not self.width or not self.height or self.width * self.height > MAX_PIXELS:
            raise ValueError("invalid WAP dimensions")
        if not self.directions or not self.frames or self.directions * self.frames > 4096:
            raise ValueError("invalid WAP frame count")
        self.columns = (self.width + TILE - 1) // TILE
        self.rows = (self.height + TILE - 1) // TILE
        tile_count = self.columns * self.rows
        pos = 4 + length
        self.images = []
        view = memoryview(data)
        for _ in range(self.directions * self.frames):
            flags = bytes(view[pos:pos + tile_count])
            if len(flags) != tile_count or max(flags) > 2:
                raise ValueError("invalid WAP tile map")
            pos += tile_count
            size = (tile_count - flags.count(0)) * TILE * TILE * self.pixel_bytes
            if size > len(data) - pos:
                raise ValueError("truncated WAP tiles")
            self.images.append(Frame(flags, view[pos:pos + size]))
            pos += size
        if pos != len(data):
            raise ValueError("trailing WAP data")

    def bgra(self, index=0):
        """Return top-down, tightly packed, straight-alpha B,G,R,A bytes."""
        if not 0 <= index < len(self.images):
            raise IndexError(index)
        frame = self.images[index]
        output = bytearray(self.width * self.height * 4)
        pos = 0
        for i, flag in enumerate(frame.flags):
            if flag == 0:
                continue
            row, col = divmod(i, self.columns)
            width = min(TILE, self.width - col * TILE)
            height = min(TILE, self.height - row * TILE)
            for y in range(height):
                dest = ((row * TILE + y) * self.width + col * TILE) * 4
                start = pos + y * TILE * self.pixel_bytes
                row_bytes = frame.pixels[start:start + width * self.pixel_bytes]
                if self.pixel_bytes == 2:  # AP pixels are little-endian A4R4G4B4.
                    row_bytes = bytes(channel * 17 for byte in row_bytes
                                      for channel in (byte & 15, byte >> 4))
                output[dest:dest + width * 4] = row_bytes
            pos += TILE * TILE * self.pixel_bytes
        return bytes(output)
