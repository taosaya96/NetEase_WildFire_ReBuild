"""Build or verify an editable copy of the supplied Python 2 client.

    python -B port/recover_scripts.py --root <full-project>
    python -B port/recover_scripts.py --root <full-project> --verify

Build the compiler first with native_python.py. Recovery uses xdis 6.1.7 and
uncompyle6 3.9.3 for static data only. The .o reader is restricted to explicitly
named, already-unpacked Python modules. No game imports, eval or script runner.
"""
import argparse
import ast
from collections import Counter
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct

if __package__:
    from . import native_python as native
else:
    import native_python as native


OUTPUT = native.ROOT / "port/build/recovered"
GROUP_INFO = "client/guis/city/group/groupinfodlg.py"
GROUP_MAIN = "client/guis/city/group/groupmaindlg.py"
DEBUGGER = "common/lib/ptvsd/_vendored/pydevd/pydevd_plugins/jinja2_debug.py"
SPELLING = "client/helper/spellmapping.py"
BONUSES = "common/common_data/random_bonus_data.py"
STRINGPREP = "common/lib/stringprep.py"
PTVSD = {"common/lib/ptvsd/" + name + ".py" for name in ("tracing", "log", "wrapper")}
UNICODE = {"common/lib/encodings/idna.py", "common/lib/ctypes/test/test_parameters.py",
           "common/lib/ctypes/test/test_unicode.py"}
LISTINGS = {GROUP_INFO, GROUP_MAIN, DEBUGGER}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(value, reason):
    if not value:
        raise ValueError(reason)


def code_tree(module):
    yield module
    for value in module.co_consts:
        if hasattr(value, "co_consts"):
            yield from code_tree(value)


def read_constants(data):
    # SRC: research/UNPACK3/entities, CPython 2.7 marshal magic 62211.
    # Only use xdis's portable metadata representation. No native code objects.
    from xdis.unmarshal import load_code
    require(data[:1] == b"c" and data[17:18] == b"s", "expected plain CPython 2 module")
    stream = io.BytesIO(data)
    module = load_code(stream, 62211, bytes_for_s=True, code_objects={})
    require(stream.tell() == len(data) and module.co_name == "<module>", "invalid module boundary")
    return module


def unicode_source(path, text, module):
    # xdis 6.1.7's UnicodeForPython3.__repr__ drops the first two characters
    # of non-ASCII text. str(value) retains the original literal.
    from xdis.cross_types import UnicodeForPython3
    values = [v for c in code_tree(module) for v in c.co_consts if isinstance(v, UnicodeForPython3)]
    if path == SPELLING:
        # All non-ASCII entries are distinct, single-character dictionary keys.
        # CPython puts each key in co_consts on first use, in source order.
        keys = [str(v) for v in values if not str(v).isascii()]
        count = text.count(r"u'\u':")
        require(count == len(keys) == len(set(keys)) and all(len(x) == 1 for x in keys),
                "spelling key order is ambiguous")
        it = iter(keys)
        result = re.sub(r"u'\\u':", lambda _: "u" + ascii(next(it)) + ":", text)
        return result.replace(", u'\\u", ",\n        u'\\u"), f"co_consts: {count} Unicode keys"
    if path in PTVSD:
        # The decompiler renders a duplicate 'b' prefix under unicode_literals,
        # including physical CR/LF inside quoted strings. Replace only actual
        # constant values, longest first to avoid matching a subliteral.
        for value in sorted({str(v) for v in values}, key=lambda v: (-len(v), v)):
            text = text.replace("bu'" + value + "'", "u" + ascii(value))
        require(not re.search(r"""\bbu['"]""", text), "unmatched ptvsd literal")
        return text, "co_consts: Unicode values under unicode_literals"
    replacements = {}
    for v in values:
        if not str(v).isascii():
            require(replacements.setdefault(repr(v), str(v)) == str(v), "ambiguous Unicode literal")
    for old, new in replacements.items():
        text = text.replace(old, "u" + ascii(new))
    return text, "co_consts: unambiguous Unicode values"


def stringprep_source(text, module, evidence):
    # SRC: bundled BigWorld CPython 2.7.7 Lib/stringprep.py, Unicode 3.2.
    # Only replace generated tables with a matching set of keys and constants.
    ref = (native.PY / "Lib/stringprep.py").read_bytes()
    evidence["stdlib_sha256"] = digest(ref)
    reference = ref.decode("utf8")
    tables = {node.targets[0].id: node.value for node in ast.parse(reference).body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    b1 = ast.literal_eval(tables["b1_set"].args[0].left)
    require(list(module.co_consts[3:3 + len(b1)]) == b1, "b1 table does not match module constants")
    b3 = ast.literal_eval(tables["b3_exceptions"])
    original = re.search(r"(?ms)^b3_exceptions = \{.*?\}", text).group()
    keys = [int(k) for k in re.findall(r"(\d+):\s*u'", original)]
    require(keys == list(b3), "b3 key sequence differs")
    literals = {str(v) for v in module.co_consts if hasattr(v, "value")}
    require(set(b3.values()) == literals, "b3 Unicode values differ")
    for key in ("b1_set", "b3_exceptions"):
        pattern = rf"(?ms)^{key} = .*?(?=\n(?:\n|def ))"
        replacement = re.search(pattern, reference).group()
        text, count = re.subn(pattern, lambda _: replacement, text)
        require(count == 1, "missing stringprep table " + key)
    return text


def instructions(listing, code):
    """Pair supplied symbolic offsets with the intact two-byte argument fields.

    Some large object listings show only the low byte of an argument and
    truncate long string previews. Never take literal values from previews.
    """
    position = 0
    pattern = re.compile(r"^[ \t]*(\d+)\s+([A-Z_0-9+]+)(?:[ \t]+(\d+))?", re.M)
    for match in pattern.finditer(listing):
        offset, name, n = match.groups()
        require(int(offset) == position, f"noncontiguous listing at {offset}")
        position += 1
        if n is not None:
            arg = struct.unpack_from("<H", code.co_code, position)[0]
            require(int(n) in (arg, arg & 255), f"argument mismatch at {offset}")
            position += 2
        else:
            arg = None
        yield name, arg
    require(position == len(code.co_code), "incomplete symbolic listing")


def bonus_source(text, module, evidence):
    # SRC: common/common_data/random_bonus_data.py, literal construction up
    # to STORE_NAME data. Only dictionary, tuple and constant forms occur.
    stack = []
    tail = []
    rows = None
    for op, arg in instructions(text, module):
        if rows is not None:
            tail.append((op, arg))
        elif op == "BUILD_MAP":
            stack.append({})
        elif op == "LOAD_CONST":
            value = module.co_consts[arg]
            require(type(value) in (str, bytes, int), "unexpected bonus data type")
            stack.append(value)
        elif op == "BUILD_TUPLE":
            require(0 < arg <= len(stack), "invalid bonus tuple")
            value = tuple(stack[-arg:])
            del stack[-arg:]
            stack.append(value)
        elif op == "STORE_MAP":
            key, value = stack.pop(), stack.pop()
            require(isinstance(stack[-1], dict) and key not in stack[-1], "duplicate bonus key")
            stack[-1][key] = value
        elif op == "STORE_NAME" and module.co_names[arg] == "data":
            require(len(stack) == 1 and isinstance(stack[0], dict), "invalid bonus table")
            rows = stack.pop()
        else:
            raise ValueError(f"unexpected data instruction {op}")
    # SRC: same listing, offsets 816292..816369, include the original
    # conversion call and metadata instead of inventing an alternative format.
    names = "LOAD_CONST LOAD_CONST IMPORT_NAME IMPORT_FROM STORE_NAME POP_TOP LOAD_NAME LOAD_NAME " \
            "LOAD_CONST LOAD_NAME LOAD_ATTR LOAD_CONST CALL_FUNCTION LOAD_CONST BINARY_SUBSCR " \
            "LOAD_CONST LOAD_CONST LOAD_CONST LOAD_CONST CALL_FUNCTION STORE_NAME LOAD_CONST " \
            "LOAD_CONST LOAD_CONST BUILD_LIST STORE_NAME LOAD_CONST RETURN_VALUE"
    require([op for op, n in tail] == names.split(), "unexpected bonus footer")
    operands = [module.co_consts[n] if op == "LOAD_CONST" else module.co_names[n]
                if op in ("IMPORT_NAME", "IMPORT_FROM", "STORE_NAME", "LOAD_NAME", "LOAD_ATTR") else n
                for op, n in tail]
    require(operands[:21] == [-1, ("convert_to_const",), "utils", "convert_to_const",
            "convert_to_const", None, "convert_to_const", "data", "name", "__name__", "split",
            ".", 1, -1, None, "ktype", "var", "vtype", "dict", 769, "data"]
            and operands[24:] == [3, "INMD5S", None, None], "unexpected bonus footer operands")
    evidence["bonus_rows"] = len(rows)
    return ("# SRC: common/common_data/random_bonus_data.py listing and .o constants\n"
            "data = {\n" + "".join(f"    {k!r}: {v!r},\n" for k, v in rows.items()) +
            "}\nfrom utils import convert_to_const\n"
            "data = convert_to_const(data, name=__name__.split('.')[-1], ktype='var', vtype='dict')\n"
            f"INMD5S = {operands[21:24]!r}\n")


def listing_source(path, text, module):
    """Regenerate source from the supplied named disassembly, never run it."""
    from xdis.opcodes.opcode_27 import opmap
    from uncompyle6.main import decompile
    from uncompyle6.semantics.pysource import SourceWalkerError
    blocks = re.split(r"(?m)^[ \t]*# ===== ", text)[1:]
    for c, block in zip(code_tree(module), blocks, strict=True):
        require(block.startswith(repr(c.co_name.encode())), "mismatched listing block")
        symbolic = bytearray()
        for op, arg in instructions(block, c):
            symbolic.append(opmap[op.replace("+", "_")])
            if arg is not None:
                symbolic.extend(struct.pack("<H", arg))
        c.co_code = bytes(symbolic)
    out, diagnostics = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(diagnostics), contextlib.redirect_stderr(diagnostics):
            decompile(module, (2, 7), out=out, code_objects={})
    except SourceWalkerError as error:
        if "Deparsing stopped due to parse error" not in str(error):
            raise
    result = out.getvalue()
    marker = "Parse error at or near " + chr(96) + "LOAD_FAST' instruction at offset 0\n"
    if path == DEBUGGER:
        # SRC: jinja2_debug.py::_find_render_function_frame, offsets 0..118.
        require(result.count(marker) == 1, "unexpected debugger recovery gap")
        result = result.replace("def _find_render_function_frame" + marker, """def _find_render_function_frame(frame):
    old_frame = frame
    try:
        while not ('self' in frame.f_locals and
                   frame.f_locals['self'].__class__.__name__ == 'Template' and
                   frame.f_code.co_name == 'render'):
            frame = frame.f_back
            if frame is None:
                return old_frame
        return frame
    except:
        return old_frame
""")
    else:
        # SRC: groupinfodlg.py and groupmaindlg.py two-argument sorting
        # lambdas. Both branches return immediately at offsets 18 and 37.
        variable = "leader_uuid" if path == GROUP_INFO else "puuid"
        expected = 1 if path == GROUP_INFO else 2
        comparators = [c for c in code_tree(module) if c.co_name == "<lambda>" and c.co_argcount == 2]
        require(len(comparators) == expected == result.count("cmp=(" + marker), "unexpected sort gap")
        for c in comparators:
            require(c.co_consts == (None, 1, -1, 0) and c.co_varnames == ("l", "r")
                    and variable in c.co_names + c.co_freevars and "uuid" in c.co_names,
                    "member comparator no longer matches")
        result = result.replace("cmp=(" + marker,
                                f"cmp=(lambda l, r: 1 if r.uuid == {variable} else -1 if l.uuid == {variable} else 0")
    require("Parse error" not in result and "code section failed" not in result, "unresolved decompiler error")
    result = re.sub(r"(?m)^# Decompiled from: .*\n", "", result)
    return native.normalized_source(result.encode("utf8"))


def repair(path, source, objects, row):
    changes = row["changes"]
    if path not in LISTINGS | PTVSD | UNICODE | {STRINGPREP, BONUSES, SPELLING}:
        recovered, fixes = native.candidate_source(source)
        changes.extend(fixes)
        return recovered
    obj = (objects / path).with_suffix(".o")
    raw = obj.read_bytes()
    module = read_constants(raw)
    row["object"] = obj.relative_to(objects).as_posix()
    row["object_sha256"] = digest(raw)
    row["original_module_code_bytes"] = len(module.co_code)
    text = source.decode("utf8")
    if path == BONUSES:
        changes.append("symbolic data listing + co_consts")
        return bonus_source(text, module, row).encode("utf8")
    if path in LISTINGS:
        changes.append("named listing + co_consts + source-level control flow reconstruction")
        return listing_source(path, text, module)
    if path == STRINGPREP:
        text = stringprep_source(text, module, row)
        changes.append("BigWorld CPython 2.7.7 Lib/stringprep.py tables with matching constants")
    else:
        text, change = unicode_source(path, text, module)
        changes.append(change)
    recovered, fixes = native.candidate_source(text.encode("utf8"))
    changes.extend(fixes)
    return recovered


def repair_exports(data, obj, row):
    """Restore literal exports, not the decompiler's numeric pool indices."""
    raw = obj.read_bytes()
    module = read_constants(raw)
    # SRC: client/helper/coroutine/coroutineimpl.o, first nine constant
    # loads, BUILD_LIST 9 and STORE_NAME __all__ in the original X9 listing.
    prefix = b"".join(struct.pack("<BH", 130, i) for i in range(9))
    prefix += bytes([105, 9, 0, 93, 0, 0])
    exports = module.co_consts[:9]
    require(module.co_code.startswith(prefix) and module.co_names[0] == "__all__"
            and all(isinstance(x, str) and x.isidentifier() for x in exports),
            "unexpected coroutine export table")
    match = re.search(rb"(?ms)^__all__\s*=\s*(\[.*?\])", data)
    require(match and ast.literal_eval(match.group(1).decode()) == list(range(9)),
            "unexpected decompiler export list")
    row["object"] = row["path"][:-3] + ".o"
    row["object_sha256"] = digest(raw)
    row["changes"].append("restored __all__ names using X9 co_consts")
    return data[:match.start(1)] + repr(list(exports)).encode() + data[match.end(1):]


def inventory(path):
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*.py"))


def check_batch(rows, directory, arch):
    """Re-read the editable tree for verification. Never compile just the inputs."""
    for start in range(0, len(rows), 64):
        batch = rows[start:start + 64]
        contents = [(directory / row["path"]).read_bytes() for row in batch]
        for row, data, result in zip(batch, contents, native.compile_batch(contents, arch), strict=True):
            require(row["sha256"] == digest(data), f"edited file: {row['path']}")
            if "compiled" in row:
                require(row["compiled"] == result, f"compiler result changed: {row['path']}")
            row["compiled"] = result
            if result.startswith("ok ") and "original_module_code_bytes" in row:
                row["same_module_length"] = int(result.split()[1]) == row["original_module_code_bytes"]


def recover(source, objects, paths, destination, arch):
    import xdis
    import uncompyle6
    if __package__:
        from .desktop.literals import repair_lists
        from .desktop.settings_recovery import recover_settings
    else:
        from desktop.literals import repair_lists
        from desktop.settings_recovery import recover_settings
    rows = []
    manifest = destination.parent / "manifest.json"
    previous = {r["path"]: r for r in json.loads(manifest.read_text("utf8"))["files"]} if manifest.is_file() else {}
    for start in range(0, len(paths), 64):
        batch = paths[start:start + 64]
        raw = [(source / path).read_bytes() for path in batch]
        normalized = [native.normalized_source(data) for data in raw]
        results = native.compile_batch(normalized, arch)
        for path, original, data, result in zip(batch, raw, normalized, results, strict=True):
            row = {"path": path, "source_sha256": digest(original), "baseline": result,
                   "changes": ["final_module_return"] if data != original else []}
            if not result.startswith("ok "):
                data = repair(path, data, objects, row)
            obj = (objects / path).with_suffix(".o")
            if path == "client/helper/coroutine/coroutineimpl.py":
                data = repair_exports(data, obj, row)
            data = repair_lists(data, obj, row, read_constants)
            data = recover_settings(path, data, obj, row, read_constants)
            if obj.is_file() and "original_module_code_bytes" not in row:
                # SRC: native_python.supplement, fixed CPython 2.7 module header.
                with obj.open("rb") as f:
                    header = f.read(22)
                if len(header) == 22 and header[:1] == b"c" and header[17:18] == b"s":
                    row["original_module_code_bytes"] = struct.unpack_from("<I", header, 18)[0]
            row["sha256"] = digest(data)
            target = destination / path
            if target.exists():
                old = target.read_bytes()
                if old != data:
                    prior = previous.get(path, {})
                    require(digest(old) == prior.get("sha256") and
                            row["source_sha256"] == prior.get("source_sha256"),
                            f"Refusing to overwrite edits in {path}. Use --output for a fresh tree.")
                    target.write_bytes(data)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    out.write(data)
            rows.append(row)
    return {"tools": {"xdis": xdis.__version__, "uncompyle6": uncompyle6.__version__},
            "files": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_PROJECT_ROOT"))
    parser.add_argument("--arch", choices=native.BITS, default="x86_64")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Directory containing ENTITIES_PY and manifest.json")
    parser.add_argument("--verify", action="store_true", help="Check inputs and generated hashes, then compile without writes")
    args = parser.parse_args()
    root = args.root or next((p for p in (native.ROOT, *native.ROOT.parents)
                              if (p / "research/ENTITIES_PY/client/tw2.py").is_file()), None)
    if root is None:
        parser.error("pass --root pointing to the complete WildFire project")
    source = (root / "research/ENTITIES_PY").resolve()
    objects = root / "research/UNPACK3/entities"
    destination = (args.output / "ENTITIES_PY").resolve()
    manifest = args.output / "manifest.json"
    require(not destination.is_relative_to(source) and not source.is_relative_to(destination),
            "output must be separate from the original source")
    require((source / "client/tw2.py").is_file(), f"missing original client in {source}")
    paths = inventory(source)
    if args.verify:
        report = json.loads(manifest.read_text("utf8"))
        require([row["path"] for row in report["files"]] == paths, "source inventory changed")
        for row in report["files"]:
            path = row["path"]
            require(digest((source / path).read_bytes()) == row["source_sha256"], f"input changed: {path}")
            if "object_sha256" in row:
                require(digest((objects / path).with_suffix(".o").read_bytes()) == row["object_sha256"],
                        f"object changed: {path}")
            if "stdlib_sha256" in row:
                require(digest((native.PY / "Lib/stringprep.py").read_bytes()) == row["stdlib_sha256"],
                        "stdlib reference changed")
    else:
        report = recover(source, objects, paths, destination, args.arch)
    require(inventory(destination) == paths, "generated and source paths differ")
    rows = report["files"]
    check_batch(rows, destination, args.arch)
    summary = {
        "compiler": native.compiler_version(args.arch),
        "total": len(rows),
        "trees": dict(Counter(row["path"].split("/")[0] for row in rows)),
        "normalized_ok": sum(row["baseline"].startswith("ok ") for row in rows),
        "compiled_ok": sum(row["compiled"].startswith("ok ") for row in rows),
        "additional_recoveries": sum(not row["baseline"].startswith("ok ") and
                                     row["compiled"].startswith("ok ") for row in rows),
        "same_module_length": sum(row.get("same_module_length", False) for row in rows),
        "executed_game_scripts": 0,
    }
    if not args.verify:
        report.update(summary)
        report["scope"] = "Static recovery only. Compilation and matching lengths do not establish runtime equivalence."
        manifest.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf8"))
    print(json.dumps(summary))
    for row in rows:
        if not row["baseline"].startswith("ok "):
            print(row["path"], row["compiled"], row["changes"])
    if summary["compiled_ok"] != len(rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
