"""Partition X9 skin streams for the stock D3D9 world matrix palette."""
from copy import deepcopy
import re
import struct

from ..scene.mesh import bin_sections, decode_mesh, require
from ..scene.packed import assign_string


def shader_limit(ose):
    # SRC: skinned_effect_include.fxh::transformPos reads three consecutive
    # float4s. OSE 14.4.1 declares g_world[51], only 17 distinct matrices.
    include = ose / "shaders/std_effects/skinned_effect_include.fxh"
    decl = re.search(r"float4\s+g_world\[(\d+)\]\s*:\s*WorldPalette", include.read_text("utf8"))
    require(decl and int(decl[1]) % 3 == 0, "Unknown OSE skinning palette declaration")
    # INDEX_SCALE_FACTOR=256.5 must truncate row*256.5/255 back to row.
    limit = int(decl[1]) // 3
    require(limit > 0 and all(int(i * 256.5 / 255) == i for i in range(0, 3 * limit, 3)),
            "Incompatible OSE skinning index scale")
    return limit


def _container(streams):
    def pad(data):
        return data + bytes(-len(data) % 4)

    data, directory = bytearray(), bytearray()
    for key, raw in streams.items():
        name = key.encode("ascii")
        data.extend(pad(raw))
        directory.extend(struct.pack("<I16xI", len(raw), len(name)) + pad(name))
    return b"eN\xa1B" + data + directory + struct.pack("<I", len(directory))


def _ranges(mesh, offset, limit):
    # Keep triangle order. Include the indices on zero-weight channels: the
    # HLSL vertex shader still fetches all three matrices unconditionally.
    stride = mesh.layout.stride
    start, active = 0, set()
    for i in range(0, len(mesh.indices), 3):
        rows = {row for idx in mesh.indices[i:i+3]
                for row in mesh.vertices[idx*stride+offset:idx*stride+offset+3]}
        require(len(rows) <= limit, "Triangle exceeds the shader palette")
        if len(active | rows) > limit:
            yield mesh.indices[start:i], sorted(active)
            start, active = i, set()
        active.update(rows)
    yield mesh.indices[start:], sorted(active)


def split_palette(p, render, raw, name, limit):
    """Remap only BLENDINDICES and local vertex IDs, preserving all other bytes."""
    nodes = [item for item in render["children"] if item[0] == "node"]
    if len(nodes) <= limit:
        return [render], raw
    sections = bin_sections(raw)
    geo, = p.children(render, "geometry")
    source_v = sections[p.text(geo, "vertices")]
    source_i = sections[p.text(geo, "primitive")]
    mesh = decode_mesh(source_v, source_i)
    mesh.check_palette(len(nodes))
    require(source_i.startswith(b"list\0") and len(mesh.groups) == 1, "Expected a single list primitive")
    stride = mesh.layout.stride
    offset = dict(mesh.layout.attributes)["BLENDINDICES"]
    renders, streams = [], {}
    for index, (original, rows) in enumerate(_ranges(mesh, offset, limit)):
        # SRC: lib/moo/vertices.cpp::Vertices pre-multiplies numNodes by 3.
        remap = {row: j * 3 for j, row in enumerate(rows)}
        ids = {idx: j for j, idx in enumerate(dict.fromkeys(original))}
        vertices = bytearray(source_v[:64] + struct.pack("<I", len(ids)))
        for src in ids:
            start = src * stride
            vertex = bytearray(mesh.vertices[start:start+stride])
            vertex[offset:offset+3] = bytes(remap[b] for b in vertex[offset:offset+3])
            vertices.extend(vertex)
        indices = source_i[:64] + struct.pack("<II", len(original), 1)
        indices += struct.pack(f"<{len(original)}H", *(ids[i] for i in original))
        indices += struct.pack("<4I", 0, len(original) // 3, 0, len(ids))
        verified = decode_mesh(bytes(vertices), indices)
        verified.check_palette(len(rows))
        chunk = deepcopy(render)
        chunk["children"] = [item for item in chunk["children"] if item[0] != "node"]
        chunk["children"].extend(nodes[row // 3] for row in rows)
        chunk_geo, = p.children(chunk, "geometry")
        key = "%s_%02d" % (name, index)
        assign_string(chunk_geo, "vertices", key + ".vertices")
        assign_string(chunk_geo, "primitive", key + ".indices")
        streams[key + ".vertices"] = bytes(vertices)
        streams[key + ".indices"] = indices
        renders.append(chunk)
    return renders, _container(streams)
