"""Decode original unprocessed BigWorld mesh sections without a D3D device."""
from dataclasses import dataclass
import math
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET


FORMATS = Path(__file__).resolve().parents[3] / ".tmp/bw-assets/game/res/bigworld/shaders/formats"
_STORAGE = {"FLOAT2": "2f", "FLOAT3": "3f", "FLOAT4": "4f",
            "UBYTE2": "2B", "UBYTE3": "3B", "UBYTE4": "4B"}
_VERTICES = struct.Struct("<64si")
_INDICES = struct.Struct("<64sii")
_GROUP = struct.Struct("<iiii")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def bin_sections(raw):
    """SRC: OSE lib/resmgr/bin_section.cpp::introspect, modern 0x42a14e65 form."""
    require(len(raw) >= 8 and raw[:4] == b"eN\xa1B", "Invalid BinSection signature")
    end = len(raw) - 4
    directory = end - struct.unpack_from("<I", raw, end)[0]
    require(4 <= directory < end and directory % 4 == 0, "Invalid BinSection directory")
    pos, offset = directory, 4
    result = {}
    while pos < end:
        require(pos + 24 <= end, "Short BinSection directory record")
        size, name_size = struct.unpack_from("<I16xI", raw, pos)
        pos += 24
        require(0 < name_size <= end - pos and offset + size <= directory,
                "BinSection entry past boundary")
        name = raw[pos:pos + name_size].decode("ascii")
        require(name not in result and "\0" not in name, "Ambiguous BinSection entry " + repr(name))
        result[name] = raw[offset:offset + size]
        offset += (size + 3) & ~3
        pos += (name_size + 3) & ~3
    require(offset == directory and pos == end, "BinSection padding or length mismatch")
    return result


@dataclass(frozen=True)
class Layout:
    disk: str
    target: str
    stride: int
    # Pairs of semantic names and byte offsets in the original file.
    attributes: tuple
    float_fields: tuple

    @property
    def skinned(self):
        return any(name == "BLENDINDICES" for name, _ in self.attributes)


def declaration(name, directory=FORMATS):
    """SRC: lib/moo/vertex_format.cpp::load, default storage is FLOAT3."""
    require(bool(re.fullmatch("[a-z0-9_]+", name)), "Unsafe vertex declaration name")
    root = ET.parse(Path(directory) / (name + ".xml"))
    attributes, floats, offset = [], [], 0
    for element in root.findall("elements/*"):
        storage = element.findtext("type", "FLOAT3").strip()
        require(storage in _STORAGE, f"{name} unsupported vertex storage {storage}")
        fmt = _STORAGE[storage]
        idx = int(element.findtext("semanticIndex", "0"))
        attr = element.tag + (str(idx) if idx else "")
        attributes.append((attr, offset))
        if fmt.endswith("f"):
            floats.append((struct.Struct("<" + fmt), offset))
        offset += struct.calcsize("<" + fmt)
    require(attributes and attributes[0] == ("POSITION", 0) and floats and floats[0][0].size == 12
            and floats[0][1] == 0, name + " requires XYZ float positions")
    targets = [item.findtext("format", "").strip() for item in root.findall("targets/target")
               if item.findtext("name", "").strip() == "D3D9"]
    require(len(targets) == 1 and re.fullmatch("[a-z0-9_]+", targets[0]),
            name + " has no unambiguous D3D9 target")
    target = Path(directory) / (targets[0] + ".xml")
    require(ET.parse(target).find("elements") is not None, "Invalid target " + str(target))
    return Layout(name, targets[0], offset, tuple(attributes), tuple(floats))


@dataclass(frozen=True)
class Group:
    start_index: int
    triangles: int
    first_vertex: int
    vertex_count: int


@dataclass(frozen=True)
class Mesh:
    layout: Layout
    vertices: bytes
    indices: tuple
    groups: tuple
    index_type: str

    @property
    def vertex_count(self):
        return len(self.vertices) // self.layout.stride

    def position(self, index):
        if not 0 <= index < self.vertex_count:
            raise IndexError(index)
        return struct.unpack_from("<3f", self.vertices, index * self.layout.stride)

    def check_palette(self, node_count):
        # SRC: lib/moo/vertex_formats.hpp::VertexXYZNUVIIIWWTB. The original
        # indices address 3 consecutive matrix rows per palette entry.
        require(self.layout.disk == "xyznuviiiwwtb", "Unsupported skin palette encoding")
        fields = dict(self.layout.attributes)
        iv, iw = fields["BLENDINDICES"], fields["BLENDWEIGHT"]
        for start in range(0, len(self.vertices), self.layout.stride):
            rows = struct.unpack_from("<3B", self.vertices, start + iv)
            weights = struct.unpack_from("<2B", self.vertices, start + iw)
            require(all(row % 3 == 0 and row < node_count * 3 for row in rows),
                    "Bone matrix outside render-set palette")
            require(sum(weights) <= 255, "Invalid skin weights")


def _label(raw):
    require(b"\0" in raw, "Unterminated BigWorld header format")
    return raw.split(b"\0", 1)[0].decode("ascii").lower()


def decode_mesh(vertices, primitive, layouts=None, directory=FORMATS):
    """SRC: lib/moo/primitive_file_structs.hpp, vertices.cpp and primitive.cpp.

    Keep the original packed normal, tangent, blend and texture fields. An OSE
    D3D9 target may have a different stride and needs its usual conversion.
    """
    require(len(vertices) >= _VERTICES.size and len(primitive) >= _INDICES.size,
            "Truncated vertex or index header")
    fmt, nv = _VERTICES.unpack_from(vertices)
    name = _label(fmt)
    if layouts is None:
        layouts = {}
    if name not in layouts:
        layouts[name] = declaration(name, directory)
    layout = layouts[name]
    data = vertices[_VERTICES.size:]
    require(nv > 0 and len(data) == nv * layout.stride, f"{name} vertex byte count mismatch")
    for start in range(0, len(data), layout.stride):
        for field, delta in layout.float_fields:
            require(all(map(math.isfinite, field.unpack_from(data, start + delta))),
                    "Non-finite vertex component")
    header, ni, ng = _INDICES.unpack_from(primitive)
    kind = _label(header)
    require(kind in ("list", "list32"), "Unknown index format " + kind)
    width = 2 if kind == "list" else 4
    table = _INDICES.size + width * ni
    require(ni > 0 and ni % 3 == 0 and ng > 0 and table + ng * _GROUP.size == len(primitive),
            "Index or triangle group length mismatch")
    indices = struct.unpack_from(f"<{ni}{'H' if width == 2 else 'I'}", primitive, _INDICES.size)
    require(max(indices) < nv, "Index exceeds vertex stream")
    groups = tuple(Group(*fields) for fields in _GROUP.iter_unpack(primitive[table:]))
    spans = []
    for group in groups:
        a = group.start_index
        b = a + group.triangles * 3
        lo = group.first_vertex
        hi = lo + group.vertex_count
        require(0 <= a < b <= ni and 0 <= lo < hi <= nv and a % 3 == 0, "Invalid group bounds")
        require(all(lo <= i < hi for i in indices[a:b]), "Index outside group vertex range")
        spans.append((a, b))
    cursor = 0
    for a, b in sorted(spans):
        require(a == cursor, "Overlapping or missing primitive group")
        cursor = b
    require(cursor == ni, "Unreferenced trailing triangles")
    return Mesh(layout, data, indices, groups, kind)
