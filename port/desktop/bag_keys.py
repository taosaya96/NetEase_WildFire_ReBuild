"""Shared UTF-8/GBK resource lookup for the build and the unpacker."""
from pathlib import PurePosixPath


def valid_relative(value):
    value = value.replace("\\", "/")
    p = PurePosixPath(value)
    if (not value or p.is_absolute() or any(part in ("", ".", "..") for part in p.parts)
            or ":" in value or "\0" in value or "\n" in value or "\r" in value):
        raise ValueError(f"Unsafe BAG resource path: {value!r}")
    return p.as_posix().lower()


def _path_hash_bytes(data):
    """Hash a pathname as bytes, matching X9's Windows ANSI lookup for GBK names."""
    mask = 0xffffffff
    rotation, a, b = 0xf4fa8928, 0x37a8470e, 0x7758b42b

    def step(value, salt):
        nonlocal a, b
        a ^= value
        b ^= value
        factor = (((salt + b) & mask) | 0x02040801) & 0xbfef7fdf
        product = a * factor
        high, low = product >> 32, product & mask
        total = low + high + int(high != 0)
        next_a = ((total & mask) + (total >> 32)) & mask
        factor = (((salt + a) & mask) | 0x00804021) & 0x7dfefbff
        product = b * factor
        high, low = product >> 32, product & mask
        total = low + ((high * 2) & mask) + (high >> 31)
        b = ((total & mask) + (2 if total >> 32 else 0)) & mask
        a = next_a

    def salt():
        nonlocal rotation
        rotation = ((rotation << 1) | (rotation >> 31)) & mask
        return 0x267b0b11 ^ rotation

    for offset in range(0, len(data), 4):
        step(int.from_bytes(data[offset:offset + 4], "little"), salt())
    step(0x9be74448, salt())
    step(0x66f42c48, salt())
    return a ^ b


def _path_keys(relative, assets):
    relative = valid_relative(relative)
    keys = {assets.key(relative)}
    if relative.isascii():
        return keys
    try:
        keys.add(_path_hash_bytes(relative.replace("/", "\\").encode("gbk")))
    except UnicodeEncodeError:
        pass
    return keys


def _matching_key(relative, bag, assets):
    matches = _path_keys(relative, assets) & bag.entries.keys()
    if len(matches) > 1:
        raise ValueError(f"Path hash collision across encodings: {relative}: {sorted(matches)}")
    return next(iter(matches), None)
