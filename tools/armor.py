"""Optional, read-only import of the practice character's HDR environment."""
import hashlib
import importlib.util
import subprocess
import tempfile
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "WildFire.RestoreKit"
# SRC: universes/eg/zd_gangtyztest/spaceparam.settings, Misc/char_env_map.
# The scene's env_map alias and this character map have identical bytes.
PROBE = "objects/cubemap/cubemap_hdr/room_church.dds"
PROBE_KEY = 0x1FF76461
PROBE_SHA256 = "52f5ceb24b7975587fb24138de4b65712fc739e59a140137510bd43cdc65a7bd"
PROBE_SIZE = 4194416
ARMOR = "char/hero/0003/armor/0003_armor_001"
BODY = "char/hero/0003/body/0003_body_001"
ARMOR_FX = "shaders/std_effects/wf_armor.fx"


def checked(data):
    if len(data) != PROBE_SIZE or hashlib.sha256(data).hexdigest() != PROBE_SHA256:
        raise ValueError("Unexpected practice HDR cubemap. Check the original client version.")
    return data


def read_cube(path):
    with path.open("rb") as f:
        return checked(f.read(PROBE_SIZE + 1))


def from_bag(bag, work, setup):
    # Use the existing kit reader and, if needed, its pinned offline dependency.
    checks = {i["file"]: i["sha256"] for i in json.loads((KIT / "data/checksums.json").read_bytes())}

    def verified(path):
        content = (KIT / path).read_bytes()
        if hashlib.sha256(content).hexdigest() != checks[path]:
            raise ValueError(f"Changed kit input {path}")
        return content

    # Load the verified native extension in a child so Windows releases its
    # .pyd before removing the temporary directory, even with an embedded Python.
    paths = [str(KIT / "tools")]
    flags = ["-P"]
    if importlib.util.find_spec("lzokay") is None:
        items = json.loads(verified("data/environment.json"))
        wheel, = [p for p in items if p["role"] == "reader"]
        for folder in (KIT, setup, ROOT / ".WildFire.Setup", ROOT.parent / "WildFire.RestoreKit"):
            path = folder / "packages" / wheel["file"]
            if path.is_file():
                if hashlib.sha256(path.read_bytes()).hexdigest() != wheel["sha256"]:
                    raise ValueError("Unexpected LZO package")
                with ZipFile(path) as archive:
                    archive.extractall(work / "reader")
                paths.append(str(work / "reader"))
                flags = ["-I", "-S"]
                break
        else:
            raise ImportError("Missing the restore kit reader")
    verified("tools/native_resources.py")
    code = ("import sys\n"
            "sys.path[:0] = sys.argv[3:]\n"
            "from native_resources import Bag\n"
            "sys.stdout.buffer.write(Bag(sys.argv[1]).read(int(sys.argv[2])))\n")
    run = subprocess.run([sys.executable, *flags, "-B", "-c", code, str(bag), str(PROBE_KEY), *paths],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if run.returncode:
        raise ValueError("Cannot read the practice environment. Check objects.bag and the LZO reader.")
    return checked(run.stdout)


def cache(data, path):
    # Publish only a complete, verified map. Never overwrite a pre-existing file.
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return read_cube(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        ready = Path(tmp) / path.name
        ready.write_bytes(data)
        try:
            if os.name == "nt":
                ready.rename(path)  # Windows fails if another writer won the race.
            else:
                os.link(ready, path)
        except FileExistsError:
            return read_cube(path)
    return data


def environment(project, work, root=None):
    """Keep the extra DDS outside the frozen project. The client sees only loose files."""
    setup = project.parent / ".WildFire.Setup"
    cached = ROOT / ".WildFire.Setup" / "portrait" / PROBE
    if root is None:
        for path in (project / "res" / PROBE, cached):
            if path.is_file():
                return read_cube(path)
    roots = [root] if root else [os.environ.get("WF_PROJECT_ROOT"), project.parent, ROOT, ROOT.parent]
    for source in filter(None, roots):
        base = Path(source)
        for res in (base / "client/res", base / "res", base):
            loose, archive = res / PROBE, res / "objects.bag"
            if loose.is_file():
                data = read_cube(loose)
            elif archive.is_file():
                try:
                    data = from_bag(archive, work, setup)
                except ImportError as error:
                    if root is not None:
                        raise ValueError("Use the restore kit's matching lzokay wheel or the loose HDR map") from error
                    continue
            else:
                continue
            return cache(data, cached)
    if root is not None:
        raise ValueError("Expected the original client/res with objects.bag or the loose character cubemap")
    return None
