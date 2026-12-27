"""Compile only the offline x86 codec probe. Requires existing OSE libraries."""
from pathlib import Path
import os
import random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE.parent)]
import build_client as build
from wfsrv.v2.protocol.codec import encode_value, decode_value


OUT = ROOT / "port/build/wire"
EXE = OUT / "codec_probe.exe"


def toolchain():
    env = build.environment()
    env["VCToolsDisableTelemetry"] = "1"
    dx = build.DEPS / "sdk/microsoft.dxsdk.d3dx/build/native/release/bin/x86"
    env["PATH"] = str(dx) + os.pathsep + env["PATH"]
    return env


def compile_probe():
    if not (build.OUT / "lib/entitydef/entitydef.lib").is_file():
        raise FileNotFoundError("Build the Win32 OSE client libraries first")
    OUT.mkdir(parents=True, exist_ok=True)
    compiler = build.DEPS / "vc/Contents/VC/Tools/MSVC/14.16.27023/bin/Hostx64/x86/cl.exe"
    # SRC: OSE build/cmake Win32 Hybrid options. Use the existing static
    # libraries read-only. Never rebuild or write into the client output.
    macros = """ALLOW_STACK_CONTAINER BW_CLIENT CODE_INLINE NTDDI_VERSION=0x05010000
        PCH_SUPPORT=1 Py_BUILD_CORE UNICODE USE_MEMHOOK _HYBRID _LIB
        _CRT_NONSTDC_NO_DEPRECATE _CRT_SECURE_NO_DEPRECATE
        _SILENCE_TR1_NAMESPACE_DEPRECATION_WARNING _UNICODE _USING_V110_SDK71_
        _WIN32_IE=0x0600 _WIN32_WINDOWS=0x0501 _WIN32_WINNT=0x0501 WIN32 _WINDOWS NDEBUG""".split()
    options = ["/nologo", "/EHsc", "/arch:SSE", "/GR", "/fp:fast", "/O2", "/MD", "/Gy",
               '/DBW_BUILD_PLATFORM="win32"', *("/D" + s for s in macros)]
    for sub in ["lib", "third_party", "third_party/python/Include", "third_party/python/PC"]:
        options.append("/I" + str(build.SRC / sub))
    # ScriptDataSource/ScriptDataSink also pull in chunk's UserDataObject.
    libs = sorted((build.OUT / "lib").glob("*/*.lib"))
    libs += [build.OUT / s for s in [
        "client/x9_dx_guids.lib", "static-libs/python27.lib", "third_party/nedalloc/nedalloc.lib",
        "third_party/zip/zip.lib", "third_party/re2/re2.lib",
        "third_party/png/projects/visualc71/libpng.lib"]]
    libs += [build.SRC / "third_party/openssl-vs2015/lib" / s
             for s in ["libeay32MT.lib", "ssleay32MT.lib"]]
    libs += """kernel32.lib user32.lib gdi32.lib shell32.lib ole32.lib oleaut32.lib uuid.lib
            advapi32.lib winmm.lib wtsapi32.lib psapi.lib setupapi.lib cabinet.lib msi.lib
            rpcrt4.lib ws2_32.lib shlwapi.lib version.lib d3d9.lib d3dx9.lib dxguid.lib
            dinput8.lib wldap32.lib winspool.lib comdlg32.lib odbc32.lib odbccp32.lib""".split()
    cmd = [compiler, *options, HERE / "codec_probe.cpp", "/link", "/INCREMENTAL:NO",
           "/OPT:REF", "/SUBSYSTEM:CONSOLE", *libs]
    process = subprocess.run(cmd, cwd=OUT, env=toolchain(), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120)
    (OUT / "build.log").write_bytes(process.stdout)
    if process.returncode:
        print(process.stdout.decode("utf-8", "replace")[-2500:])
        raise SystemExit(process.returncode)


def verify():
    cases = [("c", (0, -1, 1)), ("c", (-32768.5, 0.5, 32767.49)),
             ("c", (-1.5, 2.5, 3.5)), ("c", (.500000000001, -.500000000001, 1.499999999999)),
             ("u", (0, 127, 128, 16384)), ("u", (2**24 + 1, 2**32 + 1, 2**63 + 1, 2**64 - 1)),
             ("u", (-1, -2, 1, 2**64 + 31))]
    # All representable int16 values and ties. The positive overflow at
    # 32767.5 is covered by the rejection cases below.
    for n in range(-32768, 32768):
        cases.append(("c", (n, n + .5 if n < 32767 else n, -1 - n)))
    for shift in range(7, 64, 7):
        limit = 1 << shift
        cases.append(("u", (limit - 1, limit, limit + 1, 2**64 - 1)))
    rng = random.Random(146)
    for _ in range(1024):
        cases.append(("c", tuple(rng.uniform(-32768, 32767) for _ in range(3))))
        cases.append(("u", tuple(rng.getrandbits(64) for _ in range(4))))
    lines = [mode + " " + " ".join(map(str, values)) for mode, values in cases]
    valid = []
    for kind, values in cases:
        name = "C2VECTOR3" if kind == "c" else "VARINT_VECTOR4"
        wire = encode_value(name, values)
        valid.append("X9 " + wire.hex() + " " + " ".join(map(str, decode_value(name, wire))))
    invalid = ["c nan 0 0", "c -inf 0 0", "c 0 inf 0", "c -32768.50000000001 0 0",
               "c 0 0 32767.5", "c 1 2 3 4", "u 1 2", "u 1.25 2 3 4"]
    lines.extend(invalid)
    expected = valid + ["X9 reject 0"] * len(invalid)
    for kind, name, value in [("C", "C2VECTOR3", (-32768, 12, 32767)),
                              ("U", "VARINT_VECTOR4", (2**64 - 1,) * 4)]:
        wire = encode_value(name, value)
        for length in range(len(wire)):
            lines.append(kind + " " + wire[:length].hex())
            expected.append("X9 reject")
        lines.append(kind + " " + wire.hex())
        expected.append("X9 " + " ".join(map(str, value)))
    # A tenth byte >1 cannot fit a uint64. Reject it even though the Python
    # reader can represent integers wider than 64 bits.
    lines += ["U " + "80" * 9 + "02000000", "U " + "80" * 10 + "00000000"]
    expected += ["X9 reject"] * 2
    result = subprocess.run([EXE], input=("\n".join(lines) + "\n").encode(), cwd=OUT,
                            env=toolchain(), capture_output=True, timeout=30)
    if result.returncode:
        print(result.stdout[-600:], result.stderr[-600:])
        raise RuntimeError(f"Probe exited {result.returncode & 0xffffffff:#x}")
    results = [line for line in result.stdout.decode("ascii", "replace").splitlines()
               if line.startswith("X9 ")]
    if len(results) != len(expected):
        raise RuntimeError(f"Expected {len(expected)} responses, got {len(results)}")
    for request, want, got in zip(lines, expected, results):
        if got != want:
            raise ValueError(f"{request}: {got} != {want}")
    print(f"MSVC x86: {len(cases)} native encode/decode cases match wfsrv.v2.protocol.codec, "
          f"{len(expected) - len(cases)} boundary/input checks passed")


if __name__ == "__main__":
    compile_probe()
    verify()
