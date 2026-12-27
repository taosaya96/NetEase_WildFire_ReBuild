"""Compile the x86 BAG reader and compare real payloads to viewer-webgpu.

    python -X utf8 -B port/desktop/bag/tests.py --root <full-project>

All compiler outputs and synthetic archives stay in port/build/bag-test.
The OSE integration uses a private copy of bwresource.cpp, never the build tree.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
OUT = DESKTOP.parent / "build/bag-test"
sys.path.insert(0, str(DESKTOP))
from bag import apply
import build_client
from resource_audit import Assets
from bag.paths import build_paths, scene_paths
from ui_assets import symbols, template_symbols
from ui.wap import Sprite, HEADER


def compile_tests():
    env = build_client.environment()
    OUT.mkdir(parents=True, exist_ok=True)
    common = [shutil.which("cl.exe", path=env["PATH"]), "/nologo", "/EHsc", "/O2", "/MD", "/W3", "/std:c++14"]
    sp.run(common + ["/I"+str(DESKTOP / "ui"), str(HERE / "probe.cpp"), "/Fe:probe.exe", "/Fo:probe.obj"],
           env=env, cwd=OUT, check=True)
    shadow = OUT / "ose"
    staged = shadow / "lib/resmgr/bwresource.cpp"
    staged.parent.mkdir(parents=True, exist_ok=True)
    source = build_client.SRC
    shutil.copyfile(source / "lib/resmgr/bwresource.cpp", staged)
    apply(shadow)
    once = staged.read_bytes()
    apply(shadow)
    assert once == staged.read_bytes() and once.count(b"X9BagFileSystem::create") == 1
    includes = ["lib/resmgr", "lib", "third_party", "third_party/python/Include",
                "third_party/python/PC", "third_party/re2"]
    flags = ["BW_CLIENT", "WIN32", "_WIN32_WINNT=0x0501", "UNICODE", "_UNICODE",
             "PCH_SUPPORT=1", "CODE_INLINE", "HAVE_ZIP", "USE_MEMHOOK", "NDEBUG",
             "_HYBRID", "_LIB", "ALLOW_STACK_CONTAINER", "Py_BUILD_CORE",
             "_SILENCE_TR1_NAMESPACE_DEPRECATION_WARNING", 'BW_BUILD_PLATFORM="win32"']
    ose = common + ["/Zm282", "/arch:SSE", "/I"+str(staged.parent)] + ["/D"+v for v in flags] + ["/I"+str(source / v) for v in includes]
    sp.run(ose + ["/c", "/Fo:bwresource.obj", str(staged)],
           cwd=OUT, env=env, check=True)
    print("x86 probe linked and private OSE bwresource.cpp compiled. apply() is idempotent.")
    libraries = [build_client.OUT / folder / name / (name + ".lib")
                 for folder, names in [("lib", ["resmgr", "cstdmf", "math", "memhook"]),
                                       ("third_party", ["nedalloc", "zip", "re2"])]
                 for name in names]
    winlibs = "winmm ws2_32 psapi d3dx9 d3d9 user32 gdi32 ole32 shell32 shlwapi version advapi32"
    sp.run(ose + [str(HERE / "ose_probe.cpp"), "/Fe:ose_probe.exe", "/Fo:ose_probe.obj",
                  "bwresource.obj", *map(str, libraries), *[name+".lib" for name in winlibs.split()],
                  "/link", "/SUBSYSTEM:CONSOLE", "/OPT:REF"],
           cwd=OUT, env=env, check=True)


def query(folder, paths, bad_index=False):
    text = "".join(path + "\n" for path in paths)
    proc = sp.run([str(OUT / "probe.exe")], input=text.encode("utf8"), stdout=sp.PIPE,
                  env=dict(os.environ, WF_X9_RES=str(folder)), cwd=OUT, timeout=90)
    if bad_index:
        assert proc.returncode == 2, f"corrupt index was accepted (exit {proc.returncode})"
        return
    proc.check_returncode()
    stream = io.BytesIO(proc.stdout)
    packages, entries = struct.unpack("<II", stream.read(8))
    items = {}
    for path in paths:
        kind, size, length = struct.unpack("<III", stream.read(12))
        data = None if length == 0xffffffff else stream.read(length)
        items[path] = (kind, size, data)
    assert not stream.read(1)
    return packages, entries, items


def make_bag(records):
    from resource_hash import path_hash
    body, index = bytearray(12), []
    for path, payload in records:
        offset, size = len(body), len(payload) + 24
        words = struct.unpack("<4I", hashlib.md5(payload).digest())
        body.extend(struct.pack("<6I", *(x ^ offset ^ 0x00AE457C for x in words),
                                offset ^ 0xCFFEFABA, size ^ offset ^ 0x91BFBFFE))
        body.extend(payload)
        index.append((path_hash(path), offset, size))
    struct.pack_into("<4sII", body, 0, b"2gab", len(index) ^ 0x27252421, len(body) ^ 0x3B343432)
    for key, offset, size in index:
        pos = len(body)
        body.extend(struct.pack("<III", key ^ pos ^ 0x5953565D, offset ^ pos ^ 0x6663696E, size ^ pos ^ 0x7B7D757D))
    return body


def negative_and_codec_tests():
    import lzokay
    rng = random.Random(63)
    values = [b"x", b"\0", b"a"*100000, b"foobar"*20000, bytes(range(256))*300]
    for n in [2, 3, 4, 15, 16, 32, 240, 256, 1022, 2048, 16400, 24000, 49140, 65535]:
        raw = rng.randbytes(n)
        values.extend([raw, raw*3, raw + raw[:n//3]*2])
    cases = [(str(i), b"ZZZZ" + struct.pack("<I", len(value)) + lzokay.compress(value))
             for i, value in enumerate(values)]
    # Inherit the build directory's Windows ACL. Python 3.13's 0700
    # TemporaryDirectory can exclude a separate restricted build process.
    temp = OUT / "fixtures"
    temp.mkdir(exist_ok=True)
    archive = temp / "test.bag"
    try:
        archive.write_bytes(make_bag(cases))
        paths = ["test/" + name for name, payload in cases]
        _, _, results = query(temp, paths)
        for path, expected in zip(paths, values, strict=True):
            assert results[path] == (2, len(expected), expected), path
        raw = make_bag([("ok", b"plain resource")])
        raw[36] ^= 1
        archive.write_bytes(raw)
        assert query(temp, ["test/ok"])[2]["test/ok"][2] is None
        for invalid in [raw[:-2], b"invalid", make_bag([("same", b"a"), ("same", b"b")])]:
            archive.write_bytes(invalid)
            query(temp, [], bad_index=True)
        for malformed in [b"\x11\0\0", b"\0", b"\x12X\x10\0", b"\x12X\x40\xFF\x11\0\0"]:
            archive.write_bytes(make_bag([("bad", b"ZZZZ" + struct.pack("<I", 10) + malformed)]))
            assert query(temp, ["test/bad"])[2]["test/bad"][2] is None
    finally:
        archive.unlink(missing_ok=True)
    print(f"{len(cases)} LZO comparisons, corrupt digest, 3 bad archives and 4 bad streams passed.")
    gui = temp / "gui.bag"
    try:
        raw = HEADER.pack(b"AS", 12, 1, 1, 17, 2, 0, 0) + b"\0\1" + b"\1\2\3\xff" * 256
        invalid = [raw[:-1], raw + b"\0", b"AP" + raw[2:], raw[:16] + b"\3\1" + raw[18:],
                   raw[:8] + b"\xff" * 4 + raw[12:], raw[:4] + b"\0\0" + raw[6:]]
        gui.write_bytes(make_bag([("ok.wap", raw)] + [(str(i) + ".wap", data)
                                                   for i, data in enumerate(invalid)]))
        bad_paths = [f"gui/{i}.dds" for i in range(len(invalid))] + [
            "gui/ok.x9f1.dds", "gui/ok.x9f.dds", "gui/ok.x9f-1.dds", "gui/ok.x9f13107.dds"]
        results = query(temp, ["gui/ok.dds", *bad_paths])[2]
        for name in bad_paths:
            assert results[name][0] == 0, name
        assert results["gui/ok.dds"][2][128:] == (b"\0" * 64 + b"\1\2\3\xff") * 2
    finally:
        gui.unlink(missing_ok=True)
    print("AS empty/partial tiles, six corrupt or unsupported files and four invalid frame paths passed.")


def test_login(root, assets):
    from PIL import Image
    table = symbols(root)
    names = ["gui/" + table[name] for name in template_symbols(root)]
    assert len(names) == 28
    checks, raw = {}, {}
    for path in names:
        raw[path] = assets.get(path)
        sprite = Sprite(raw[path])
        stem = path[:-4]
        for i in range(len(sprite.images)):
            checks[f"{stem}.x9f{i}.dds"] = (sprite, i)
        checks[stem + ".dds"] = (sprite, 0)
    results = query(assets.res, [*raw, *checks])[2]
    for path, original in raw.items():
        assert results[path][2] == original
    pixels = 0
    for path, (sprite, index) in checks.items():
        kind, size, dds = results[path]
        assert kind == 2 and size == len(dds) == 128 + sprite.width * sprite.height * 4, path
        bgra = sprite.bgra(index)
        assert dds[128:] == bgra, path
        with Image.open(io.BytesIO(dds)) as decoded:
            assert decoded.size == (sprite.width, sprite.height) and decoded.mode == "RGBA", path
            assert decoded.tobytes("raw", "BGRA") == bgra, path
        pixels += len(bgra) // 4
    print(f"Login UI: {len(names)} unchanged WAPs, {len(checks)-len(names)} frame DDS and "
          f"{len(names)} first-frame aliases, {pixels} BGRA pixel comparisons passed.")
    ap = {}
    for name in ("COMMON_BG_BLACK_HALF", "COMMON_BG_MENUITEM", "COMMON_BTN_LONG_Y_2",
                 "COMMON_BTN_PAGE_ACTIVE", "COMMON_BTN_PAGE_INACTIVE", "COMMON_INPUT_CONNER",
                 "ICON_EMOTE_08", "ICON_EMOTE_100"):
        wap = "gui/" + table[name]
        sprite = Sprite(assets.get(wap))
        assert sprite.pixel_bytes == 2
        for i in range(len(sprite.images)):
            ap[f"{wap[:-4]}.x9f{i}.dds"] = sprite.bgra(i)
        if name == "COMMON_BG_BLACK_HALF":
            assert sprite.bgra() == b"\0\0\0\x99" * (200 * 120)
    results = query(assets.res, list(ap))[2]
    for path, bgra in ap.items():
        assert results[path][2][128:] == bgra, path
    print(f"AP A4R4G4B4 static/animated frames: {len(ap)} pixel buffers compared including alpha.")


def verify_assets(root):
    a = Assets(root)
    (OUT / "empty-res").mkdir(exist_ok=True)
    overlay = OUT / "overlay-res"
    overlay.mkdir(exist_ok=True)
    (overlay / "resources.xml").write_bytes(b"loose")
    env = dict(os.environ, WF_X9_RES=str(a.res))
    env.pop("WF_X9_PATHS", None)
    def run_probe(*args):
        sp.run([str(OUT / "ose_probe.exe"), *args], cwd=OUT, check=True, timeout=30, env=env)
    run_probe()
    manifest = OUT / "listing.txt"
    report = build_paths(root, manifest, a)
    print(f"{report['files']} named resources. {len(report['skipped_mismatches'])} unmatched paths skipped.")
    assert not report["skipped_mismatches"], report["skipped_mismatches"][:5]
    with manifest.open("ab") as f:
        f.write(b"entities/common/consts/x9_fake.o\n../entities/untested\n")
    env["WF_X9_PATHS"] = str(manifest)
    run_probe()
    run_probe("--overlay")
    paths = {"resources.xml": "system/resources.xml", "scripts/entities.xml": "entities/entities.xml",
             "scripts/entity_defs/alias.xml": "entities/defs/alias.xml",
             "scripts/client/tw2.o": "entities/client/tw2.o", "ChAr\\Hero\\0003\\Body\\0003_Body_001.MODEL":
             "char/hero/0003/body/0003_body_001.model"}
    chinese = [name for name in manifest.read_text("utf8").splitlines()
               if name.startswith("entities/") and not name.isascii()]
    assert chinese, "No Chinese resource paths in the entity index"
    paths.update({name: name for name in chinese})
    print(f"Testing {len(chinese)} non-ASCII entity paths")
    paths.update({name: name for name in scene_paths(root, a) if name != "system/resources.xml"})
    for name, _, _ in a.packed.read(a.get("entities/entities.xml"))["children"]:
        paths["scripts/entity_defs/" + name + ".def"] = "entities/defs/" + name + ".def"
    directories = ["char", "char/hero", "char/hero/0003/body", "scripts", "scripts/entity_defs/",
                   "scripts/client/guis", "universes/eg"]
    absent = ["../entities/entities.xml", "/entities/entities.xml", "C:\\abs.xml",
              "scripts/client/tw2.py", "char/hero/../0003/invalid.model", "scripts/entity_defs/nothing.def"]
    count, entries, results = query(a.res, [*paths, *directories, *absent])
    assert count == len(a.bags) and entries == sum(len(b.entries) for b in a.bags.values())
    for directory in directories:
        assert results[directory][0] == 1, directory
    for path in absent:
        assert results[path][0] == 0, path
    total = 0
    for path, physical in paths.items():
        reference = a.get(physical)
        kind, size, payload = results[path]
        assert (kind, size, payload) == (2, len(reference), reference), (path, kind, size, len(reference))
        total += size
    print(json.dumps(dict(packages=count, entries=entries, byte_equal=len(paths), bytes=total,
                          directories=len(directories), rejected_or_missing=len(absent))))
    test_login(root, a)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    args = parser.parse_args()
    root = args.root or next((p for p in HERE.parents if (p / "viewer-webgpu/native_resources.py").is_file()), None)
    if not root:
        parser.error("pass --root pointing at the full WildFire project")
    if not __debug__:
        parser.error("tests require assertions enabled")
    compile_tests()
    verify_assets(root.resolve())
    negative_and_codec_tests()


if __name__ == "__main__":
    main()
