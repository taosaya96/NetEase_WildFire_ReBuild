"""Restore and launch a pinned BigWorld 14.4.1 WorldEditor sandbox.

The editor uses an independent copy of the recovered practice space and never
writes to the source BAG archives or original client resources.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from build_client import BASE, DEPS, LOG, ROOT, environment

EDITOR_ROOT = BASE / "worldeditor"
EDITOR_BUILD = BASE / "worldeditor-build"
EDITOR_RES = EDITOR_ROOT / "res"
EDITOR_BIN = BASE / "game/bin/tools/worldeditor/win32"
EDITOR_EXE = EDITOR_BIN / "worldeditor.exe"
SOURCE_RES = BASE / "game/res"


def copy_tree(source, destination):
    if not source.is_dir():
        raise FileNotFoundError(source)
    shutil.copytree(source, destination, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))


def prepare_resources(project_root):
    if not EDITOR_EXE.is_file():
        raise FileNotFoundError(f"Build WorldEditor first: {EDITOR_EXE}")
    engine_assets = DEPS / "bw-assets/game/res/bigworld"
    editor_assets = DEPS / "bw-assets/game/bin/tools/worldeditor/resources"
    copy_tree(engine_assets, EDITOR_RES / "bigworld")
    copy_tree(editor_assets, EDITOR_RES / "resources")
    # BWResource resolves resource IDs relative to each search root. Put the
    # X9-compatible shared folders directly at the first editor root.
    for folder in ("helpers", "materials", "shaders", "system"):
        copy_tree(SOURCE_RES / folder, EDITOR_RES / folder)
    shutil.copyfile(SOURCE_RES / "resources.xml", EDITOR_RES / "resources.xml")

    # Restore named source files from BAGs, not from a prior client staging
    # directory. Preserve entries without a verified original path as opaque
    # records and write manifests alongside the editable resource tree.
    sys.path.insert(0, str(ROOT))
    from port.desktop.unpack_bag import restore_practice
    from port.desktop.scene import PRACTICE

    restored = restore_practice(project_root, EDITOR_RES)
    if restored["scene_resources"] < 1 or restored["named_entries"] < restored["scene_resources"]:
        raise RuntimeError(f"Incomplete practice BAG restoration: {restored}")

    # Force the startup MRU to the validated practice space and disable remote
    # locking. Resource roots are absolute to avoid cwd-dependent resolution.
    options_source = (DEPS / "bw14/programming/bigworld/build/bw_internal/scripts/testing/data/worldeditor.options")
    text = options_source.read_text("utf-8")
    text = text.replace("spaces/highlands", PRACTICE)
    text = text.replace("<use>\tfalse\t</use>", "<use>\tfalse\t</use>")
    text = text.replace("<enable>\ttrue\t</enable>", "<enable>\tfalse\t</enable>")
    options = EDITOR_BIN / "worldeditor.options"
    options.write_text(text, encoding="utf-8")
    (EDITOR_BIN / "paths.xml").write_text(
        f"<paths><Path>{EDITOR_RES.as_posix()}</Path>"
        f"<Path>{(EDITOR_RES / 'bigworld').as_posix()}</Path></paths>\n",
        encoding="utf-8")
    # The tool is a 32-bit MSVC build. Keep its runtime self-contained so a
    # machine-wide Visual C++ installation is not required for this sandbox.
    vc_bin = DEPS / "vc/Contents/VC/Tools/MSVC/14.16.27023/bin/Hostx64/x86"
    for name in ("msvcp140.dll", "vcruntime140.dll"):
        source = vc_bin / name
        if source.is_file():
            shutil.copyfile(source, EDITOR_BIN / name)
    return {"scene": PRACTICE, "restoration": restored,
            "options": str(options), "resource_root": str(EDITOR_RES)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="full WildFire project root")
    parser.add_argument("--build", action="store_true", help="build worldeditor target first")
    parser.add_argument("--prepare-only", action="store_true", help="stage resources, do not launch")
    parser.add_argument("--seconds", type=int, default=30, help="launch observation window")
    args = parser.parse_args()
    project_root = args.root or ROOT
    if args.build:
        import build_client
        build_client.prepare()
        cmake = DEPS / "cmake-tools/cmake/data/bin/cmake.exe"
        ninja = DEPS / "cmake-tools/bin/ninja.exe"
        build_client.run("worldeditor-configure", [str(cmake), "-G", "Ninja",
            "-S", str(build_client.SRC), "-B", str(EDITOR_BUILD),
            "-DBW_CMAKE_TARGET=tools", "-DBW_UNIT_TESTS_ENABLED=OFF",
            "-DMSVC14=ON", "-DBUILTIN_MULTIBYTECODEC=ON",
            "-DCMAKE_BUILD_TYPE=Hybrid", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"])
        build_client.run("worldeditor-build", [str(ninja), "-j", "6", "-k", "12",
                         "worldeditor"], cwd=EDITOR_BUILD)
    report = prepare_resources(project_root.resolve())
    print("Prepared:", report, flush=True)
    if args.prepare_only:
        return
    # Launching a desktop editor is explicit; do not start a second instance.
    check = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-Process worldeditor -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id"],
                           capture_output=True, text=True)
    if check.stdout.strip():
        raise RuntimeError("WorldEditor is already running; refusing to open a second instance")
    env = environment()
    env["WF_X9_TRACE"] = "1"
    log = LOG / "worldeditor-runtime.log"
    trace = EDITOR_BIN / "x9-client.log"
    trace.write_bytes(b"")
    with log.open("wb") as stream:
        process = subprocess.Popen([str(EDITOR_EXE), "--res", str(EDITOR_RES)], cwd=EDITOR_BIN,
                                   env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            code = process.wait(timeout=args.seconds)
        except subprocess.TimeoutExpired:
            print(f"WorldEditor remained open for {args.seconds}s (PID {process.pid}); left running.")
            return
    print(f"WorldEditor exited with code {code}; log: {log}")
    if code:
        raise SystemExit(code)


if __name__ == "__main__":
    main()
