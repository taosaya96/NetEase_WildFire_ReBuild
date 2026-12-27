"""Restore the pinned Win32 engine and rendering resources using Git 2.45+.

    python -B port/desktop/checkout_engine.py --check
    python -B port/desktop/checkout_engine.py
    python -B port/desktop/checkout_engine.py --from-local .tmp --dest D:/clean-source

Existing trees are inspected offline, never updated. Use a fresh destination if
they have local changes. Local restoration copies only selected Git objects,
without hard links, shared object stores, or a dependency on the original tree.
"""
import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat
import subprocess
import uuid


DEFAULT = Path(__file__).resolve().parents[2] / ".tmp"
NOTICES = ("LICENSE", "THIRD-PARTY-NOTICES")
MEDIA = frozenset("aif aiff wav mp3 mp4 ogg mid midi m4a wma flac aac opus "
                  "flv webm avi mov wmv fsb bank xma wem".split())


@dataclass(frozen=True)
class Project:
    name: str
    url: str
    commit: str
    directories: tuple
    files: tuple
    include_media: bool = False

    def patterns(self):
        # Non-cone mode avoids unrelated files in ancestor directories (RPMs,
        # other games' launchers) and normally excludes Python audio fixtures.
        patterns = (["/" + name for name in self.files] +
                    ["/" + name + "/" for name in self.directories])
        if not self.include_media:
            patterns += ["!*." + ext for ext in sorted(MEDIA)]
        return patterns


# SRC: build_client.py::prepare and probe_client.py::{stage,stage_scripts}.
PROJECTS = (
    Project("bw14", "https://github.com/v2v3v4/BigWorld-Engine-14.4.1.git",
            "3d3cc16ae60bb1d71cb014e9b0539e54e6d8c4fb",
            tuple("programming/bigworld/" + name for name in
                  ("build", "client", "common", "lib", "third_party", "tools")),
            NOTICES + (".gitattributes", "programming/bigworld/CMakeLists.txt"),
            include_media=True),
    Project("bw-assets", "https://github.com/ngpong/BigWorld-Engine-14.4.1-Full.git",
            "ebfedfae0245ee259dbf4b7ab7acbae344c465dc",
            tuple("game/res/bigworld/" + name for name in
                  ("helpers", "materials", "shaders", "system", "scripts/common")) +
                 ("game/bin/tools/worldeditor/resources",),
            NOTICES + ("game/res/bigworld/texture_details.xml","game/res/bigworld/resources.xml"),
            include_media=True),
)


def git(folder, *args, online=False, stdin=None, stdout=subprocess.PIPE, data=None):
    # Keep inspection read-only even in a partial clone with missing objects.
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="https" if online else "",
               GIT_NO_LAZY_FETCH="0" if online else "1", GIT_LFS_SKIP_SMUDGE="1")
    result = subprocess.run(
        ["git", "-c", "core.longpaths=true", "-c", "core.fsmonitor=false",
         "-c", "maintenance.auto=false", "-C", str(folder), *args],
        env=env, stdin=stdin, input=data, stdout=stdout, stderr=subprocess.PIPE)
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"{folder}: git {args[0]} failed ({result.returncode}) {message[-900:]}")
    return result.stdout


def selected(folder, project):
    """Read filenames and blob IDs from the commit, never from editable files."""
    data = git(folder, "ls-tree", "-r", "-z", project.commit, "--",
               *project.directories, *project.files)
    files = {}
    for entry in data.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        path = name.decode("utf-8")
        if project.include_media or path.rpartition(".")[2].lower() not in MEDIA:
            files[path] = meta.split()[2]
    for path in project.files:
        if path not in files:
            raise RuntimeError(f"{project.name}: missing committed file {path}")
    for path in project.directories:
        if not any(name.startswith(path + "/") for name in files):
            raise RuntimeError(f"{project.name}: missing committed directory {path}")
    return files


def verify(folder, project, strict=False, allow_missing=False):
    if not (folder / ".git").exists():
        raise RuntimeError(f"{folder} is missing or is not an engine checkout")
    remote = git(folder, "config", "--get", "remote.origin.url").decode().strip()
    head = git(folder, "rev-parse", "HEAD").decode().strip()
    if remote != project.url or head != project.commit:
        raise RuntimeError(f"{folder}: expected {project.url} at {project.commit}, got HEAD {head}")
    if git(folder, "config", "--bool", "--get", "core.sparseCheckout").strip() != b"true":
        raise RuntimeError(f"{folder}: sparse checkout is disabled")
    dirty = git(folder, "status", "--porcelain=v1", "-z", "--ignored=matching",
                "--untracked-files=normal")
    if dirty:
        first = dirty.split(b"\0", 1)[0].decode("utf-8", "replace")
        raise RuntimeError(f"{folder}: local changes ({first}). Use a fresh --dest.")
    files = selected(folder, project)
    visible = {row[2:].decode("utf-8") for row in git(folder, "ls-files", "-v", "-z").split(b"\0")
               if row.startswith(b"H ")}
    missing = files.keys() - visible
    extra = visible - files.keys()
    if (missing and not allow_missing) or (strict and extra):
        raise RuntimeError(f"{folder}: missing {len(missing)} or unexpected {len(extra)} "
                           f"files, e.g. {min(missing or extra)}. Use a fresh --dest.")
    return files, len(extra)


def expand(folder, project):
    """Hydrate newly selected paths in a clean partial checkout."""
    files, _ = verify(folder, project, allow_missing=True)
    visible = {row[2:].decode("utf-8") for row in git(folder, "ls-files", "-v", "-z").split(b"\0")
               if row.startswith(b"H ")}
    if files.keys() - visible:
        git(folder, "sparse-checkout", "set", "--no-cone", "--stdin",
            data=("\n".join(project.patterns()) + "\n").encode("utf-8"), online=True)
        files, _ = verify(folder, project)
    return files


def copy_objects(source, staging, project, files):
    # A local clone of a partial repository can copy unrelated blobs or try
    # to download missing history. Transfer just one commit, its tree objects,
    # and the blobs allowed by the manifest. No checkout of the full game.
    trees = git(source, "rev-list", "--objects", "--no-object-names",
                "--filter=blob:none", "--max-count=1", project.commit)
    ids = trees + b"".join(oid + b"\n" for oid in sorted(set(files.values())))
    pack = staging / ".git/source.pack"
    with pack.open("xb") as out:
        git(source, "pack-objects", "--stdout", "--window=0", data=ids, stdout=out)
    with pack.open("rb") as stream:
        git(staging, "index-pack", "--stdin", "--promisor", stdin=stream)
    pack.unlink()
    (staging / ".git/shallow").write_bytes((project.commit + "\n").encode("ascii"))


def remove_staging(folder, parent):
    if folder.resolve().parent != parent.resolve() or not folder.name.startswith(".bw-stage-"):
        raise RuntimeError(f"Refusing to remove unrelated path {folder}")

    def writable(function, name, exc):
        if not isinstance(exc[1], PermissionError):
            raise exc[1]
        os.chmod(name, stat.S_IWRITE)
        function(name)

    shutil.rmtree(folder, onerror=writable)


def restore(root, project, local=None):
    target = root / project.name
    if target.exists():
        raise FileExistsError(f"Refusing to replace {target}")
    if local is not None:
        source = local / project.name
        files, _ = verify(source, project)
    staging = root / (".bw-stage-" + uuid.uuid4().hex)
    staging.mkdir(parents=True)
    try:
        git(staging, "init", "-q")
        git(staging, "remote", "add", "origin", project.url)
        for key, value in [("core.longpaths", "true"), ("core.autocrlf", "false"),
                           ("remote.origin.promisor", "true"),
                           ("remote.origin.partialclonefilter", "blob:none")]:
            git(staging, "config", key, value)
        git(staging, "sparse-checkout", "set", "--no-cone", "--stdin",
            data=("\n".join(project.patterns()) + "\n").encode("utf-8"))
        if local is None:
            git(staging, "fetch", "--depth=1", "--no-tags", "--filter=blob:none",
                "origin", project.commit, online=True)
        else:
            copy_objects(source, staging, project, files)
        git(staging, "checkout", "-q", "--detach", project.commit, online=local is None)
        result = verify(staging, project, strict=True)
        if target.exists():
            raise FileExistsError(f"Refusing to replace {target}")
        staging.rename(target)
        return result
    finally:
        if staging.exists():
            remove_staging(staging, root)


def prepare(root, check=False, local=None, projects=PROJECTS):
    missing = []
    for project in projects:
        folder = root / project.name
        if folder.exists():
            if check:
                files, extra = verify(folder, project)
            else:
                files = expand(folder, project)
                extra = 0
            print(f"Verified {project.name} {project.commit} | {len(files)} required files, "
                  f"{extra} other tracked files left untouched", flush=True)
        else:
            missing.append(project)
    if missing and check:
        raise FileNotFoundError("Missing " + ", ".join(p.name for p in missing) + f" under {root}")
    for project in missing:
        print("Restoring", project.name, "from", local or project.url, flush=True)
        files, _ = restore(root, project, local)
        print(f"Restored {project.name} {project.commit} | {len(files)} files", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", type=Path, default=DEFAULT, help="dependency root (default .tmp)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="read-only offline verification")
    modes.add_argument("--from-local", type=Path, help="restore offline from existing pinned trees")
    args = parser.parse_args()
    try:
        prepare(args.dest.resolve(), args.check, args.from_local and args.from_local.resolve())
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"Engine preparation failed: {exc}\n")


if __name__ == "__main__":
    main()
