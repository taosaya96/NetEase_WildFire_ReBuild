"""One-time export to a new, editable native project. No packing or launching."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import tempfile

from bag_keys import valid_relative
from build_client import ROOT, BASE, BUILD
from probe_client import RES, BIN, stage_scene, stage_actor
from restore import find_root
from ui_assets import Assets, gui_paths, symbols

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "project"
# BigWorld's .anca is a model animation cache keyed to local modification
# times. Let each project regenerate it from the loose .animation files.
EXCLUDED = {".anca", ".o", ".pyc", ".pyo", ".bag", ".pdb", ".record", ".ogg", ".avi"}


def checked_name(name):
    name = valid_relative(name)
    if any(part.endswith((" ", ".")) or ":" in part for part in name.split("/")):
        raise ValueError(name)
    return name


def candidates(root, assets):
    # SRC: client/rcdata.py::DATA. The source records have WAP names,
    # while render-time requests use virtual .dds or .x9fN.dds aliases.
    gui = gui_paths(assets, symbols(root))
    paths = {p for p in gui.values() if p}
    absent = sorted(k for k, v in gui.items() if not v)
    paths.update((BUILD / "bag-paths.txt").read_text("utf8").splitlines())
    paths.update((HERE / "project_dependencies.txt").read_text("utf8").splitlines())
    # Additional names verified in the earlier loose recovery. Never copy
    # hash-named blobs or rely on editor output bytes as the asset source.
    for manifest in (BASE / "worldeditor/unpack-manifests").glob("*.json"):
        for row in json.loads(manifest.read_text("utf8"))["records"]:
            if row["status"] == "verified-decoded-payload" and row.get("resource"):
                paths.add(row["resource"])
    return {checked_name(p) for p in paths if Path(p).suffix.lower() not in EXCLUDED
            and Path(p).name != "__d__"}, absent


def inventory(log, assets):
    # Optional import-time diagnostics only. A log entry is never trusted
    # as content; resolve the normalized path and verify the archive record.
    names = set()
    for line in log.read_text("utf8").splitlines():
        if not line.startswith("X9IMPORT "):
            continue
        name = checked_name(line[9:])
        if name == "resources.xml":
            name = "system/resources.xml"
        if name.startswith("gui/") and name.endswith(".dds"):
            try:
                assets.get(name)
            except KeyError:
                name = re.sub(r"(?:\.x9f\d+)?\.dds$", ".wap", name)
        if Path(name).suffix.lower() not in EXCLUDED:
            assets.get(name)
            names.add(name)
    return names


def copy_tree(source, res, layer, origins):
    for path in source.rglob("*"):
        if not path.is_file() or path.suffix.lower() in EXCLUDED or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(source)
        target = res / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        origins[rel.as_posix().lower()] = layer


def route_project_paths(res):
    # SRC: captain/skillmanager.py::hero_ids_from_res enumerates Python files.
    # The stand-alone binary lives three levels below the project root.
    for path, old, new in (
            ("client/captain/skillmanager.py", b"SKILL_RES_SECTION = 'entities/", b"SKILL_RES_SECTION = 'scripts/"),
            ("common/BWAutoImport.py", b"../../../../logs/", b"../../../logs/"),
            ("common/x9_inventory.py", b"../../../../logs/", b"../../../logs/")):
        target = res / "scripts" / path
        data = target.read_bytes()
        if old not in data:
            raise ValueError(f"Unexpected script path in {path}")
        target.write_bytes(data.replace(old, new))


def bind_source_dirs(res):
    route_project_paths(res)
    # SRC: client/editor_data/rpycdata/properties.py lists DATA modules by
    # suffix. In project mode the authoritative .py files live under scripts.
    props = res / "scripts/client/editor_data/rpycdata/properties.py"
    old = b"ResMgr.openSection('entities').openSection('client').openSection('editor_data').openSection('rpycdata')"
    new = old.replace(b"'entities'", b"'scripts'")
    raw = props.read_bytes()
    if raw.count(old) != 2:
        raise ValueError("Unexpected rpycdata module layout")
    props.write_bytes(raw.replace(old, new))
    # SRC: guis/factory.py::Proxy enumerates the module filenames in each
    # ClientConst template directory. Module import names remain unchanged.
    client = res / "scripts/client/clientconst.py"
    template = b"entities/client/editor_data/ui_template/"
    raw = client.read_bytes()
    if raw.count(template) != 4:
        raise ValueError("Unexpected GUI module layout")
    client.write_bytes(raw.replace(template, b"scripts/client/editor_data/ui_template/"))


def assemble(root, target):
    assets = Assets(root)
    paths, missing = candidates(root, assets)
    scene = stage_scene(root)
    actor, _ = stage_actor(root, scene)
    res = target / "res"
    origins = {}
    print("Importing", len(paths), "named assets", flush=True)
    for i, name in enumerate(sorted(paths), 1):
        data = assets.get(name)
        out = res / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        origins[name] = "resource"
        if i % 5000 == 0:
            print(i, name, flush=True)
    # Preserve native search order: actor, practice overlay, OSE, assets.
    for source, label in ((RES, "runtime"), (scene, "scene"), (actor, "actor")):
        copy_tree(source, res, label, origins)
    bind_source_dirs(res)
    config = res / "engine_config.xml"
    config.write_bytes(re.sub(rb"(<readFromPackage>)\s*true\s*(</readFromPackage>)",
                              rb"\g<1>false\g<2>", config.read_bytes()))
    (target / "logs").mkdir()
    binary = target / "bin/client/win32"
    binary.mkdir(parents=True)
    for name in ("bwclient_h.exe", "voip_h.dll", "D3DX9_43.dll", "D3DCompiler_43.dll",
                 "paths.xml", "x9-modules.tsv"):
        shutil.copyfile(BIN / name, binary / name)
    (binary / "preferences.xml").write_text(
        "<root><devicePreferences><windowed>true</windowed><windowedWidth>1600</windowedWidth>"
        "<windowedHeight>900</windowedHeight></devicePreferences></root>\n", encoding="ascii")
    for file in TEMPLATES.iterdir():
        if file.is_file():
            shutil.copyfile(file, target / file.name)
    # No external absolute paths or symlinks in the executable resource tree.
    for row in (binary / "x9-modules.tsv").read_text("utf8").splitlines():
        path = (binary / row.split("\t")[1]).resolve(strict=True)
        path.relative_to(res.resolve())
    summary = dict(files=len(origins), layers=dict(Counter(origins.values())),
                   missing_rcdata=missing, mode="loose")
    (target / "project.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(summary, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--inventory", type=Path, help="Report additional paths from an opt-in X9IMPORT diagnostic log, without writing files")
    parser.add_argument("--output", type=Path, default=ROOT / "WildFire.Project")
    args = parser.parse_args()
    root = find_root(args.root)
    if args.inventory:
        assets = Assets(root)
        paths, _ = candidates(root, assets)
        found = inventory(args.inventory, assets)
        if not found:
            parser.error("No X9IMPORT entries in the supplied log")
        print(json.dumps({"verified": len(found), "additional": sorted(found - paths)}, indent=2))
        return
    out = args.output.resolve()
    if out.exists():
        parser.error("Destination exists. Keep edits and use a new --output for a fresh import.")
    if out.is_relative_to(root / "client") or out.is_relative_to(root / "research"):
        parser.error("Use a separate local project directory")
    # The final publish must be a same-volume rename even if the SDK cache is elsewhere.
    out.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / "project"
        assemble(root, staged)
        staged.rename(out)
    print("Project:", out)


if __name__ == "__main__":
    main()
