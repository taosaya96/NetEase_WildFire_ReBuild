"""Build a UTF-8 list of verified BAG names for OSE readDirectory.

    python -B port/desktop/bag/paths.py --root <full-project>

The output contains names only. No extraction or script execution.
"""
import argparse
import csv
import json
import os
from pathlib import Path
import sys

DESKTOP = Path(__file__).resolve().parents[1]
DEFAULT = DESKTOP.parent / "build/bag-paths.txt"
sys.path.insert(0, str(DESKTOP))
from resource_audit import Assets, CONFIG, xml
from bag_keys import _matching_key


def scene_paths(root, assets):
    """Collect physical paths using actual model links, space bounds and chunk data."""
    cfg = json.loads((root / CONFIG).read_text("utf8"))
    paths = set(assets.character())
    paths.add("system/resources.xml")
    for role in ("city_scene", "practice_scene"):
        prefix = f"universes/eg/{cfg[role]}/"
        paths.add(prefix + "space.settings")
        tree = xml(assets.get(prefix + "space.settings"))
        x1, x2, z1, z2 = [int(tree.findtext("bounds/" + key)) for key in ("minX", "maxX", "minY", "maxY")]
        for x in range(x1, x2 + 1):
            for z in range(z1, z2 + 1):
                path = prefix + f"{x & 65535:04x}{z & 65535:04x}o"
                paths.update([path + ".cdata", path + ".chunk"])
                for item in assets.packed.children(assets.packed.read(assets.get(path + ".chunk")), "model"):
                    model = assets.packed.text(item, "resource")
                    if model in paths:
                        continue
                    paths.add(model)
                    spec = assets.packed.read(assets.get(model))
                    ref = assets.packed.text(spec, "nodefullVisual") or assets.packed.text(spec, "nodelessVisual")
                    paths.update([ref + ".visual", ref + ".primitives"])
    return paths


def build_paths(root, output=DEFAULT, assets=None, extra_paths=()):
    """Match the supplied manifest against the exact local entities.bag index."""
    root = Path(root)
    assets = assets or Assets(root)
    entries = assets.bags["entities"].entries
    manifest = root / "research/UNPACK3/entities/_manifest/entities.csv"
    selected = set()
    mismatches = []
    with manifest.open(encoding="gb18030", newline="") as source:
        for row in csv.DictReader(source):
            name = row["path"].replace("\\", "/").lower()
            if not name.endswith((".o", ".xml", ".tree", ".def")):
                continue
            key = _matching_key(name, assets.bags["entities"], assets)
            entry = entries.get(key)
            if (not entry or key != int(row["hash"], 16) or entry["offset"] != int(row["offset"])
                    or entry["size"] != int(row["size"])):
                mismatches.append(name)
                continue
            selected.add("entities/" + name)
    entity_count = len(selected)
    for path in scene_paths(root, assets).union(extra_paths):
        path = path.lower().replace("\\", "/")
        if any(part in ("", ".", "..") for part in path.split("/")) or any(c in path for c in "\r\n\0:"):
            raise ValueError(f"Invalid resource path {path!r}")
        assets.get(path)  # Verify in the physical archive, not just a model or script reference.
        selected.add(path)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes("".join(name + "\n" for name in sorted(selected)).encode("utf8"))
    return dict(files=len(selected), entity_names=entity_count, skipped_mismatches=mismatches,
                output=str(output.resolve()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    parser.add_argument("--output", type=Path, default=DEFAULT)
    args = parser.parse_args()
    root = args.root or next((p for p in DESKTOP.parents if (p / "viewer-webgpu/native_resources.py").is_file()), None)
    if not root:
        parser.error("pass --root pointing at the full WildFire project")
    print(json.dumps(build_paths(root, args.output)))


if __name__ == "__main__":
    main()
