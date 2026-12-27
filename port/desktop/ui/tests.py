"""Compile an isolated OSE UI integration and test an offscreen x86 D3D9 draw.

    python -B port/desktop/ui/tests.py --root <full-project>

All compiler outputs are isolated in port/build/ui-test. No game is started.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import uuid

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "build/ui-test"
sys.path.insert(0, str(HERE.parent))
import build_client
from ui import apply


def compile_ui():
    env = build_client.environment()
    source = build_client.SRC
    shadow = OUT / "ose"
    staged = shadow / "client/finale_app.cpp"
    staged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / "client/finale_app.cpp", staged)
    apply(shadow)
    once = staged.read_bytes()
    apply(shadow)
    assert once == staged.read_bytes() and once.count(b"X9Draw::draw();") == 1
    assert once.index(b"pipeline()->end();") < once.index(b"X9Draw::draw();") < once.index(b"Moo::rc().endScene();")
    assert once.index(b"Moo::rc().endScene();") < once.index(b"X9Draw::capture();") < once.index(b"Moo::rc().present();")
    cl = shutil.which("cl.exe", path=env["PATH"])
    common = [cl, "/nologo", "/EHsc", "/MD", "/W3", "/O2", "/std:c++14", "/arch:SSE", "/DNDEBUG",
              "/DUNICODE", "/D_UNICODE", "/DPy_BUILD_CORE", "/DWIN32",
              "/I"+str(source/"third_party/python/Include"), "/I"+str(source/"third_party/python/PC")]
    includes = ["client", "lib", "third_party", "", "lib/emptyvoip",
                "third_party/curl/builds/libcurl-vc14-x86-release-static-sspi/include",
                "third_party/re2", "third_party/openautomate/inc"]
    flags = ["BW_CLIENT", "_WIN32_WINNT=0x0501", "NTDDI_VERSION=0x05010000", "PCH_SUPPORT=1",
             "CODE_INLINE", "USE_MEMHOOK", "_HYBRID", "ALLOW_STACK_CONTAINER", "_WINDOWS",
             "_USING_V110_SDK71_", "_SILENCE_TR1_NAMESPACE_DEPRECATION_WARNING",
             'BW_BUILD_PLATFORM="win32"', "BW_AWESOMIUM_SUPPORT=0", "CURL_STATICLIB"]
    sp.run(common + ["/c", "/Zm282", "/Fo:finale_app.obj", *["/D"+v for v in flags],
                     *["/I"+str(source/v) for v in includes], str(staged)], cwd=OUT, env=env, check=True)
    print("OSE FinaleApp + _x9draw private copy compiled; hook order and idempotency verified.", flush=True)
    return common, env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    args = parser.parse_args()
    root = args.root or next((p for p in HERE.parents if (p / "client/res/gui.bag").is_file()), None)
    if not root or not __debug__:
        parser.error("need --root pointing at the full WildFire project and assertions enabled")
    common, env = compile_ui()
    python = build_client.OUT / "static-libs/python27.lib"
    support = [str(build_client.OUT / folder / name / (name + ".lib"))
               for folder, names in [("lib", ["cstdmf", "math", "memhook"]),
                                     ("third_party", ["nedalloc", "zip", "re2"])]
               for name in names]
    sp.run(common + ["/I"+str(HERE), "/I"+str(HERE.parent/"bag"),
                     str(HERE / "probe.cpp"), "/Fe:ui_probe.exe", "/Fo:ui_probe.obj",
                     str(python), *support, "winmm.lib", "psapi.lib", "shlwapi.lib",
                     str(build_client.SRC / "third_party/openssl-vs2015/lib/libeay32MT.lib"),
                     "d3d9.lib", "d3dx9.lib", "user32.lib", "gdi32.lib", "ws2_32.lib",
                     "shell32.lib", "advapi32.lib", "version.lib", "ole32.lib", "oleaut32.lib",
                     "rpcrt4.lib", "msi.lib", "cabinet.lib", "/link", "/SUBSYSTEM:CONSOLE", "/OPT:REF"],
           cwd=OUT, env=env, check=True)
    from PIL import Image
    capture = OUT / ("test-" + uuid.uuid4().hex + ".bmp")
    layout = capture.with_suffix(".layout.bmp")
    nested = capture.with_suffix(".nested.bmp")
    try:
        sp.run([str(OUT/"ui_probe.exe")], cwd=OUT, check=True, timeout=40,
               env=dict(os.environ, WF_X9_RES=str(root.resolve()/"client/res"), WF_X9_CAPTURE=str(capture),
                        WF_X9_LAYOUT_BMP=str(layout), WF_X9_LAYOUT_EX_BMP=str(nested)))
        with Image.open(capture) as image:
            assert image.format == "BMP" and image.size == (320, 152)
            assert image.getpixel((4, 4))[:3] == (255, 0, 0)
            r, g, b = image.getpixel((16, 16))[:3]
            assert 126 <= r <= 128 and g == 0 and 127 <= b <= 129
            assert image.getpixel((239, 32))[:3] == (0, 0, 0)
            assert image.getpixel((240, 32))[:3] == (0, 192, 0)
            assert image.getpixel((254, 31))[:3] == (17, 34, 51)
            assert image.getpixel((275, 83))[:3] == (0, 0, 255)
            assert image.getpixel((280, 83))[:3] == (255, 0, 0)
            assert image.getpixel((296, 93))[:3] == (0, 0, 255)
            assert image.getpixel((296, 103))[:3] == (255, 0, 0)
            r, g, b = image.getpixel((243, 42))[:3]
            assert r == 0 and 95 <= g <= 97 and 127 <= b <= 129
        print("WAP/DDS dimensions, one-shot capture, no overwrite and captured pixel checks passed.")
        for preview in (layout, nested):
            with Image.open(preview) as image:
                assert image.format == "BMP" and image.size == (318, 149)
                assert image.getpixel((4, 4))[:3] == (255, 0, 0)
                assert image.getpixel((240, 32))[:3] == (0, 192, 0)
                assert image.getpixel((254, 31))[:3] == (17, 34, 51)
        print("Isolated layout preview, nested scene and backbuffer preservation verified.")
    finally:
        for path in (capture, layout, nested):
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
