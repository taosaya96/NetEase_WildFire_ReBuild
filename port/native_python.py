"""Build BigWorld's embedded CPython 2.7.7 and compile X9 modules without running them.

Run from a Windows checkout after fetching the OSE Python subtree and Zig:
    python port/native_python.py --root D:\\WildFire
    python port/native_python.py --root D:\\WildFire --arch x86
    python port/native_python.py --root D:\\WildFire --all --supplement

The isolated native host has no script runner. It returns compile diagnostics
and bytecode sizes for the original sources and, separately, the sources with
the decompiler's final module-level return removed in memory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess as sp


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "port/build/native"
PY = ROOT / ".tmp/bw14/programming/bigworld/third_party/python"
ZIG = ROOT / ".tmp/wasm-tools/ziglang/zig.exe"
MAX_BYTES = 64 * 1024 * 1024
DEFAULTS = ("client/tw2.py", "client/keys.py", "client/hero.py",
            "client/system/havokmanager.py", "client/guis/xnui.py")
BITS = {"x86_64": 64, "x86": 32}


def output_dir(arch):
    return OUT if arch == "x86_64" else OUT / arch


def compiler_version(arch):
    return f"CPython 2.7.7 {BITS[arch]}-bit"

# SRC: third_party/python/PC/pyconfig.h uses the 64-bit ABI tests only
# under MSVC. Zig's MinGW front-end targets the same Win64 data model.
CONFIG = r"""
#pragma once
#ifdef _WIN64
#define MS_WIN64
#define MS_WINX64
#endif
#include "PC/pyconfig.h"
#undef HAVE_DYNAMIC_LOADING
"""

# SRC: third_party/python/PC/config.c and Python/pythonrun.c. Keep a static
# compiler-only host: no application directory, site, registry or .pyd search.
HOST = r"""
#include "Python.h"
#include "marshal.h"
#include <stdint.h>
#include <fcntl.h>
#include <io.h>

extern void init_ast(void), initgc(void), initerrno(void), init_codecs(void);
extern void init_weakref(void), initthread(void), initsignal(void);
extern void PyMarshal_Init(void), initimp(void), _PyWarnings_Init(void);
struct _inittab _PyImport_Inittab[] = {
    {"_ast", init_ast}, {"gc", initgc}, {"errno", initerrno},
    {"_codecs", init_codecs}, {"_weakref", init_weakref},
    {"thread", initthread}, {"signal", initsignal},
    {"marshal", PyMarshal_Init}, {"imp", initimp},
    {"__main__", NULL}, {"__builtin__", NULL}, {"sys", NULL},
    {"exceptions", NULL}, {"_warnings", _PyWarnings_Init}, {NULL, NULL}
};
char *Py_GetPath(void) { return "X9_NO_IMPORTS"; }
char *Py_GetPrefix(void) { return ""; }
char *Py_GetExecPrefix(void) { return ""; }
char *Py_GetProgramFullPath(void) { return "x9-compile.exe"; }

static void diagnostic(void) {
    PyObject *exc = NULL, *value = NULL, *trace = NULL;
    PyErr_Fetch(&exc, &value, &trace);
    PyErr_NormalizeException(&exc, &value, &trace);
    PyObject *msg = value ? PyObject_Str(value) : NULL;
    const char *s = msg ? PyString_AsString(msg) : NULL;
    fputs("error ", stdout);
    if (s) for (; *s; ++s) putchar((*s < 32 || *s > 126) ? ' ' : *s);
    putchar('\n');
    Py_XDECREF(msg); Py_XDECREF(trace); Py_XDECREF(value); Py_XDECREF(exc);
    PyErr_Clear();
}

/* SRC: CPython 2.7 Python/import.c, write_compiled_module.
 * Write a deterministic pyc with zero mtime, for separate build artifacts.
 * Re-read our own marshal stream without importing or executing the module. */
static int emit_pyc(PyObject *co) {
    PyObject *data = PyMarshal_WriteObjectToString(co, Py_MARSHAL_VERSION);
    if (!data) return 0;
    char *body = PyString_AS_STRING(data);
    Py_ssize_t n = PyString_GET_SIZE(data);
    PyObject *test = PyMarshal_ReadObjectFromString(body, n);
    int valid = test && PyCode_Check(test) &&
                PyObject_RichCompareBool(co, test, Py_EQ) == 1;
    Py_XDECREF(test);
    uint32_t frame[] = {(uint32_t)n + 8, (uint32_t)PyImport_GetMagicNumber(), 0};
    int ok = valid && fwrite(frame, sizeof(frame), 1, stdout) == 1 &&
             fwrite(body, 1, n, stdout) == (size_t)n;
    Py_DECREF(data);
    return ok;
}

int main(int argc, char **argv) {
    int emit = argc == 2 && !strcmp(argv[1], "--pyc");
    if (argc != 1 && !emit) return 6;
    if (emit) _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stdin), _O_BINARY);
    Py_NoSiteFlag = Py_IgnoreEnvironmentFlag = Py_DontWriteBytecodeFlag = 1;
    Py_InitializeEx(0);
    PyObject *paths = PyList_New(0);
    if (!paths || PySys_SetObject("path", paths) < 0) return 2;
    Py_DECREF(paths);
    if (!emit) printf("CPython %s %d-bit\n", PY_VERSION, (int)(8 * sizeof(void *)));
    uint32_t n;
    while (fread(&n, sizeof(n), 1, stdin) == 1) {
        if (n > 64u * 1024u * 1024u) return 3;
        char *source = malloc(n + 1);
        if (!source || fread(source, 1, n, stdin) != n) return 4;
        source[n] = 0;
        if (emit) {
            /* One framed UTF-8 relative filename, NUL and the source bytes. */
            char *sep = memchr(source, 0, n);
            if (!sep || sep == source || memchr(sep + 1, 0, source + n - sep - 1)) return 7;
            PyObject *co = Py_CompileString(sep + 1, source, Py_file_input);
            if (!co || !emit_pyc(co)) {
                fprintf(stderr, "Failed to compile or marshal %s\n", source);
                PyErr_Print();
                return 8;
            }
            Py_DECREF(co);
        } else if (memchr(source, 0, n)) {
            puts("error embedded NUL");
        } else {
            PyObject *co = Py_CompileString(source, "<x9>", Py_file_input);
            if (co) {
                PyCodeObject *code = (PyCodeObject *)co;
                printf("ok %ld %ld\n", (long)PyString_GET_SIZE(code->co_code),
                       (long)PyTuple_GET_SIZE(code->co_names));
                Py_DECREF(co);
            } else {
                diagnostic();
            }
        }
        free(source);
    }
    Py_Finalize();
    return ferror(stdin) ? 5 : 0;
}
"""


def build(zig, arch="x86_64"):
    # SRC: the OSE CMake list includes Python/bwhooks.c and its allocator.
    if not (PY / "Include/Python.h").is_file():
        raise FileNotFoundError("Add programming/bigworld/third_party/python to the "
                                "OSE sparse checkout before building")
    manifest = (PY / "cmake/libpython/CMakeLists.txt").read_text()
    core = manifest.split("set(LIBPYTHON_SOURCES", 1)[1].split(")", 1)[0]
    files = re.findall(r"\$\{SRC_DIR\}/([\w/.-]+\.c)", core)
    files = [f for f in files if not f.startswith("Modules/") or
             Path(f).stem in ("_codecsmodule", "errnomodule", "gcmodule",
                              "signalmodule", "_weakref")]
    files += ["Modules/threadmodule.c", "Python/thread.c"]
    if "Python/bwhooks.c" not in files or "Python/compile.c" not in files:
        raise RuntimeError("Unexpected OSE Python source manifest")
    out = output_dir(arch)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PY / "LICENSE", out / "LICENSE.Python")
    shutil.copyfile(ROOT / ".tmp/bw14/LICENSE", out / "LICENSE.BigWorld")
    (out / "pyconfig.h").write_text(CONFIG)
    (out / "host.c").write_text(HOST)
    # Use the upstream overrides instead of non-reproducible __DATE__/__TIME__.
    (out / "buildinfo.c").write_text(
        '#define DATE "BigWorld OSE"\n#define TIME "2.7.7"\n#include "Modules/getbuildinfo.c"\n')
    src = Path(os.path.relpath(PY, out)).as_posix()
    env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(OUT / "cache"),
               ZIG_LOCAL_CACHE_DIR=str(out / "local"))
    arch_flag = "-DWIN64" if arch == "x86_64" else "-D_USE_32BIT_TIME_T"
    cmd = [str(zig), "cc", "-target", f"{arch}-windows-gnu", "-std=gnu99", "-O1",
           "-fno-strict-aliasing", "-fms-extensions", "-DPy_BUILD_CORE",
           "-DPy_NO_ENABLE_SHARED", "-DNDEBUG", "-DWIN32", arch_flag,
           "-I.", "-I" + src, "-I" + src + "/Include", "-I" + src + "/PC",
           "host.c", "buildinfo.c", *(src + "/" + name for name in files),
           "-ladvapi32", "-luser32", "-lshell32", "-o", "x9-compile.exe"]
    print(f"Building {compiler_version(arch)} with {len(files) + 1} OSE source files", flush=True)
    with (out / "build.log").open("wb") as log:
        result = sp.run(cmd, cwd=out, env=env, stdout=log, stderr=sp.STDOUT)
    if result.returncode:
        raise RuntimeError(f"Zig returned {result.returncode}, see {out / 'build.log'}")


def compile_batch(sources, arch="x86_64"):
    out = output_dir(arch)
    if arch == "x86" and os.environ.get("WF_DESKTOP_COMPILER"):
        out = Path(os.environ["WF_DESKTOP_COMPILER"])
    records = bytearray()
    for source in sources:
        if len(source) > MAX_BYTES:
            raise ValueError("source exceeds compiler frame limit")
        records.extend(struct.pack("<I", len(source)))
        records.extend(source)
    raw = sp.check_output([out / "x9-compile.exe"], input=records, cwd=out, timeout=120)
    version, *results = raw.decode("ascii").splitlines()
    if version != compiler_version(arch) or len(results) != len(sources):
        raise ValueError("native compiler output mismatch")
    return results


def normalized_source(raw):
    return re.sub(rb"(?m)^return[ \t]*\r?\n?\s*\Z", b"", raw)


def inspect(paths, base, arch="x86_64"):
    results = []
    for start in range(0, len(paths), 32):
        batch = paths[start:start + 32]
        records, sources = [], []
        for path in batch:
            raw = path.read_bytes()
            normalized = normalized_source(raw)
            records.append({"path": path.relative_to(base).as_posix(),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                            "removed_final_return": raw != normalized})
            sources.extend((raw, normalized))
        compiled = iter(compile_batch(sources, arch))
        for row in records:
            row["raw"] = next(compiled)
            row["normalized"] = next(compiled)
            results.append(row)
    return results


def candidate_source(source):
    """Separate recovery experiment on syntax failures. Never edit originals."""
    changes = []
    # Only an unindented final return before a train of decompiler comments.
    updated = re.sub(rb"(?m)^return[ \t]*\r?\n(?=(?:#[^\n]*\n)*#[^\n]*\n?\Z)", b"\n", source)
    if updated != source:
        changes.append("return_before_comments")
    # Uncompyle6 emitted some control characters and backslashes literally
    # inside quoted text. Keep this experiment out of the baseline statistics.
    for before, after, reason in [
        (b"\x00", rb"\x00", "nul"),
        (rb"u'\'", rb"u'\\'", "unicode_backslash"),
        (b"u'\r'", rb"u'\r'", "unicode_cr"),
    ]:
        if before in updated:
            updated = updated.replace(before, after)
            changes.append(reason)
    updated, count = re.subn(rb"(\bu'[^'\r\n]*)\n'", rb"\1\\n'", updated)
    if count:
        changes.append("unicode_newline")
    return updated, changes


def supplement(base, rows, arch="x86_64"):
    """Read only the fixed 2.7 module header. Do not deserialize or execute .o."""
    # SRC: third_party/python/Python/marshal.c::w_object, TYPE_CODE/TYPE_STRING.
    header = struct.Struct("<ciiiici")
    objects = base.parent / "UNPACK3/entities"
    details = []
    for row in rows:
        item = {"path": row["path"], "normalized": row["normalized"]}
        original = (objects / row["path"]).with_suffix(".o")
        if original.is_file() and original.stat().st_size >= header.size:
            with original.open("rb") as file:
                tag, args, locals_, stack, flags, code, n = header.unpack(file.read(header.size))
            if (tag == b"c" and code == b"s" and min(args, locals_, stack, flags, n) >= 0
                    and n <= original.stat().st_size - header.size):
                item["original_module_code_bytes"] = n
                if row["normalized"].startswith("ok "):
                    item["same_length"] = n == int(row["normalized"].split()[1])
        if row["normalized"].startswith("error "):
            raw = (base / row["path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                raise ValueError(f"source changed during scan: {row['path']}")
            candidate, changes = candidate_source(normalized_source(raw))
            if changes:
                item["changes"] = changes
                item["candidate"] = compile_batch([candidate], arch)[0]
                item["candidate_sha256"] = hashlib.sha256(candidate).hexdigest()
            elif b"# ===== b'<module>'" in raw[:300]:
                item["issue"] = "disassembly_listing"
        details.append(item)
    summary = {
        "total": len(details),
        "valid_module_headers": sum("original_module_code_bytes" in d for d in details),
        "normalized_same_length": sum(bool(d.get("same_length")) for d in details),
        "additional_candidates_compiled": sum(
            d.get("candidate", "").startswith("ok ") for d in details),
        "disassembly_listings": sum(d.get("issue") == "disassembly_listing" for d in details),
    }
    report = json.dumps(dict(summary, files=details), indent=2)
    (output_dir(arch) / "supplement.json").write_text(report, encoding="utf8")
    print(json.dumps(summary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    parser.add_argument("--zig", type=Path, default=ZIG)
    parser.add_argument("--arch", choices=BITS, default="x86_64")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--supplement", action="store_true",
                        help="compare .o header lengths and try separate literal repairs")
    args = parser.parse_args()
    root = args.root or next((p for p in (ROOT, *ROOT.parents)
                              if (p / "research/ENTITIES_PY/client/tw2.py").is_file()), None)
    if not root:
        parser.error("provide --root pointing to the WildFire project")
    if not args.no_build:
        build(args.zig.resolve(), args.arch)
    checks = compile_batch([b"print 'python 2'\n", b"return\n", b"raise Exception()\n"], args.arch)
    if [x.split()[0] for x in checks] != ["ok", "error", "ok"]:
        raise RuntimeError(f"compiler self-test failed: {checks!r}")
    base = root / "research/ENTITIES_PY"
    paths = sorted(base.rglob("*.py")) if args.all else [base / p for p in DEFAULTS]
    if not paths:
        raise ValueError("no source files")
    rows = inspect(paths, base, args.arch)
    report = {"compiler": compiler_version(args.arch), "total": len(rows),
              "raw_ok": sum(r["raw"].startswith("ok ") for r in rows),
              "normalized_ok": sum(r["normalized"].startswith("ok ") for r in rows),
              "executed_game_scripts": 0}
    name = "all.json" if args.all else "probe.json"
    (output_dir(args.arch) / name).write_text(
        json.dumps(dict(report, files=rows), indent=2), encoding="utf8")
    print(json.dumps(report))
    for row in rows:
        if row["path"] in DEFAULTS:
            print(row["path"], row["raw"], "=>", row["normalized"])
    if args.supplement:
        supplement(base, rows, args.arch)
    if any(not r["normalized"].startswith("ok ") for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
