"""Build an isolated, loose-file practice-scene overlay for the OSE client.

The original resource tree and both engine resource directories are read-only.
Each atlas variant gets its own model, visual and primitive stream because
ChunkModel does not consume X9's per-instance lightmapPath or uvTransform.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import struct
from zipfile import ZipFile
from io import BytesIO

from ..build_paths import GAME as _GAME, GAME_TREES
from ..resource_audit import Assets
from .audit import load_scene
from .mesh import FORMATS, bin_sections, decode_mesh, require
from .packed import assign_string, encode, texture_property
from .particles import adapt_particles


_REPO = Path(__file__).resolve().parents[3]
_STD = "shaders/std_effects/"
_BAKED = {_STD + "x9/lightonly_normalmap_bake_gi" + suffix + ".fx"
          for suffix in ("", "_cube", "_pbr")}
_SKIN = {_STD + "x9/lightonly_skinned_charactor_pbr_new.fx",
         _STD + "lightonly_skinned_effect.fx"}
_FLAT = {_STD + "lightonly.fx", _STD + "lightonly_hidable.fx"}
_HELPERS = ("objects/nos_block/", "objects/fow/", "objects/occluder/")


def shader_inventory(assets):
    """SRC: lib/moo/effect_helpers.cpp::loadEffectBinary reads 'effect'.

    Inspect container names only. OSE cannot use an arbitrary D3D shader
    stage or a X9 technique table as a complete ID3DXEffect binary.
    """
    bag = assets.bags["shaders"]
    count = Counter()
    candidates = 0
    for key in bag.entries:
        raw = bag.read(key)
        if raw[:4] == b"eN\xa1B":
            tags = bin_sections(raw).keys()
            count["bin"] += 1
        elif raw[:5] == b"EN\xa1b\0":
            tags = [name for name, _, _ in assets.packed.read(raw)["children"]]
            count["packed"] += 1
        elif raw[:4] == b"PK\x03\x04":
            with ZipFile(BytesIO(raw)) as archive:
                tags = archive.namelist()
            count["zip"] += 1
        else:
            count["other"] += 1
            continue
        candidates += int("effect" in tags)
    return dict(containers=dict(count), top_level_effect=candidates)


def choose_effect(source, layout, slots, atlas):
    """Map by verified input layout and bound textures, never substitute a PBR
    materialMap for the stock specularMap or synthesize a missing texture."""
    require("diffuseMap" in slots, "No usable diffuseMap in " + source)
    require(source in _BAKED | _SKIN | _FLAT, "Unmapped X9 effect " + source)
    require((source in _SKIN) == layout.skinned, "Skinning mismatch for " + source)
    fields = dict(layout.attributes)
    normal = ("TANGENT" in fields and "BINORMAL" in fields and "normalMap" in slots)
    spec = normal and "specularMap" in slots
    use = {"diffuseMap"}
    dual = bool(atlas and "TEXCOORD1" in fields and not layout.skinned)
    if dual:
        # normalmap_specmap_dual.fx and lightonly_dual.fx define DUAL_UV.
        # The corresponding .fxh samples diffuseMap2 with TEXCOORD1.
        shader = "normalmap_specmap_dual" if spec else "lightonly_dual"
        if spec:
            use.update(("normalMap", "specularMap"))
    else:
        shader = "lightonly"
        if normal:
            shader = "normalmap"
            use.add("normalMap")
        if spec:
            shader += "_specmap"
            use.add("specularMap")
        if layout.skinned:
            shader += "_skinned"
    return _STD + shader + ".fx", use, dual


def _material(section, original, geometry, scene, atlas, p, ose):
    slots = {key: scene.textures[value] for key, value in original.textures if scene.textures[value]}
    fx, use, dual = choose_effect(original.effect, geometry.mesh.layout, slots, atlas)
    require((ose / fx).is_file(), "Missing OSE shader " + fx)
    new, dropped = [], []
    for key, kind, value in section["children"]:
        if key in ("fx", "mfm"):
            continue
        if key == "property":
            name = p.value(value)
            if name in use:
                continue  # rebound below using the physical DDS path
            if name not in ("alphaTestEnable", "alphaReference", "doubleSided"):
                dropped.append(name)
                continue
        new.append((key, kind, value))
    new.append(("fx", 1, fx.encode("ascii")))
    bound = {name: slots[name] for name in sorted(use)}
    if dual:
        bound["diffuseMap2"] = atlas
    new.extend(texture_property(name, path) for name, path in bound.items())
    section["children"] = new
    return dict(source=original.source, effect=original.effect, target=fx,
                textures=bound, dropped=sorted(dropped),
                missing=[path for key, path in original.textures if not scene.textures[path]])


def _atlas_uv(raw, geometry, uv):
    """Offset only TEXCOORD1. Preserve vertex header, BSP, indices and padding."""
    mesh = geometry.mesh
    offset = 4
    for name, data in bin_sections(raw).items():
        if name == geometry.vertices:
            break
        offset += (len(data) + 3) & ~3
    else:
        raise ValueError("Missing UV vertex section")
    output = bytearray(raw)
    offset += 68 + dict(mesh.layout.attributes)["TEXCOORD1"]
    sx, sy, bx, by = uv
    require(sx > 0 and sy > 0 and all(map(math.isfinite, uv)), "Invalid X9 lightmap transform")
    for i in range(mesh.vertex_count):
        pos = offset + i * mesh.layout.stride
        u, v = struct.unpack_from("<ff", raw, pos)
        struct.pack_into("<ff", output, pos, sx * u + bx, sy * v + by)
    return bytes(output)


def _save(out, resource, data):
    """Only write new files under the caller's isolated directory."""
    dest = (out / resource).resolve()
    require(dest.is_relative_to(out), "Invalid overlay destination " + resource)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as stream:
        stream.write(data)


def _save_tree(out, resource, tree, packed):
    raw = encode(tree)
    require(packed.read(raw) == tree, "PackedSection round-trip mismatch " + resource)
    _save(out, resource, raw)


def _variant(item, base, scene, assets, out, ose):
    p = assets.packed
    model = p.read(assets.get(item.model))
    key = "nodefullVisual" if p.text(model, "nodefullVisual") else "nodelessVisual"
    source = p.text(model, key)
    assign_string(model, key, base)
    visual = p.read(assets.get(source + ".visual"))
    raw = assets.get(source + ".primitives")
    atlas = scene.lightmaps.get(item.lightmaps[0])
    require(not any(item.lightmaps[1:]), "Multiple X9 lightmap layers require another shader")
    geometries = scene.models[item.model]
    require(len(geometries) == 1, "Multiple vertex streams in " + source)
    geometry = geometries[0]
    require(geometry.visual == source and "/" not in geometry.vertices and "/" not in geometry.primitive,
            "Nonlocal geometry stream in " + source)
    bindings = []
    for render in p.children(visual, "renderSet"):
        for geo in p.children(render, "geometry"):
            for group in p.children(geo, "primitiveGroup"):
                original = geometry.materials[p.value(group)]
                section, = p.children(group, "material")
                bindings.append(_material(section, original, geometry, scene, atlas, p, ose))
    require(len(bindings) == len(geometry.materials), "Group count changed in " + source)
    use_atlas = any("diffuseMap2" in b["textures"] for b in bindings)
    if use_atlas:
        raw = _atlas_uv(raw, geometry, item.uv_transform)
    parts = bin_sections(raw)
    mesh = decode_mesh(parts[geometry.vertices], parts[geometry.primitive])
    require(mesh.indices == geometry.mesh.indices and mesh.groups == geometry.mesh.groups,
            "Geometry changed in " + source)
    _save_tree(out, base + ".model", model, p)
    _save_tree(out, base + ".visual", visual, p)
    _save(out, base + ".primitives", raw)
    return dict(source=item.model, original_visual=source, target=base + ".model",
                layout=mesh.layout.disk, bindings=bindings, atlas_used=use_atlas,
                atlas_path=item.lightmaps[0], uv=item.uv_transform, groups=len(bindings),
                skinned=mesh.layout.skinned)


def build_overlay(root, out, ose_res=None, *, include_helpers=True, copy_textures=False):
    """Generate a separate loose resource root. Never change the source or game."""
    root, out = Path(root).resolve(), Path(out).resolve()
    if ose_res is None:
        staged = _GAME / "res"
        ose_res = staged if (staged / _STD / "lightonly.fx").is_file() else FORMATS.parents[1]
    ose = Path(ose_res).resolve()
    for protected in (root / "client", *GAME_TREES, ose):
        require(not out.is_relative_to(protected.resolve()), "Use a separate overlay directory")
    require(not out.exists() or (out.is_dir() and not any(out.iterdir())), "Output must be new or empty")
    assets = Assets(root)
    scene = load_scene(root, assets=assets)
    inventory = shader_inventory(assets)
    p = assets.packed
    variants, mapping, skipped, counts = [], {}, [], Counter()
    particle_effects = {}
    source_items = iter(scene.instances)
    for chunk_path in scene.chunks:
        chunk = p.read(assets.get(chunk_path + ".chunk"))
        children = []
        for node in chunk["children"]:
            if node[0] == "particles":
                source = p.text(node[2], "resource")
                if source not in particle_effects:
                    tree, entry = adapt_particles(assets, source)
                    if entry["accepted"]:
                        target = "x9scene/practice/p%02d.xml" % len(particle_effects)
                        _save_tree(out, target, tree, p)
                        entry["target"] = target
                    particle_effects[source] = entry
                entry = particle_effects[source]
                entry["instances"].append(chunk_path)
                if not entry["target"]:
                    counts["omitted_particles"] += 1
                    continue
                assign_string(node[2], "resource", entry["target"])
                counts["particle_instances"] += 1
            if node[0] == "model":
                item = next(source_items)
                require(item.chunk == chunk_path and p.text(node[2], "resource") == item.model,
                        "Scene placement order mismatch")
                helper = item.model.lower().startswith(_HELPERS)
                if helper and not include_helpers:
                    skipped.append(dict(chunk=item.chunk, model=item.model))
                    continue
                key = item.model, item.lightmaps, item.uv_transform
                if key not in mapping:
                    base = "x9scene/practice/m%04d" % len(variants)
                    variant = _variant(item, base, scene, assets, out, ose)
                    mapping[key] = variant
                    variants.append(variant)
                variant = mapping[key]
                assign_string(node[2], "resource", variant["target"])
                if helper:
                    # Keep the original placement and collision model. X9's
                    # blocker, fog and occluder meshes are not colour passes.
                    node[2]["children"].append(("x9CollisionOnly",1,b"true"))
                counts["instances"] += 1
                counts["helpers"] += int(helper)
                counts["with_atlas"] += int(variant["atlas_used"])
                counts["unbound_atlas"] += int(bool(item.lightmaps[0]) and not variant["atlas_used"])
            children.append(node)
        chunk["children"] = children
        _save_tree(out, chunk_path + ".chunk", chunk, p)
        counts["chunks"] += 1
    require(next(source_items, None) is None, "Unused scene instances")
    textures = sorted({path for v in variants for b in v["bindings"] for path in b["textures"].values()}
                      | {row["texture"] for entry in particle_effects.values() for row in entry["accepted"]})
    counts["particle_layers"] = sum(len(e["accepted"]) for e in particle_effects.values())
    counts["omitted_particle_layers"] = sum(len(e["skipped"]) for e in particle_effects.values())
    if copy_textures:
        for path in textures:
            _save(out, path, assets.get(path))
    counts.update(variants=len(variants), textures=len(textures), omitted_helpers=len(skipped))
    original_fx = sorted({b["effect"] for variant in variants for b in variant["bindings"]})
    missing_particle_textures = sorted({
        row["source_texture"] for entry in particle_effects.values() for row in entry["skipped"]
        if "source_texture" in row and not row["texture"]
    })
    report = dict(counts=dict(counts), original_shaders=inventory, particles=particle_effects,
                  ose_original_paths={fx: (ose / fx).is_file() for fx in original_fx},
                  client_game_original_paths={fx: (root / "client/game" / fx).is_file() for fx in original_fx},
                  missing_textures=sorted(path for path, mapped in scene.textures.items() if not mapped),
                  missing_lightmaps=sorted(path for path, mapped in scene.lightmaps.items() if not mapped),
                  missing_particle_textures=missing_particle_textures,
                  texture_paths=textures, textures_copied=copy_textures,
                  dependencies=sorted({b["target"] for v in variants for b in v["bindings"]}),
                  chunks=sorted(scene.chunks), variants=variants, omitted=skipped,
                  runtime_verified=False, original_effects_restored=False)
    report["all_source_textures_resolved"] = not (
        report["missing_textures"] or report["missing_lightmaps"] or missing_particle_textures)
    _save(out, "x9scene/materials.json", (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ose-res", type=Path)
    parser.add_argument("--omit-helpers", action="store_true", help="Visual preview only, omits helper collision models")
    parser.add_argument("--copy-textures", action="store_true", help="Stage referenced DDS files for loose loading")
    parser.add_argument("--strict", action="store_true", help="Exit 2 if any original texture or atlas is missing")
    args = parser.parse_args()
    report = build_overlay(args.root, args.output, args.ose_res,
                           include_helpers=not args.omit_helpers, copy_textures=args.copy_textures)
    print(json.dumps({k: v for k, v in report.items() if k not in
                      ("variants", "omitted", "texture_paths", "chunks", "particles")}, indent=2))
    return 2 if args.strict and not report["all_source_textures_resolved"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
