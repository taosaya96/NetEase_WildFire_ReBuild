import argparse
import json
from pathlib import Path

from .overlay import build_actor_overlay


def main():
    parser = argparse.ArgumentParser(description="Stage the original practice hero for OSE 14.4.1")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ose-res", type=Path)
    parser.add_argument("--idle", action="store_true", help="Stage the original idle action, requires local Node.js")
    args = parser.parse_args()
    report = build_actor_overlay(args.root, args.output, args.ose_res, idle=args.idle)
    print(json.dumps({k: report[k] for k in ("hero_id", "model", "weapons", "counts", "runtime_verified")}))


if __name__ == "__main__":
    main()
