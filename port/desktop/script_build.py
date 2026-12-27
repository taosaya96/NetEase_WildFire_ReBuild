"""Build standard CPython 2.7 artifacts without importing a game module."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile

# SRC: third_party/python/Python/import.c (CPython 2.7.7, non-Unicode mode).
HEADER = struct.pack("<H2sI", 62211, b"\r\n", 0)


def compile_batch(exe, files):
    request = bytearray()
    for name, data in files:
        if b"\0" in data:
            raise ValueError(f"Embedded NUL in {name}")
        frame = name.encode("utf8") + b"\0" + data
        request.extend(struct.pack("<I", len(frame)))
        request.extend(frame)
    output = subprocess.check_output([exe, "--pyc"], input=request, timeout=120)
    pos = 0
    for name, _ in files:
        size, = struct.unpack_from("<I", output, pos)
        pos += 4
        pyc = output[pos:pos + size]
        if len(pyc) != size or not pyc.startswith(HEADER + b"c"):
            raise ValueError(f"Bad CPython 2.7 output for {name}")
        yield name + "c", pyc
        pos += size
    if pos != len(output):
        raise ValueError("Unexpected trailing compiler output")


def build_scripts(recovered, compiler, output):
    source = recovered / "ENTITIES_PY"
    original = json.loads((recovered / "manifest.json").read_text("utf8"))
    baseline = {row["path"]: row["sha256"] for row in original["files"]}
    paths = sorted(p.relative_to(source).as_posix() for p in source.rglob("*.py"))
    missing = baseline.keys() - set(paths)
    if missing or not paths or len(baseline) != original["total"]:
        raise ValueError(f"Incomplete source tree or manifest, missing {sorted(missing)[:5]}")
    hashes = {}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / output.name
        with zipfile.ZipFile(archive, "x") as out:
            for start in range(0, len(paths), 64):
                files = [(name, (source / name).read_bytes()) for name in paths[start:start + 64]]
                for name, data in files:
                    hashes[name] = hashlib.sha256(data).hexdigest()
                for name, data in compile_batch(compiler / "x9-compile.exe", files):
                    out.writestr(zipfile.ZipInfo(name), data)
        with zipfile.ZipFile(archive) as check:
            if check.namelist() != [name + "c" for name in paths] or check.testzip() is not None:
                raise ValueError("Bytecode archive inventory or CRC mismatch")
        archive.replace(output)
    return {"compiled": len(paths), "edited_or_added": sum(
        baseline.get(name) != value for name, value in hashes.items()),
        "archive_sha256": hashlib.sha256(output.read_bytes()).hexdigest()}
