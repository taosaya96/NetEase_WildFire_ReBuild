"""Validate a source-only checkout without launching the client or fetching data."""
import argparse
import gzip
import hashlib
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

if __package__:
    from .sync_release import sync
else:
    from sync_release import sync

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "WildFire.RestoreKit"
DATA = KIT / "data"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inside(parent, name):
    p = (parent / name).resolve()
    check(p.is_relative_to(parent) and p.is_file(), f"Missing or unsafe path: {name}")
    return p


def verify_sources(with_kit):
    lock = json.loads((DATA / "checksums.json").read_bytes())
    names = set()
    for item in lock:
        name = item["file"]
        check(name not in names, f"Duplicate checksum: {name}")
        names.add(name)
        path = KIT / name
        if not with_kit and name == "data/changes.zip" and not path.exists():
            continue
        check(digest(inside(KIT, name)) == item["sha256"], f"Checksum mismatch: {name}")
    check({"data/changes.zip", "data/sources.zip", "data/environment.json",
           "data/layout.json.gz", "data/inputs.json", "data/verification.json",
           "Restore.cmd", "Restore.ps1"} <= names, "Incomplete deployment manifest")
    for dep in json.loads((DATA / "environment.json").read_bytes()):
        name = dep["file"]
        check(dep["url"].startswith("https://"), f"Invalid URL: {name}")
        path = KIT / "packages" / name
        if not path.exists() and (not with_kit or dep["role"] == "git"):
            continue
        path = inside(KIT / "packages", name)
        check(path.stat().st_size == dep["size"] and digest(path) == dep["sha256"],
              f"Wrong package: {name}")
    with zipfile.ZipFile(DATA / "sources.zip") as z:
        snapshot = set()
        for item in z.infolist():
            name = item.filename
            check(name.casefold() not in snapshot, f"Duplicate source: {name}")
            snapshot.add(name.casefold())
            check(inside(ROOT, name).read_bytes() == z.read(item), f"Snapshot differs: {name}")
        check(len(snapshot) > 0, "Empty source snapshot")
    print(f"Snapshot OK: {len(snapshot)} files. Private kit required: {with_kit}")


def verify_data():
    info = json.loads((DATA / "inputs.json").read_bytes())
    plan = json.loads(gzip.decompress((DATA / "layout.json.gz").read_bytes()))
    stats = info["stats"]
    files = plan["files"]
    check(plan["stats"] == stats and plan["packages"] == info["packages"], "Plan mismatch")
    check(len(files) == stats["total"] == len({f[0].casefold() for f in files}), "Missing or repeated path")
    check(sum(f[0].startswith("res/") for f in files) == stats["files"], "Resource count mismatch")
    check(sum(f[1] for f in files) == stats["size"], "Size mismatch")
    check(len(info["packages"]) == stats["packages"], "Input package count mismatch")
    check(sum(len(f) == 5 for f in files) == stats["original"], "Input record count mismatch")
    check({f[3] for f in files if len(f) == 5} == set(plan["packages"]), "Input references mismatch")
    check(not any(f[0].lower().endswith((".bag", ".record", ".o", ".pyc")) for f in files),
          "Unexpected runtime file type")
    baseline = json.loads((DATA / "verification.json").read_bytes())
    check(baseline["layout_sha256"] == digest(DATA / "layout.json.gz"), "Evidence mismatch")
    for build in ("portable", "source"):
        report = baseline["results"][build]
        check(report["verified_project_files"] == stats["total"], f"Wrong file count: {build}")
        for phase in ("login", "practice"):
            result = report[phase]
            check(result["passed"] is True and result["loose"] is True and
                  result["mountedBag"] is False, f"Unexpected report: {build}/{phase}")
    print(f"Historical baseline OK: {stats['total']} paths, {stats['files']} resources")


def verify_pages():
    count = 0
    for name in ("README.md", "README.en.md", "docs/verification.md", "docs/portrait.md", "CONTRIBUTING.md", "AGENTS.md", "docs/index.html", "docs/en.html", "docs/site.css"):
        file = ROOT / name
        data = file.read_text("utf8")
        if file.suffix == ".md":
            links = re.findall(r"\]\(([^)]+)\)", data)
        elif file.suffix == ".html":
            links = re.findall(r'(?:src|href)="([^"]+)"', data)
            for anchor in re.findall(r'href="#([^"]+)"', data):
                check(f'id="{anchor}"' in data, f"Missing section: {anchor}")
        else:
            links = re.findall(r'url\(([^)]+)\)', data)
        for href in links:
            link = urlsplit(href)
            check(not link.scheme and not link.netloc, f"Unexpected external asset: {href}")
            if not link.path:
                continue
            target = (file.parent / unquote(link.path)).resolve()
            check(target.is_relative_to(ROOT) and target.exists(), f"Broken link: {name} -> {href}")
            count += 1
    for name, peer in (("README.md","README.en.md"), ("docs/index.html","en.html")):
        source = ROOT / name
        check(any(p in source.read_text("utf8") for p in (f'href="{peer}"',f'href="./{peer}"')), f"Language selector missing: {name}")
        check(any(p in (source.parent / peer).read_text("utf8") for p in (f'href="{source.name}"',f'href="./{source.name}"')), f"Return selector missing: {peer}")
    print(f"Bilingual pages OK: {count} local links and media references")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-kit", action="store_true", help="Require the matching private offline kit")
    verify_sources(parser.parse_args().with_kit)
    verify_data()
    verify_pages()
    sync()
    print("CHECKOUT OK (static validation only)")
