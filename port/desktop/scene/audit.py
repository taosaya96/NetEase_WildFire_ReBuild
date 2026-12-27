"""Load local X9 scene data and identify the OSE 14.4.1 integration gaps."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import math
import struct

from ..resource_audit import Assets, xml
from .mesh import FORMATS, Mesh, bin_sections, decode_mesh, require


PRACTICE = "universes/eg/zd_gangtyztest"
IDENTITY = (1., 0., 0., 0., 1., 0., 0., 0., 1., 0., 0., 0.)


def _vector(p, section, key, length):
    item = next(((t, v) for k, t, v in section["children"] if k == key), None)
    require(item is not None, "Missing " + key)
    value = p.value(item[1], item[0])
    require(isinstance(value, list) and len(value) == length and all(map(math.isfinite, value)),
            "Bad float vector " + key)
    return tuple(value)


def transform(matrix, point):
    """BigWorld row vector multiplied by a 4x3 affine matrix."""
    x, y, z = point
    return tuple(x * matrix[j] + y * matrix[3 + j] + z * matrix[6 + j] + matrix[9 + j]
                 for j in range(3))


def compose(local, parent):
    """Apply a model transform in its containing chunk."""
    return tuple(sum(local[i * 3 + k] * parent[k * 3 + j] for k in range(3))
                 + (parent[9 + j] if i == 3 else 0.)
                 for i in range(4) for j in range(3))


@dataclass(frozen=True)
class Material:
    name: str
    source: str
    effect: str
    textures: tuple   # (parameter, original resource ID)


@dataclass(frozen=True)
class Geometry:
    visual: str
    vertices: str
    primitive: str
    nodes: tuple
    mesh: Mesh
    materials: tuple  # ordered by primitive group index


@dataclass(frozen=True)
class Instance:
    chunk: str
    model: str
    world: tuple
    lightmaps: tuple
    uv_transform: tuple


@dataclass
class Scene:
    path: str
    settings: dict
    chunks: dict
    models: dict
    instances: list
    textures: dict
    effects: dict
    lightmaps: dict

    def resource_paths(self):
        """Verified BAG names accepted by port/desktop/bag/paths.py::build_paths."""
        paths = {self.path + "/space.settings"}
        paths.update(key + ext for key in self.chunks for ext in (".chunk", ".cdata"))
        paths.update(self.models)
        for geometry in self.models.values():
            for g in geometry:
                paths.update((g.visual + ".visual", g.visual + ".primitives"))
                paths.update(mat.source for mat in g.materials if mat.source.lower().endswith(".mfm"))
        for table in (self.textures, self.effects, self.lightmaps):
            paths.update(item for item in table.values() if item)
        return {path.replace("\\", "/").lower() for path in paths}

    def static_groups(self):
        """Yield original static geometry and group ranges, including helpers.

        The cursor for a group is in *index* units. Packed attributes remain
        in their disk formats and positions are local to the model.
        """
        for item in self.instances:
            for geo in self.models[item.model]:
                if not geo.mesh.layout.skinned:
                    for group, material in zip(geo.mesh.groups, geo.materials, strict=True):
                        yield item, geo.mesh, group, material

    def summary(self, details=False):
        geometries = [geo for group in self.models.values() for geo in group]
        layouts = {g.mesh.layout.disk: g.mesh.layout for g in geometries}
        placements = Counter(obj.model for obj in self.instances)
        missing_fx = sorted(k for k, v in self.effects.items() if not v)
        missing_tex = sorted(k for k, v in self.textures.items() if not v)
        legacy = sum("terrain" in row["cdata"] and "terrain2" not in row["cdata"]
                     for row in self.chunks.values())
        linked = sum(row["tags"].get("terrain", 0) for row in self.chunks.values())
        # SRC: lib/chunk/chunk_space.cpp::addMapping checks TerrainSettings::init.
        # lib/terrain/terrain_settings.cpp:180 assumes terrain 1 if missing.
        # lib/terrain/base_terrain_block.cpp:25-79 rejects versions below 2.
        blockers = []
        if self.settings["terrain_version"] is None:
            blockers.append("Missing terrain settings default to unsupported terrain 1 in OSE")
        elif self.settings["terrain_version"] != 200:
            blockers.append("OSE TerrainSettings requires version 200")
        if legacy and linked:
            blockers.append("Chunk terrain points to legacy terrain data")
        if missing_fx:
            blockers.append("Unresolved .fx and standard .fxo resource paths")
        if missing_tex:
            blockers.append("Unresolved material texture paths")
        if not all(self.lightmaps.values()):
            blockers.append("Unresolved lightmap paths")
        result = dict(space=self.path, settings=self.settings, chunks=len(self.chunks),
                      resource_paths=len(self.resource_paths()),
                      chunk_terrain_tags=linked, legacy_cdata=legacy,
                      model_instances=len(self.instances), model_resources=len(self.models),
                      geometries=len(geometries),
                      vertex_count=sum(g.mesh.vertex_count for g in geometries),
                      index_count=sum(len(g.mesh.indices) for g in geometries),
                      group_count=sum(len(g.mesh.groups) for g in geometries),
                      model_triangles=sum(len(g.mesh.indices) // 3 for g in geometries),
                      instance_triangles=sum(placements[k] * len(g.mesh.indices) // 3
                                             for k, geometry in self.models.items() for g in geometry),
                      static_triangles=sum(gr.triangles for _, _, gr, _ in self.static_groups()),
                      skinned_models=sorted(name for name, geo in self.models.items()
                                            if any(g.mesh.layout.skinned for g in geo)),
                      formats={k: dict(models=sum(g.mesh.layout.disk == k for g in geometries),
                                       stride=v.stride, attributes=v.attributes, target=v.target)
                               for k, v in sorted(layouts.items())},
                      material_paths=len(self.textures), unresolved_textures=missing_tex,
                      lightmap_paths=len(self.lightmaps), resolved_lightmaps=sum(map(bool, self.lightmaps.values())),
                      unresolved_effects=missing_fx, blockers=blockers,
                      runtime_verified=False)
        decoded = [record["terrain"] for record in self.chunks.values() if "terrain" in record]
        if decoded:
            result["terrain_inspection"] = dict(
                blocks=len(decoded),
                versions=dict(Counter(hex(record["version"]) for record in decoded)),
                samples=sum(record["height_samples"] for record in decoded),
                min_height=min(record["height_min"] for record in decoded),
                max_height=max(record["height_max"] for record in decoded),
                holes=sum(record["hole_count"] for record in decoded))
        if details:
            result.update(chunks_detail=self.chunks, effects=self.effects,
                          textures=self.textures, lightmaps=self.lightmaps,
                          verified_resources=sorted(self.resource_paths()))
            result["models"] = {name: [dict(visual=g.visual, vertices=g.vertices, primitive=g.primitive,
                                                 format=g.mesh.layout.disk, vertices_count=g.mesh.vertex_count,
                                                 index_type=g.mesh.index_type, indices=len(g.mesh.indices),
                                                 nodes=g.nodes, groups=[vars(group) for group in g.mesh.groups],
                                                 materials=[vars(mat) for mat in g.materials])
                                       for g in geometry] for name, geometry in self.models.items()}
            result["placements"] = [vars(obj) for obj in self.instances]
        return result


def _find(assets, paths, texture=False):
    """Resolve exact BAG IDs first. Validate DDS headers before accepting them."""
    for path in paths:
        try:
            raw = assets.get(path)
        except KeyError:
            continue
        require(bool(raw), "Empty resource " + path)
        if texture and path.lower().endswith(".dds"):
            require(len(raw) > 128 and raw[:4] == b"DDS " and struct.unpack_from("<I", raw, 4)[0] == 124
                    and min(struct.unpack_from("<II", raw, 12)) > 0, "Invalid DDS " + path)
        return path
    return None


def _texture(assets, store, path):
    if path not in store:
        # SRC: lib/moo/texture_manager.cpp::prepareResource.
        dds = str(PurePosixPath(path).with_suffix(".dds"))
        compressed = str(PurePosixPath(path).with_suffix(".c.dds"))
        store[path] = _find(assets, dict.fromkeys((path, dds, compressed)), texture=True)


def _material(assets, scene, section):
    p = assets.packed
    source = p.text(section, "fx")
    require(source, "Missing material effect")
    params = {}
    if source.lower().endswith(".mfm"):
        base = p.read(assets.get(source))
        effect = p.text(base, "fx")
        layers = (base, section)
    else:
        effect, layers = source, (section,)
    require(effect, "Empty effect reference " + source)
    if effect not in scene.effects:
        # SRC: lib/moo/effect_helpers.cpp::fxoName, empty macro infix.
        compiled = str(PurePosixPath(effect).with_suffix(".fxo"))
        scene.effects[effect] = _find(assets, (effect, compiled))
    for settings in layers:
        for prop in p.children(settings, "property"):
            tex = p.text(prop, "Texture")
            if tex:
                params[p.value(prop)] = tex
    for path in params.values():
        _texture(assets, scene.textures, path)
    return Material(p.text(section, "identifier"), source, effect, tuple(params.items()))


def _model(assets, scene, name, layouts, formats):
    p = assets.packed
    model = p.read(assets.get(name))
    visual = p.text(model, "nodefullVisual") or p.text(model, "nodelessVisual")
    require(visual, "Missing visual reference in " + name)
    doc = p.read(assets.get(visual + ".visual"))
    parts = bin_sections(assets.get(visual + ".primitives"))
    roots = p.children(doc, "node")
    require(len(roots) == 1 and _vector(p, roots[0], "transform", 12) == IDENTITY,
            "Unsupported visual root in " + visual)
    root_id = p.text(roots[0], "identifier")
    palette = set()
    pending = list(roots)
    while pending:
        node = pending.pop()
        palette.add(p.text(node, "identifier"))
        pending.extend(p.children(node, "node"))
    result = []
    # SRC: lib/moo/visual.cpp:694-748. PackedSection::asString maps a type 5
    # payload back to base64, including section names such as "vertices".
    for render in p.children(doc, "renderSet"):
        nodes = tuple(p.value(value, t) for key, t, value in render["children"] if key == "node")
        require(nodes and set(nodes).issubset(palette), "Missing render-set bone in " + visual)
        for geo in p.children(render, "geometry"):
            vertex, index = p.text(geo, "vertices"), p.text(geo, "primitive")
            require(vertex in parts and index in parts,
                    f"{visual} missing streams {vertex!r}, {index!r}")
            mesh = decode_mesh(parts[vertex], parts[index], layouts, formats)
            if mesh.layout.skinned:
                mesh.check_palette(len(nodes))
            else:
                require(nodes == (root_id,), "Non-root static node in " + visual)
            materials = [None] * len(mesh.groups)
            for pg in p.children(geo, "primitiveGroup"):
                i = p.value(pg)
                require(type(i) is int and 0 <= i < len(materials) and materials[i] is None,
                        "Invalid primitive group mapping in " + visual)
                sections = p.children(pg, "material")
                require(len(sections) == 1, "Missing or ambiguous material in " + visual)
                materials[i] = _material(assets, scene, sections[0])
            require(all(materials), "Incomplete primitive group mapping in " + visual)
            result.append(Geometry(visual, vertex, index, nodes, mesh, tuple(materials)))
    require(result, "No geometry in " + visual)
    return tuple(result)


def load_scene(root, path=PRACTICE, *, assets=None, formats=FORMATS, terrain_parser=None):
    """Read BAG resources and return validated disk geometry and local placements.

    An optional parse_terrain callback may decode terrain section bytes. No
    geometry mapping, terrain substitution, material rewrite or render occurs.
    """
    assets = assets if assets is not None else Assets(Path(root))
    p = assets.packed
    path = path.rstrip("/")
    root_xml = xml(assets.get(path + "/space.settings"))
    bounds = tuple(int(root_xml.findtext("bounds/" + key)) for key in ("minX", "maxX", "minY", "maxY"))
    xmin, xmax, zmin, zmax = bounds
    require(-16 <= xmin <= xmax < 16 and -16 <= zmin <= zmax < 16, "Unsupported chunk directory layout")
    total = int(root_xml.findtext("totalChunk"))
    size = float(root_xml.findtext("chunkSize", "100"))
    require(math.isfinite(size) and size > 0, "Invalid chunk size")
    require(total == (xmax - xmin + 1) * (zmax - zmin + 1), "Chunk count differs from declared bounds")
    terrain = root_xml.find("terrain")
    settings = dict(bounds=bounds, chunk_size=size, tile_count=total,
                    far_plane=float(root_xml.findtext("farPlane")),
                    terrain_version=None if terrain is None else int(terrain.findtext("version", "0")))
    scene = Scene(path, settings, {}, {}, [], {}, {}, {})
    layouts = {}
    for x in range(xmin, xmax + 1):
        for z in range(zmin, zmax + 1):
            key = f"{path}/{x & 65535:04x}{z & 65535:04x}o"
            chunk = p.read(assets.get(key + ".chunk"))
            parts = bin_sections(assets.get(key + ".cdata"))
            matrix = _vector(p, chunk, "transform", 12)
            require(matrix == IDENTITY[:9] + (x * size, 0., z * size), "Unexpected chunk transform " + key)
            tags = Counter(k for k, t, v in chunk["children"])
            report = dict(grid=(x, z), tags=dict(tags), cdata={k: len(v) for k, v in parts.items()})
            if "terrain" in parts:
                terrain = parts["terrain"]
                require(len(terrain) >= 16, "Short terrain header " + key)
                version, width, height, spacing = struct.unpack_from("<IIIf", terrain)
                report["legacy_header"] = dict(tag=version, width=width, height=height, spacing=spacing)
                if terrain_parser is not None:
                    report["terrain"] = terrain_parser(terrain).summary()
            scene.chunks[key] = report
            for model in p.children(chunk, "model"):
                name = p.text(model, "resource")
                if name not in scene.models:
                    scene.models[name] = _model(assets, scene, name, layouts, formats)
                local = _vector(p, model, "transform", 12)
                uv = _vector(p, model, "uvTransform", 4)
                maps = tuple(p.text(model, k) for k in ("lightmapPath", "lightmapPath1", "lightmapPath2"))
                for tex in maps:
                    if tex:
                        _texture(assets, scene.lightmaps, tex)
                scene.instances.append(Instance(key, name, compose(local, matrix), maps, uv))
    return scene
