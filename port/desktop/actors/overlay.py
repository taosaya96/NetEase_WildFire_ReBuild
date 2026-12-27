"""Assemble Su Luo's default practice outfit on the original base skeleton.

Read data declarations without running game scripts. Partition large skinning
palettes for OSE and bind stock effects to real diffuse and normal maps.
"""
import ast
import json
from pathlib import Path
import re
import struct
from types import SimpleNamespace

from ..resource_audit import Assets
from ..scene.audit import IDENTITY, _material, _vector, compose
from ..build_paths import GAME as _GAME, GAME_TREES
from ..scene.materials import _save, _save_tree
from ..scene.mesh import FORMATS, bin_sections, decode_mesh, require
from ..scene.packed import assign_string, texture_property
from .palette import shader_limit, split_palette


HERO_ID = 3
BASE = "char/hero/%04d" % HERO_ID
TARGET = "x9actors/%04d" % HERO_ID
STD = "shaders/std_effects/"


def _table(path):
    source = path.read_text("utf8").split("from utils import convert_to_const", 1)[0]
    assignment = ast.parse(source, filename=str(path)).body[0]
    require(isinstance(assignment, ast.Assign) and len(assignment.targets) == 1
            and isinstance(assignment.targets[0], ast.Name) and assignment.targets[0].id == "data",
            "Unexpected data declaration " + str(path))
    return ast.literal_eval(assignment.value)


def _outfit(root):
    src = root / "research/ENTITIES_PY"
    common = src / "common/common_data"
    practice = _table(common / "practice_bot_config_data.py")[HERO_ID]
    name = _table(common / "hero_info_data.py")[HERO_ID]["name"].decode("gbk")
    outfit = _table(src / "client/client_data/hero_model_data.py")[HERO_ID]["default_fashion"]
    parts, weapons = {}, {}
    # SRC: client/helper/fashiontool.py::_gen_fashion_path_helper (ModelLevel 1).
    # The weapon is separate in client/helper/weaponmodel.py::load_sword_models.
    for identifier in outfit.split(";"):
        match = re.fullmatch(r"([0-9]{4})_([a-z]+)_([0-9]{3})", identifier)
        require(match and int(match[1]) == HERO_ID, "Unexpected fashion identifier " + identifier)
        kind = match[2]
        require(kind not in parts and kind not in weapons, "Duplicate part " + identifier)
        if kind == "sword":
            weapons["sword"] = BASE + "/sword/a" + match[3]
            weapons["sheath"] = BASE + "/sword/b" + match[3]
        else:
            parts[kind] = BASE + "/" + kind + "/" + identifier
    require(set(parts) == {"body", "face", "hair", "armor"} and weapons, "Changed practice outfit")
    return dict(hero_id=HERO_ID, name=name, default_fashion=outfit, practice=practice), parts, weapons


def _join_primitives(resources):
    """Preserve every BinSection directory record, alignment and stream byte.

    SRC: lib/resmgr/bin_section.cpp::introspect uses sizes in file order,
    and a trailing directory length rather than absolute stream offsets.
    """
    streams, data, records = {}, bytearray(), bytearray()
    for raw in resources:
        pieces = bin_sections(raw)
        require(not streams.keys() & pieces.keys(), "Duplicate actor primitive names")
        streams.update(pieces)
        pos = len(raw) - 4 - struct.unpack_from("<I", raw, len(raw) - 4)[0]
        data.extend(raw[4:pos])
        records.extend(raw[pos:-4])
    joined = b"eN\xa1B" + data + records + struct.pack("<I", len(records))
    require(bin_sections(joined) == streams, "Actor primitive assembly mismatch")
    return joined


def _skeleton(p, doc):
    # SRC: lib/moo/node.cpp::load and lib/model/nodefull_model.cpp::load.
    root, = p.children(doc, "node")
    require(_vector(p, root, "transform", 12) == IDENTITY, "Unexpected actor root")
    parents, world = {}, {}

    def visit(node, parent):
        name = p.text(node, "identifier")
        require(name and name not in world, "Duplicate or unnamed actor bone " + name)
        parents[name] = parent
        matrix = _vector(p, node, "transform", 12)
        world[name] = compose(matrix, world[parent]) if parent else matrix
        for child in p.children(node, "node"):
            visit(child, name)

    visit(root, None)
    return parents, world


def _bind(assets, refs, section, skinned, ose):
    p = assets.packed
    source = _material(assets, refs, section)
    mid = "skinned_" if skinned else ""
    require(source.effect == STD + "x9/lightonly_" + mid + "charactor_pbr_new.fx",
            "Unknown actor effect " + source.effect)
    target = STD + ("normalmap_skinned.fx" if skinned else "normalmap.fx")
    require((ose / target).is_file(), "Missing OSE effect " + target)
    resolved = {slot: refs.textures[path] for slot, path in source.textures}
    require(all(resolved.get(slot) for slot in ("normalMap", "diffuseMap", "maskMap")),
            "Unresolved original actor textures " + source.source)
    # Keep X9 dye masks in the inventory. They are not OSE specular maps.
    bound = {slot: resolved[slot] for slot in ("normalMap", "diffuseMap")}
    retained, dropped = [], []
    for item in section["children"]:
        key, _, value = item
        if key == "property":
            prop = p.value(value)
            if prop in bound:
                continue
            if prop not in ("alphaTestEnable", "alphaReference", "doubleSided"):
                dropped.append(prop)
                continue
        retained.append(item)
    section["children"] = retained
    assign_string(section, "fx", target)
    section["children"].extend(texture_property(k, path) for k, path in bound.items())
    return dict(source=source.effect, target=target, original=dict(source.textures),
                textures=bound, unbound=dropped)


def _piece(assets, path, refs, ose, base=None):
    p = assets.packed
    model = p.read(assets.get(path + ".model"))
    require(p.text(model, "nodefullVisual") == path, "Different visual in " + path)
    visual = p.read(assets.get(path + ".visual"))
    parents, matrices = _skeleton(p, visual)
    skinned = base is not None
    if skinned:
        base_parents, matrices = base
        require(parents.items() <= base_parents.items(), "Different bone hierarchy in " + path)
    raw = assets.get(path + ".primitives")
    sections = bin_sections(raw)
    render, = p.children(visual, "renderSet")
    nodes = [p.value(value, kind) for key, kind, value in render["children"] if key == "node"]
    require(nodes and all(node in matrices for node in nodes), "Missing actor palette in " + path)
    # The original sheath is a rigid render set parented to Box002.
    require(bool(p.children(render, "treatAsWorldSpaceObject")[0]) == skinned,
            "Inconsistent actor render set in " + path)
    geo, = p.children(render, "geometry")
    vertex, index = p.text(geo, "vertices"), p.text(geo, "primitive")
    # The original sword also carries a BSP and its material identifiers.
    require({vertex, index} <= sections.keys()
            and sections.keys() - {vertex, index} <= (set() if skinned else {"bsp2", "bsp2_materials"}),
            "Unexpected actor streams in " + path)
    mesh = decode_mesh(sections[vertex], sections[index])
    require(mesh.layout.disk == ("xyznuviiiwwtb" if skinned else "xyznuvtb"),
            "Unexpected actor vertex layout " + mesh.layout.disk)
    if skinned:
        mesh.check_palette(len(nodes))
    else:
        require(len(nodes) == 1, "Ambiguous rigid attachment")
    group, = p.children(geo, "primitiveGroup")
    require(len(mesh.groups) == 1 and p.value(group) == 0, "Unexpected actor primitive group")
    material, = p.children(group, "material")
    binding = _bind(assets, refs, material, skinned, ose)
    bounds, = p.children(visual, "boundingBox")
    info = dict(source=path + ".model", palette=len(nodes), vertices=mesh.vertex_count,
                triangles=len(mesh.indices) // 3, layout=mesh.layout.disk, binding=binding,
                minimum=_vector(p, bounds, "min", 3), maximum=_vector(p, bounds, "max", 3))
    return model, visual, render, raw, info


def _save_model(assets, out, target, model, visual, raw):
    assign_string(model, "nodefullVisual", target)
    _save_tree(out, target + ".model", model, assets.packed)
    _save_tree(out, target + ".visual", visual, assets.packed)
    _save(out, target + ".primitives", raw)
    return target + ".model"


def build_actor_overlay(root, out, ose_res=None, *, idle=False):
    """Return a JSON-compatible manifest and stage a standalone loose actor root."""
    root, out = Path(root).resolve(), Path(out).resolve()
    if ose_res is None:
        staged = _GAME / "res"
        ose_res = staged if (staged / STD / "normalmap_skinned.fx").is_file() else FORMATS.parents[1]
    ose = Path(ose_res).resolve()
    for protected in (root / "client", *GAME_TREES, ose):
        require(not out.is_relative_to(protected.resolve()), "Use a separate actor overlay directory")
    require(not out.exists() or (out.is_dir() and not any(out.iterdir())), "Output must be new or empty")
    report, parts, weapons = _outfit(root)
    assets = Assets(root)
    p = assets.packed
    refs = SimpleNamespace(effects={}, textures={})
    base = BASE + "/base"
    model = p.read(assets.get(base + ".model"))
    require(p.text(model, "nodefullVisual") == base, "Unexpected base skeleton")
    doc = p.read(assets.get(base + ".visual"))
    skeleton = _skeleton(p, doc)
    parents, matrices = skeleton
    require({"HP_hand_right", "HP_hand_left"} <= parents.keys(), "Missing weapon attachment nodes")
    # Use the complete original base tree and bounds, but the exact render
    # sets/streams chosen by default_fashion, not the old preview meshes.
    doc["children"] = [item for item in doc["children"] if item[0] != "renderSet"]
    body, resources, attachments = {}, [], {}
    limit = shader_limit(ose)
    report["palette_limit"] = limit
    for name, path in parts.items():
        _, _, render, raw, body[name] = _piece(assets, path, refs, ose, skeleton)
        renders, raw = split_palette(p, render, raw, name, limit)
        body[name]["render_palettes"] = [len(p.children(r, "node")) for r in renders]
        doc["children"].extend(("renderSet", 0, r) for r in renders)
        resources.append(raw)
    merged = _join_primitives(resources)
    for name, path in weapons.items():
        attachments[name] = _piece(assets, path, refs, ose)
    if idle:
        from .animation import idle_animation
        report["idle"], data = idle_animation(root, assets, TARGET, parents, doc, model)
        _save(out, report["idle"]["target"], data)
    report["model"] = _save_model(assets, out, TARGET + "/body", model, doc, merged)
    report["parts"] = body
    report["weapons"] = {}
    for name, (model, visual, _, raw, info) in attachments.items():
        info["model"] = _save_model(assets, out, TARGET + "/" + name, model, visual, raw)
        report["weapons"][name] = info
    for path in sorted(set(refs.textures.values())):
        _save(out, path, assets.get(path))
    report.update(textures=refs.textures, skeleton=base + ".visual", runtime_verified=False,
                  minimum=[min(part["minimum"][i] for part in body.values()) for i in range(3)],
                  maximum=[max(part["maximum"][i] for part in body.values()) for i in range(3)],
                  attachments={name: list(matrices[name][9:]) for name in ("HP_hand_right", "HP_hand_left")},
                  counts=dict(nodes=len(parents), parts=len(body), textures=len(set(refs.textures.values())),
                              vertices=sum(part["vertices"] for part in body.values()),
                              triangles=sum(part["triangles"] for part in body.values())))
    _save(out, "x9actors/actor.json", (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return report
