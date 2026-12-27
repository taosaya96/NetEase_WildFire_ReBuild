"""Validate a stand-alone project without reading any developer inputs."""
import argparse
import json
import os
from pathlib import Path
from collections import Counter
from xml.etree import ElementTree


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(project):
    res = project / "res"
    binary = project / "bin/client/win32"
    require((project / "Start.cmd").is_file() and (project / "Practice.cmd").is_file(),
            "Missing launchers")
    for file in ("bwclient_h.exe", "voip_h.dll", "D3DX9_43.dll", "D3DCompiler_43.dll"):
        require((binary / file).is_file(), file)
    paths = ElementTree.parse(binary / "paths.xml").getroot()
    require([p.text for p in paths.findall("Path")] == ["../../../res"], "Unexpected search path")
    require(b"<readFromPackage>false</readFromPackage>" in (res / "engine_config.xml").read_bytes(),
            "Package reading enabled")
    counts = Counter()
    total = 0
    caches = 0
    for folder, dirs, files in os.walk(project):
        for name in dirs + files:
            path = Path(folder) / name
            require(not path.is_symlink() and not path.is_junction(), path)
        for name in files:
            path = Path(folder) / name
            ext = path.suffix.lower()
            require(ext not in {".bag", ".record", ".o"} and name != "bag-paths.txt", path)
            if not path.is_relative_to(res):
                continue
            stat = path.stat()
            require(stat.st_nlink == 1, path)
            if ext in {".pyc", ".pyo", ".anca"}:
                caches += 1
                continue
            counts[ext] += 1
            total += stat.st_size
    modules = set()
    for line in (binary / "x9-modules.tsv").read_text("utf8").splitlines():
        name, rel = line.split("\t")
        path = (binary / rel).resolve(strict=True)
        require(name not in modules and rel.startswith("../../../res/scripts/")
                and path.is_relative_to(res / "scripts") and path.suffix == ".py", line)
        modules.add(name)
    require("tw2" in modules, "No tw2 entry point")
    for item in ("scripts/client/editor_data/rpycdata/data_hero_camera_setting.py",
                 "scripts/entities.xml", "gui/cursor/editor.wap", "scripts/client/tw2.py",
                 "universes/eg/zd_gangtyztest/space.settings"):
        require((res / item).is_file(), item)
    for folder, suffix in (("hk/heros/common/animations", "*.hkx"),
                           ("hk/heros/common/animationsfemale", "*.hkx"),
                           ("scripts/client/editor_data/ui_template/py", "*.py"),
                           ("entities/common/common_data/behaviors", "*.tree")):
        require(any((res / folder).rglob(suffix)), folder)
    actor = json.loads((res / "x9actors/actor.json").read_text("utf8"))
    for item in [actor, *actor["weapons"].values()]:
        (res / item["model"]).resolve(strict=True).relative_to(res)
    return dict(files=sum(counts.values()), caches=caches, bytes=total, modules=len(modules), bags=counts[".bag"],
                wap=counts[".wap"], hkx=counts[".hkx"], trees=counts[".tree"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, default=Path("WildFire.Project"))
    print(json.dumps(check(parser.parse_args().project.resolve())))
