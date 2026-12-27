"""Read-only report for the original practice BAG and the generated OSE config."""
import argparse
import json
from pathlib import Path

from ..build_paths import GAME
from ..resource_audit import Assets, xml
from . import inspect_practice, practice_settings


RES = GAME / 'res'


def defaults(res=RES):
    settings = xml((res / 'resources.xml').read_bytes())
    path = settings.findtext('system/terrain2', '').strip()
    target = (res / path).resolve(strict=True)
    target.relative_to(res.resolve(strict=True))
    return target.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True, help='Full project with client/res and viewer-webgpu')
    parser.add_argument('--res', type=Path, default=RES, help='Generated OSE game/res directory')
    args = parser.parse_args()
    assets = Assets(args.root)
    original, report = inspect_practice(assets, scan_models=True)
    overlay = practice_settings(assets, defaults(args.res))
    report.update(original_bytes=len(original), overlay_bytes=len(overlay),
                  renderer_version=int(xml(overlay).findtext('terrain/version')))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
