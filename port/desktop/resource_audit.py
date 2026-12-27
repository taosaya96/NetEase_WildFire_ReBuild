"""Read the supplied client with its existing viewer, then report stock OSE path gaps.

    python -B port/desktop/resource_audit.py --root <full-project>

Writes JSON to stdout only. No extraction, engine startup or game script imports.
Exit 0 means the selected payload checks passed. It does not mean the engine boots.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

if __package__:
    from .bag_keys import _matching_key
else:
    from bag_keys import _matching_key

PORT = Path(__file__).resolve().parents[1]
ENGINE = PORT / "build/desktop/programming/bigworld"
CONFIG = Path("wfsrv/legacy/tools/mercury_fake/visual_config.json")


def xml(raw):
    try:
        return ET.fromstring(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return ET.fromstring(raw.decode("gb18030"))


def engine_sources(engine):
    # Record actual anchor lines from the selected source tree. The output
    # must not silently ascribe stock behaviour to a different engine fork.
    needles = {
        "client/bw_winmain.cpp": ["BWResource::init( argc"],
        "lib/resmgr/bwresource.cpp": ['PATHS_FILE "paths.xml"', 'PACKED_EXTENSION "zip"',
                                       'new ZipFileSystem( pakPath )', 'NativeFileSystem::create( path )',
                                       'argv[i], "--res"'],
        "lib/resmgr/auto_config.cpp": ['s_resourcesXML = "resources.xml"'],
        "client/app.cpp": ['s_engineConfigXML("system/engineConfigXML")',
                           "AutoConfig::configureAllFrom", "AppConfig::instance().init(configRoot)"],
        "client/finale_app.cpp": ["Personality::import", "openSection(s_scriptsConfigXML)",
                                  "int extraParam =", 'callMethod( "init"', 'callMethod( "start"'],
        "lib/entitydef/constants.hpp": ['"scripts/common"', '"scripts/client"',
                                        '"scripts/entity_defs"', '"scripts/entities.xml"'],
        "lib/resmgr/packed_section.cpp": ["PACKED_SECTION_MAGIC = 0x62a14e45", "PACKED_SECTION_VERSION = 0"],
        "lib/resmgr/bin_section.cpp": ["BIN_SECTION_MAGIC = 0x42a14e65"],
        "lib/chunk/chunk_format.hpp": ['"%04x%04xo"'],
    }
    found = {}
    for source, patterns in needles.items():
        data = (engine / source).read_text("utf8", errors="replace").splitlines()
        found[source] = {pattern: next((i for i, line in enumerate(data, 1) if pattern in line), None)
                         for pattern in patterns}
    return found


class Assets:
    def __init__(self, root):
        # SRC: viewer-webgpu/native_resources.py::Bag and resource_hash.path_hash.
        # Use the in-project reader with its existing range/integrity checks.
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(root / "viewer-webgpu"))
        import native_resources
        import packed_xml
        from resource_hash import path_hash
        self.res = root / "client/res"
        self.packed = packed_xml
        self.key = path_hash
        self.bags = {}
        self.bytes = 0
        for path in sorted(self.res.rglob("*.bag")):
            name = path.relative_to(self.res).with_suffix("").as_posix().lower()
            self.bags[name] = native_resources.Bag(path)
            self.bytes += path.stat().st_size

    def get(self, path):
        # Longest matching BAG name prefixes the resource's internal pathname.
        parts = path.lower().replace("\\", "/").split("/")
        for n in range(len(parts) - 1, 0, -1):
            bag = self.bags.get("/".join(parts[:n]))
            if bag is None:
                continue
            key = _matching_key("/".join(parts[n:]), bag, self)
            if key in bag.entries:
                return bag.read(key)
        raise KeyError(path)

    def packages(self, declaration):
        names = Counter(p.text.strip().lower() for p in xml(declaration).iter("package"))
        return {
            "physical": len(self.bags),
            "bytes": self.bytes,
            "indexed_entries": sum(len(bag.entries) for bag in self.bags.values()),
            "declared": sum(names.values()),
            "distinct_declarations": len(names),
            "repeated_declarations": {n: c for n, c in names.items() if c > 1},
            "no_same_named_bag": sorted(names.keys() - self.bags.keys()),
            "not_declared_by_name": sorted(self.bags.keys() - names.keys()),
        }

    def config(self, root):
        # SRC: client/app.cpp, client/finale_app.cpp and the local X9 personality.
        raw = self.get("system/resources.xml")
        system = self.packed.children(self.packed.read(raw), "system")[0]
        fields = {k: self.packed.text(system, k) for k in
                  ("engineConfigXML", "scriptsConfigXML", "graphicsSettingsXML", "loadingScreen", "blackBmp")}
        config = xml((root / "client/game/tw2.xml").read_bytes())
        name = config.findtext("personality").strip()
        if not re.fullmatch(r"[a-zA-Z_]\w*", name):
            raise ValueError("Unexpected personality name")
        script = root / "research/ENTITIES_PY/client" / (name + ".py")
        signatures = {str(i): line.strip() for i, line in enumerate(script.read_text("utf8").splitlines(), 1)
                      if line.startswith(("def init(", "def start("))}
        # Only probe known relative configuration names, not arbitrary paths.
        files = ["resources.xml", "engine_config.xml", "scripts_config.xml", "paths.xml",
                 "res.zip", "scripts/entities.xml", "scripts/entity_defs/alias.xml",
                 "scripts/client/" + name + ".py"]
        return {
            "personality": name,
            "universe": config.findtext("universe/name").strip(),
            "readFromPackage": config.findtext("readFromPackage").strip(),
            "functions": signatures,
            "system/resources.xml": {"bytes": len(raw), "fields": fields},
            "loose_locations_under_client": {
                file: [folder for folder in (".", "game", "res")
                       if (root / "client" / folder / file).is_file()] for file in files
            },
            "bag_root_index_hits": {file: [bag for bag, index in self.bags.items()
                                            if self.key(file) in index.entries] for file in files[:3]},
        }

    def entities(self, root, personality):
        extracted = root / "research/UNPACK3/entities"
        entity_list = self.packed.read(self.get("entities/entities.xml"))
        names = [name for name, typ, value in entity_list["children"]]
        paths = ["entities.xml", "defs/alias.xml", f"client/{personality}.o"]
        sizes, mismatched = {}, []
        for relative in paths + [f"defs/{name}.def" for name in names]:
            data = self.get("entities/" + relative)
            if relative in paths or relative.lower() in ("defs/hero.def", "defs/avatar.def"):
                sizes[relative] = len(data)
            if relative.endswith(".def"):
                self.packed.read(data)
            reference = extracted / relative.lower()
            if not reference.is_file() or reference.read_bytes() != data:
                mismatched.append(relative)
        return {"entities": len(names), "definitions_read": len(names),
                "sample_bytes": sizes, "unpack3_mismatches": mismatched}

    def space(self, universe, scene):
        # SRC: lib/chunk/chunk_format.hpp::outsideChunkIdentifier, small-grid case.
        prefix = f"universes/{universe}/{scene}/"
        settings = xml(self.get(prefix + "space.settings"))
        x1, x2, z1, z2 = [int(settings.findtext("bounds/" + key))
                          for key in ("minX", "maxX", "minY", "maxY")]
        if not (-16 <= x1 <= x2 < 16 and -16 <= z1 <= z2 < 16):
            raise ValueError(f"{scene}: needs subdirectory chunk layout")
        names, counts = Counter(), Counter()
        for x in range(x1, x2 + 1):
            for z in range(z1, z2 + 1):
                name = prefix + f"{x & 65535:04x}{z & 65535:04x}o"
                tree = self.packed.read(self.get(name + ".chunk"))
                if not self.get(name + ".cdata").startswith(b"eN\xa1B"):
                    raise ValueError("Unknown cdata header " + name)
                counts["chunk_pairs"] += 1
                counts["particles"] += len(self.packed.children(tree, "particles"))
                counts["terrain"] += len(self.packed.children(tree, "terrain"))
                names.update(self.packed.text(node, "resource") for node in self.packed.children(tree, "model"))
        unresolved = []
        for name in sorted(names):
            try:
                model = self.packed.read(self.get(name))
                counts["models_read"] += 1
                visual = self.packed.text(model, "nodefullVisual") or self.packed.text(model, "nodelessVisual")
                self.packed.read(self.get(visual + ".visual"))
                counts["visuals_read"] += 1
                if not self.get(visual + ".primitives").startswith(b"eN\xa1B"):
                    raise ValueError("Unknown primitives header")
                counts["primitives_read"] += 1
            except (ValueError, KeyError) as exc:
                unresolved.append({"model": name, "error": str(exc)})
        return {"scene": scene, "bounds": [x1, x2, z1, z2], "chunks_declared": int(settings.findtext("totalChunk")),
                "model_instances": sum(names.values()), "unique_models": len(names), **counts, "unresolved": unresolved}

    def character(self):
        # SRC: viewer-webgpu/test_hkx_skin.mjs and client/actor.py.
        prefix = "char/hero/0003/body/0003_body_001"
        paths = {prefix + ".model": b"EN\xa1b\0", prefix + ".visual": b"EN\xa1b\0",
                 prefix + ".primitives": b"eN\xa1B",
                 "hk/heros/0003/CharacterAssets/body.HKX": bytes.fromhex("1e0db0cacefa11d0"),
                 "hk/heros/0003/Animations/IDLE_default.HKX": bytes.fromhex("1e0db0cacefa11d0")}
        sizes = {}
        for path, header in paths.items():
            data = self.get(path)
            if not data.startswith(header):
                raise ValueError("Unexpected resource header " + path)
            sizes[path] = len(data)
        return sizes


def audit(root, engine):
    assets = Assets(root)
    startup = assets.config(root)
    config = json.loads((root / CONFIG).read_text("utf8"))
    scenes = {key: assets.space(startup["universe"], config[key]) for key in ("city_scene", "practice_scene")}
    entities = assets.entities(root, startup["personality"])
    anchors = engine_sources(engine)
    return {
        "engine_sources": anchors,
        "packages": assets.packages((root / "client/game/packages.xml").read_bytes()),
        "startup": startup,
        "entities": entities,
        "scene_selection": CONFIG.as_posix(),
        "scenes": scenes,
        "character_sample_bytes": assets.character(),
        "checks_ok": not entities["unpack3_mismatches"] and
                     all(not row["unresolved"] and row["chunk_pairs"] == row["chunks_declared"] for row in scenes.values())
                     and all(all(v.values()) for v in anchors.values()),
        "scope": "All BAG indices and selected payloads only. No rendering, loading by the engine or client launch.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    parser.add_argument("--engine", type=Path, default=ENGINE)
    args = parser.parse_args()
    root = args.root or next((p for p in PORT.parents if (p / "viewer-webgpu/native_resources.py").is_file()), None)
    if not root:
        parser.error("pass --root pointing at WildFire with viewer-webgpu and client/res")
    result = audit(root.resolve(), args.engine)
    print(json.dumps(result, sort_keys=True, indent=2))
    if not result["checks_ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
