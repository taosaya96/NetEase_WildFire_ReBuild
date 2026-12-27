"""Check the local scene without creating a BigWorld process or writing files."""
import argparse
import json
import os
from pathlib import Path
import sys

from .audit import load_scene


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"),
                        help="Full WildFire project containing client/res and viewer-webgpu")
    parser.add_argument("--details", action="store_true", help="Include all placements and mesh streams")
    parser.add_argument("--terrain", action="store_true", help="Use port.desktop.terrain for legacy blocks")
    parser.add_argument("--strict", action="store_true", help="Exit 2 on unresolved stock OSE dependencies")
    args = parser.parse_args()
    if args.root is None:
        parser.error("pass --root or set WF_PROJECT_ROOT")
    callback = None
    if args.terrain:
        from ..terrain import parse_terrain
        callback = parse_terrain
    try:
        report = load_scene(args.root, terrain_parser=callback).summary(args.details)
    except (OSError, ValueError, KeyError) as exc:
        print(f"Scene verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 2 if args.strict and report["blockers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
