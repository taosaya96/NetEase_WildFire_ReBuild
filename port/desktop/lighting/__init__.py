"""Opt-in lighting for a generated X9 practice overlay.

Call apply_lighting(overlay, ose_res) *after* scene.materials.build_overlay.
Pass enabled=False to restore the stock OSE bindings in this overlay.
"""
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED

from ..scene.mesh import require
from ..scene.packed import assign_string, encode


HERE = Path(__file__).resolve().parent
STD = "shaders/std_effects/"
SOURCES = {STD + "x9/lightonly_normalmap_bake_gi" + suffix + ".fx"
           for suffix in ("", "_cube", "_pbr")}
STOCK = {STD + "lightonly_dual.fx": "flat", STD + "normalmap_specmap_dual.fx": "normal"}


def _reader():
    # The scene generator imports the existing project reader. A standalone
    # run against a cached overlay can also use WF_PROJECT_ROOT.
    if "packed_xml" not in sys.modules:
        root = os.environ.get("WF_PROJECT_ROOT")
        if root:
            sys.path.insert(0, str(Path(root) / "viewer-webgpu"))
    import packed_xml
    return packed_xml


def _validate_path(folder, relative):
    target = (folder / relative).resolve()
    require(target.is_relative_to(folder), "Lighting resource outside generated overlay")
    return target


def _write(path, body):
    """Publish a complete resource, never a partially written file."""
    if path.is_file() and path.read_bytes() == body:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        stream.write(body)
    try:
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def _fxo(data):
    # SRC: lib/moo/effect_helpers.cpp::loadEffectBinary asks the ZipSection
    # for its 'effect' entry. Source changes invalidate the name, not an OSE
    # global cache or a file under the original resource tree.
    require(len(data) > 16, "Empty compiled D3D9 effect")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        output.writestr(ZipInfo("effect"), data, compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


def _valid(path):
    if not path.is_file():
        return False
    try:
        with ZipFile(path) as data:
            return data.namelist() == ["effect"] and len(data.read("effect")) > 16
    except (BadZipFile, OSError):
        return False


def _effects(headers, overlay, kinds):
    """Precompile both OSE pipeline infixes using the project Win32 toolchain."""
    from ..build_client import environment
    source = (HERE / "x9_baked.fx").read_bytes()
    compiler = HERE / "compile.cpp"
    key = sha256(source + compiler.read_bytes())
    for name in ("lightonly.fx", "normalmap_specmap.fx", "stdinclude.fxh"):
        require((headers / name).is_file(), "Missing OSE shader " + name)
    for path in sorted([*headers.glob("*.fxh"), headers / "lightonly.fx", headers / "normalmap_specmap.fx"]):
        key.update(path.name.encode("utf8") + b"\0" + path.read_bytes())
    version = key.hexdigest()[:16]
    effects = {kind: STD + "wf_x9_" + kind + "_" + version + ".fx" for kind in sorted(kinds)}
    jobs = []
    output = {}
    for kind, resource in effects.items():
        effect = _validate_path(overlay, resource)
        rendered = ("#define X9_BUMPED %d\n" % int(kind == "normal")).encode() + source
        output[effect] = rendered
        for infix in (1, 0):
            cache = effect.with_suffix(".%s.fxo" % infix)
            if not _valid(cache):
                jobs.append((effect, infix, cache))
    if jobs:
        env = environment()
        cl = shutil.which("cl.exe", path=env["PATH"])
        if not cl:
            raise FileNotFoundError("Project Win32 C++ compiler")
        with tempfile.TemporaryDirectory(dir=overlay) as staging:
            work = Path(staging)
            helper = work / "compile.exe"
            subprocess.run([cl, "/nologo", "/MD", "/EHsc", "/O2", "/std:c++14",
                            str(compiler), "/Fe:compile.exe", "d3dx9.lib"],
                           cwd=work, env=env, check=True, stdout=subprocess.PIPE)
            for path, infix, cache in jobs:
                local = work / path.name
                local.write_bytes(output[path])
                binary = work / cache.name
                subprocess.run([str(helper), str(headers), str(local), str(infix), str(binary)],
                               cwd=work, env=env, check=True)
                output[cache] = _fxo(binary.read_bytes())
    for path, blob in output.items():
        _write(path, blob)
    return effects


def _groups(tree, packed):
    for render in packed.children(tree, "renderSet"):
        for geo in packed.children(render, "geometry"):
            for group in packed.children(geo, "primitiveGroup"):
                material, = packed.children(group, "material")
                yield material


def apply_lighting(overlay, ose_res, *, enabled=True):
    """Apply only the verified baked X9 bindings, leaving original data alone."""
    overlay, ose_res = Path(overlay).resolve(), Path(ose_res).resolve()
    require(not overlay.is_relative_to(ose_res) and not ose_res.is_relative_to(overlay),
            "Use an isolated generated practice overlay, not the OSE resource root")
    require(not (overlay / "gui.bag").exists(), "Refusing to edit the original BAG resource directory")
    manifest = _validate_path(overlay, "x9scene/materials.json")
    info = json.loads(manifest.read_bytes())
    packed = _reader()
    queue = []
    counts = Counter()
    for row in info["variants"]:
        if not row["atlas_used"] or row["skinned"] or not any(b["effect"] in SOURCES for b in row["bindings"]):
            continue
        require(re.fullmatch(r"x9scene/practice/m[0-9]+\.model", row["target"]) is not None,
                "Expected a generated practice model")
        visual = _validate_path(overlay, row["target"]).with_suffix(".visual")
        require(visual.resolve() == visual, "Linked visuals must not be edited")
        raw = visual.read_bytes()
        tree = packed.read(raw)
        groups = list(_groups(tree, packed))
        require(len(groups) == len(row["bindings"]), "Generated primitive group count changed")
        edits = []
        for mat, binding in zip(groups, row["bindings"]):
            if binding["effect"] not in SOURCES:
                continue
            target = binding["target"]
            require(target in STOCK, "Unexpected OSE shader for baked geometry")
            kind = STOCK[target]
            slots = {packed.value(prop): packed.text(prop, "Texture")
                     for prop in packed.children(mat, "property") if packed.text(prop, "Texture")}
            require(slots == binding["textures"] and slots.get("diffuseMap2") and slots.get("diffuseMap"),
                    "Generated material texture bindings changed")
            previous = packed.text(mat, "fx")
            require(previous == target or re.fullmatch(STD + "wf_x9_" + kind + r"_[0-9a-f]{16}\.fx", previous),
                    "Refusing to overwrite a non-overlay material")
            edits.append((mat, previous, target, kind))
            counts[kind] += 1
        queue.append((visual, raw, tree, edits))
    require(queue, "No supported X9 baked material in the generated overlay")
    effects = _effects(ose_res / STD, overlay, counts) if enabled else {}
    changes = []
    for visual, raw, tree, edits in queue:
        for mat, previous, target, kind in edits:
            assign_string(mat, "fx", effects.get(kind, target))
        updated = encode(tree)
        require(packed.read(updated) == tree, "Lighting PackedSection round-trip mismatch")
        if raw != updated:
            changes.append((visual, raw, updated))
    summary = dict(enabled=bool(enabled), visuals=len(queue), groups=sum(counts.values()),
                   bindings=dict(counts), effects=effects, original_effects_restored=False,
                   forward="x9-baked" if enabled else "ose", deferred="ose")
    published = []
    try:
        for path, original, replacement in changes:
            _write(path, replacement)
            published.append((path, original))
        _write(_validate_path(overlay, "x9scene/lighting.json"),
               (json.dumps(summary, sort_keys=True, indent=2) + "\n").encode())
    except Exception:
        for path, original in reversed(published):
            _write(path, original)
        raise
    return dict(summary, changed_visuals=len(changes))
