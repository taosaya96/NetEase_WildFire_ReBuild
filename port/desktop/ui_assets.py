"""Read X9 UI template, font and image metadata without executing game scripts.

    python -B port/desktop/ui_assets.py --root <full-project>
    python -B port/desktop/ui_assets.py --root <full-project> --full

--full additionally checks every matched texture/animation payload in gui.bag.
Only JSON metadata is printed. No assets are exported.
"""
import argparse
import ast
from collections import Counter
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from resource_audit import Assets
from ui.wap import HEADER, Sprite


CLIENT = Path("research/ENTITIES_PY/client")
TEMPLATES = CLIENT / "editor_data/ui_template/py"
LOGIN = "loginnewmultilogindlg"
IMAGE_EXTS = {".wap", ".tga", ".png", ".bmp", ".texanim", ".texformat"}


def symbols(root):
    # SRC: rc.py::Wrapper.__init__ imports RcData.DATA, a single literal dictionary.
    tree = ast.parse((root / CLIENT / "rcdata.py").read_text("utf8"))
    assignment = next(stmt for stmt in tree.body if isinstance(stmt, ast.Assign)
                      and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id == "DATA")
    return ast.literal_eval(assignment.value)


def template_symbols(root, name=LOGIN):
    source = (root / TEMPLATES / (name + ".py")).read_text("utf8")
    return sorted(set(re.findall(r"\brc\.([A-Z][A-Z_0-9]+)\b", source)))


def gui_paths(assets, table):
    """Map rcdata paths to existing gui.bag names, leaving absent names explicit."""
    found = {}
    entries = assets.bags["gui"].entries
    for value in sorted(set(table.values())):
        path = PurePosixPath(value.lower())
        if path.suffix not in IMAGE_EXTS:
            continue
        if assets.key(path.as_posix()) in entries:
            found[value] = "gui/" + path.as_posix()
        elif path.suffix in (".tga", ".bmp") and assets.key(path.with_suffix(".dds").as_posix()) in entries:
            found[value] = "gui/" + path.with_suffix(".dds").as_posix()
        else:
            found[value] = None
    return found


def fonts(root):
    # SRC: guis/font.py:7-13,55-79. Text literals are Python 2 GBK byte strings.
    script = (root / CLIENT / "guis/font.py").read_text("utf8")
    names = {}
    for key, value in re.findall(r"^(_font\w+) = (b?'[^']*')", script, re.M):
        text = ast.literal_eval(value)
        names[key] = text.decode("gbk") if isinstance(text, bytes) else text
    default = re.search(r"^_textname = (\w+)", script, re.M).group(1)
    folder = root / "client/game/font"
    return dict(faces=names, default=names[default], directory_exists=folder.is_dir(),
                external=sorted(f.name for f in folder.glob("*") if f.suffix.lower() in (".ttf", ".ttc")))


def inspect_ui(root, full=False):
    assets = Assets(root)
    table = symbols(root)
    paths = gui_paths(assets, table)
    login_symbols = template_symbols(root)
    login_paths = {paths[table[name]]: name for name in login_symbols}
    to_check = set(paths.values()) if full else set(login_paths)
    to_check.discard(None)
    formats = Counter()
    errors = {}
    login = {}
    frames = Counter()
    for path in sorted(to_check):
        data = assets.get(path)
        if path.endswith(".wap"):
            try:
                signature, header_size, directions, count, width, height, x, y = HEADER.unpack_from(data)
                name = signature.decode("ascii")
                formats[name] += 1
                sprite = Sprite(data)
                frames[name] += len(sprite.images)
                if path in login_paths:
                    login[login_paths[path]] = dict(path=path, format=name, header_size=header_size,
                        directions=directions, frames=count, width=width, height=height, origin=[x, y])
            except (ValueError, struct.error) as exc:
                errors[path] = str(exc)
        elif data.startswith(b"DDS "):
            formats["DDS"] += 1
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            formats["PNG"] += 1
        elif data.startswith(b"EN\xa1b"):
            formats["PackedSection"] += 1
        else:
            errors[path] = "unknown resource format"
    return dict(
        sources=["client/clientconst.py:74-76", "client/guis/factory.py:14-21,58-61",
                 "client/guis/xnui.py:1000,1047,2455-2456,3790", "client/rc.py:8-10,113-129",
                 "client/guis/font.py:55-79", "client/guis/logon/logonpanel.py:44"],
        templates=len(list((root / TEMPLATES).glob("*.py"))), fonts=fonts(root),
        rc_symbols=len(table), image_paths=len(paths),
        indexed=Counter(PurePosixPath(path).suffix for path in paths.values() if path),
        missing=[path for path, found in paths.items() if found is None],
        checked=len(to_check), formats=formats, validated_as_frames=frames["AS"],
        validated_ap_frames=frames["AP"], errors=errors,
        login=dict(template=LOGIN, symbols=len(login_symbols), images=login))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    root = args.root or next((p for p in HERE.parents if (p / "viewer-webgpu/native_resources.py").is_file()), None)
    if not root:
        parser.error("pass --root pointing at the full WildFire project")
    result = inspect_ui(root, args.full)
    print(json.dumps(result, indent=2, sort_keys=True))
    if result["errors"] or len(result["login"]["images"]) != result["login"]["symbols"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
