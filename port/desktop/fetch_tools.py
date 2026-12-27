"""Prepare the private Win32 toolchain used by build_client.py (Python 3.11+).

    python -B port/desktop/fetch_tools.py --check
    python -B port/desktop/fetch_tools.py
    python -B port/desktop/fetch_tools.py --offline --cache D:/packages --dest D:/tools

The cache uses vc/*.vsix, sdk/*.zip and wheels/*.whl as listed in tools.lock.json.
Only absent groups are installed. Existing mismatches fail without replacement.
No Visual Studio installer, registry edits, or global Python installs are used.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parents[2]
LOCK = Path(__file__).with_name("tools.lock.json")
VS = "https://download.visualstudio.microsoft.com/download/pr/"
NUGET = "https://api.nuget.org/v3-flatcontainer/"
VC = "vc/Contents/VC"
PIP = "cmake-tools"


def relative(name):
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or ".." in path.parts
            or ":" in name or "\\" in name):
        raise ValueError(f"Invalid package path {name!r}")
    return path


def read_lock(with_mfc=False):
    data = json.loads(LOCK.read_text(encoding="utf-8"))
    if data["schema"] != 1:
        raise ValueError(f"Unexpected lock format in {LOCK}")
    for group in data["groups"]:
        target = relative(group["target"]).as_posix()
        if target == VC and with_mfc:
            profile = group["with_mfc"]
            group["archives"].extend(profile["archives"])
            group["files"] = profile["files"]
            group["tree_sha256"] = profile["tree_sha256"]
        for entry in group["archives"]:
            file = relative(entry["file"]).as_posix()
            package, version = entry["package"], entry["version"]
            if target == VC:
                # SRC: vs-candidate.json packages Microsoft.VisualC.14.16.*
                # The locked byte sizes are measured from the SHA-matched
                # payloads. The candidate catalog's size field can differ.
                valid = (package.startswith("Microsoft.VisualC.14.16.")
                         and entry["url"].startswith(VS)
                         and "/" + entry["sha256"] + "/" in entry["url"]
                         and file.startswith("vc/") and file.endswith(".vsix"))
            elif target == PIP:
                valid = (package in ("cmake", "ninja")
                         and file == f"wheels/{package}-{version}-py3-none-win_amd64.whl")
            else:
                name = package.lower()
                valid = (target == "sdk/" + name and file == target + ".zip"
                         and entry["url"] == f"{NUGET}{name}/{version}/{name}.{version}.nupkg")
            if not valid:
                raise ValueError(f"Unexpected source for {file} in {LOCK}")
    return data["groups"]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256")


def verify_archive(path, entry):
    actual = digest(path).hexdigest()
    if actual != entry["sha256"] or path.stat().st_size != entry["size"]:
        raise ValueError(f"Archive mismatch at {path}. Expected SHA256 "
                         f"{entry['sha256']}, got {actual}. File left intact.")


def verify_install(folder, group):
    # Hash the path and contents of every installed build input. pip-generated
    # wrappers contain host-specific Python paths and are not used for builds.
    if group["target"] == PIP:
        paths = [folder / "bin/ninja.exe", *(folder / "cmake/data").rglob("*")]
    else:
        paths = folder.rglob("*")
    names = sorted(p.relative_to(folder).as_posix() for p in paths if p.is_file())
    combined = hashlib.sha256()
    for name in names:
        combined.update(name.encode("utf-8") + b"\0" + digest(folder / name).digest())
    if len(names) != group["files"] or combined.hexdigest() != group["tree_sha256"]:
        raise ValueError(f"Installation mismatch in {folder}. Expected {group['files']} "
                         f"files ({group['tree_sha256']}), found {len(names)} "
                         f"({combined.hexdigest()}). Use a fresh --dest to rebuild.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError(f"Refusing redirect for locked source {req.full_url}")


def pip(*args):
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull)
    subprocess.run([sys.executable, "-B", "-m", "pip", "--isolated",
                    "--no-input", "--no-cache-dir", "--disable-pip-version-check",
                    *map(str, args)], env=env, check=True)


def fetch(path, entry):
    path.parent.mkdir(parents=True, exist_ok=True)
    print("Fetching", entry["file"], flush=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        if path.suffix == ".whl":
            req = Path(tmp) / "wheel.txt"
            req.write_text(f"{entry['package']}=={entry['version']} "
                           f"--hash=sha256:{entry['sha256']}\n", encoding="ascii")
            pip("download", "--index-url", "https://pypi.org/simple", "--no-deps",
                "--only-binary=:all:", "--require-hashes", "--dest", tmp, "-r", req)
        else:
            with build_opener(NoRedirect).open(entry["url"], timeout=90) as src:
                with staged.open("xb") as out:
                    remaining = entry["size"]
                    while block := src.read(1024 * 1024):
                        remaining -= len(block)
                        if remaining < 0:
                            raise ValueError(f"{entry['file']} exceeds locked archive size")
                        out.write(block)
        verify_archive(staged, entry)
        # Windows rename fails if another process supplied this file first.
        staged.rename(path)


def install_group(dest, cache, group):
    target = dest / group["target"]
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / "install"
        staged.mkdir()
        archives = [cache / entry["file"] for entry in group["archives"]]
        if group["target"] == PIP:
            pip("install", "--no-index", "--no-deps", "--no-compile",
                "--only-binary=:all:", "--target", staged, *archives)
        else:
            for archive in archives:
                with ZipFile(archive) as z:
                    for item in z.infolist():
                        name = item.filename
                        if item.is_dir():
                            continue
                        if group["target"] == VC:
                            if not name.startswith("Contents/VC/"):
                                continue
                            name = name[len("Contents/VC/"):]
                        path = staged / relative(name)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(item) as src, path.open("xb") as out:
                            shutil.copyfileobj(src, out, 1024 * 1024)
        verify_install(staged, group)
        if target.exists():
            raise FileExistsError(f"Refusing to replace {target}")
        staged.rename(target)


def prepare(dest, cache, check, offline, with_mfc=False):
    # Both complete VC trees are pinned. Never ignore extra files in either.
    mfc = dest / VC / "Tools/MSVC/14.16.27023/atlmfc/include/afxwin.h"
    groups = read_lock(with_mfc or mfc.is_file())
    missing, pending = [], []
    archives = 0
    # Check everything already present before fetching or installing anything.
    for group in groups:
        folder = dest / group["target"]
        installed = folder.exists()
        if installed:
            verify_install(folder, group)
            print("Verified", group["target"], group["files"], "files", flush=True)
        else:
            missing.append(group)
        for entry in group["archives"]:
            path = cache / entry["file"]
            if path.exists():
                verify_archive(path, entry)
                archives += 1
            elif not installed:
                pending.append((path, entry))
    if check and missing:
        raise FileNotFoundError("Missing tool directories: " +
                                ", ".join(group["target"] for group in missing))
    if offline and pending:
        raise FileNotFoundError("Missing offline archives: " +
                                ", ".join(str(path) for path, _ in pending))
    for path, entry in pending:
        fetch(path, entry)
        archives += 1
    for group in missing:
        install_group(dest, cache, group)
        print("Installed", group["target"], group["files"], "files", flush=True)
    count = sum(group["files"] for group in groups)
    print(f"OK: {count} installed files, {archives} verified archives, "
          f"{len(missing)} groups installed")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", type=Path, default=ROOT / ".tmp",
                        help="tool root used by build_client.py (default .tmp)")
    parser.add_argument("--cache", type=Path, help="package cache root (default --dest)")
    parser.add_argument("--check", action="store_true", help="read-only local verification")
    parser.add_argument("--offline", action="store_true", help="use only existing packages")
    parser.add_argument("--with-mfc", action="store_true",
                        help="Use the complete VC + MFC profile for a fresh tool directory")
    args = parser.parse_args()
    if not args.check and (os.name != "nt" or sysconfig.get_platform() != "win-amd64"):
        parser.error("Installation requires Windows x64 Python.")
    try:
        prepare(args.dest.resolve(), (args.cache or args.dest).resolve(), args.check, args.offline, args.with_mfc)
    except (BadZipFile, OSError, HTTPException, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Windows toolchain setup failed: {error}\n")


if __name__ == "__main__":
    main()
