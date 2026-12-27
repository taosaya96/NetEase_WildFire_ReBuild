"""Small writer for the original typed PackedSection trees, without XML coercion."""
import struct

from .mesh import require


def encode(root):
    """SRC: lib/resmgr/packed_section.cpp, PackedSection::create and child offsets."""
    names = set()

    def collect(section):
        for name, kind, value in section["children"]:
            require(name and "\0" not in name, "Invalid PackedSection field")
            names.add(name)
            if not kind:
                collect(value)

    collect(root)
    names = sorted(names)
    require(len(names) <= 32767, "PackedSection string table overflow")
    table = {key: i for i, key in enumerate(names)}

    def pack(section):
        children = section["children"]
        data = bytearray(section["own"])
        require(len(children) <= 32767 and len(data) < 2 ** 28, "PackedSection overflow")
        directory = bytearray(struct.pack("<HI", len(children), len(data) | section["type"] << 28))
        for key, kind, value in children:
            data.extend(pack(value) if not kind else value)
            require(len(data) < 2 ** 28, "PackedSection child overflow")
            directory.extend(struct.pack("<HI", table[key], len(data) | kind << 28))
        return bytes(directory + data)

    strings = b"".join(key.encode("utf8") + b"\0" for key in names)
    return b"EN\xa1b\0" + strings + b"\0" + pack(root)


def assign_string(section, key, value):
    """Keep fields ordered and reject ambiguous references."""
    matches = [i for i, (name, _, _) in enumerate(section["children"]) if name == key]
    require(len(matches) == 1, "Expected one " + key)
    section["children"][matches[0]] = (key, 1, value.encode("utf8"))


def texture_property(parameter, path):
    return ("property", 0, {"type": 1, "own": parameter.encode("utf8"),
                            "children": [("Texture", 1, path.encode("utf8"))]})
