"""Recover constant pool indices printed as list/set items by uncompyle6 3.9.3.

Only use ordinary local client scripts and the corresponding CPython 2 object
metadata. This module does not execute the application or write recovered files.
"""
from collections import defaultdict
import hashlib
import io
import math
import re
import struct
import tokenize


# SRC: uncompyle6/scanner.py::bound_collection_from_tokens returns early for
# count < 5. Short sequences such as [0, 1] are real values in many modules.
_ITEM = rb"(?:[0-9]+|[A-Za-z_][A-Za-z_0-9]*)"
_ITEMS = rb"\s*(?:" + _ITEM + rb"\s*,\s*){4,}" + _ITEM + rb"\s*,?\s*"
_COLLECTION = re.compile(rb"\[" + _ITEMS + rb"\]|\{" + _ITEMS + rb"\}")
# SRC: helper/coroutine/coroutineimpl.o -> BUILD_LIST 9; and
# system/havokmanager.o::AnimationManager.__init__ +485 -> five LOAD_CONST
# operands 12..16 followed by BUILD_SET 5 (74 05 00 in the X9 opcode table).
_BUILD = {b"[": (105, "lists"), b"{": (116, "sets")}
_BUILD_OPS = {opcode for opcode, _ in _BUILD.values()}
# SRC: common/cdcontroller.o::CdController.initAll loads cdTime from local 3
# and False from global 2. Require the variable name at each original slot.
_CONST, _FAST, _GLOBAL = 130, 98, 110
_EXCLUDED = re.compile(
    r"crypto|cipher|encrypt|decrypt|keyczar|security|passwd|password|certif|anti.?cheat|"
    r"blacklist|whitelist|wf_plugin|antihack|integrity|resourcecheck|"
    r"(^|[/_])(auth\w*|account|login|logon|ssl|socket\w*|rsa|md5|sha\d*|hmac|hashlib|secrets)"
    r"([/._]|$)", re.I)


def candidates(data, path):
    if _EXCLUDED.search(path):
        return []
    results = []
    for match in _COLLECTION.finditer(data):
        # SRC: guis/cursor.o::UICursor.init_path_map has 36 entries but 33
        # distinct constants. Reused operands may repeat or point backwards.
        fields = re.findall(_ITEM, match[0])
        numbers = [n for n in fields if n.isdigit()]
        if not numbers or len(fields) > 65535 or any(len(n) > 5 for n in numbers):
            continue
        if max(map(int, numbers)) < 65536:
            operands = tuple(int(n) if n.isdigit() else n.decode("ascii") for n in fields)
            results.append((match.start(), match.end(), operands))
    return results


def _scopes(data, hits):
    """Map opening brackets to named code objects, excluding comments/strings."""
    lines = data.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    wanted = {start for start, _, _ in hits}
    result = {}
    stack = [()]
    pending = None
    for token in tokenize.generate_tokens(io.StringIO(data.decode("utf-8")).readline):
        if token.type == tokenize.NAME:
            if token.string in ("def", "class"):
                pending = ""
            elif pending == "":
                pending = token.string
        elif token.type == tokenize.INDENT:
            stack.append(stack[-1] + ((pending,) if pending else ()))
            pending = None
        elif token.type == tokenize.DEDENT:
            stack.pop()
        elif token.type == tokenize.OP and token.string in ("[", "{"):
            line, col = token.start
            start = offsets[line - 1] + len(token.line[:col].encode("utf-8"))
            if start in wanted:
                result[start] = (stack[-1], line)
                if len(result) == len(wanted):
                    break
    return result


def _walk(module, scope=()):
    yield scope, module
    for value in module.co_consts:
        if hasattr(value, "co_code"):
            yield from _walk(value, scope + (value.co_name,))


def _collections(code):
    # SRC: UNPACK3/entities/client/helper/coroutine/coroutineimpl.o starts
    # with nine LOAD_CONST (130) then BUILD_LIST (105) then STORE_NAME (93).
    # X9 keeps Python 2.7's three-byte argument layout. Check every high byte
    # and walk instruction boundaries to exclude bytes inside other operands.
    # Walk each code object once, even in tables with hundreds of lists. A
    # constructor consumes the final N direct loads. Any other opcode breaks
    # the run. A mixed list is accepted only with every local/global resolved.
    raw = code.co_code
    pools = {_FAST: getattr(code, "co_varnames", ()), _GLOBAL: getattr(code, "co_names", ())}
    offset = consecutive = 0
    while offset + 3 <= len(raw):
        op = raw[offset]
        if op in (_CONST, _FAST, _GLOBAL):
            consecutive += 1
        else:
            if op in _BUILD_OPS and consecutive >= 5:
                count = struct.unpack_from("<H", raw, offset + 1)[0]
                if 5 <= count <= consecutive:
                    start = offset - 3 * count
                    operands = []
                    for load, i in struct.iter_unpack("<BH", raw[start:offset]):
                        if load == _CONST:
                            if i >= len(code.co_consts):
                                break
                            operands.append(i)
                        elif i < len(pools[load]):
                            operands.append(pools[load][i])
                        else:
                            break
                    else:
                        yield op, tuple(operands), start
            consecutive = 0
        offset += 3 if op >= 90 else 1


def _literal(value, unicode_literals):
    # xdis exposes Python 2 byte strings as str when decodable. Its Unicode
    # wrapper's repr loses characters, so quote str(wrapper) explicitly.
    from xdis.cross_types import UnicodeForPython3, LongTypeForPython3
    if isinstance(value, UnicodeForPython3):
        return "u" + ascii(str(value))
    if isinstance(value, LongTypeForPython3):
        return str(int(value)) + "L"
    if type(value) is str:
        return repr(value.encode("utf-8")) if unicode_literals or not value.isascii() else repr(value)
    if value is None or type(value) in (bytes, int, bool):
        return repr(value)
    if type(value) is float and math.isfinite(value):
        return repr(value)
    if type(value) is complex and math.isfinite(value.real) and math.isfinite(value.imag):
        return repr(value)
    if type(value) is tuple:
        parts = [_literal(v, unicode_literals) for v in value]
        return "(" + ", ".join(parts) + ("," if len(parts) == 1 else "") + ")"
    raise ValueError(f"Unsupported collection constant {type(value).__name__}")


def repair_lists(data, obj, row, read_constants):
    """Recover lists and sets through the existing recover_scripts entry point."""
    hits = candidates(data, row["path"])
    if not hits:
        return data
    scoped = _scopes(data, hits)
    grouped = defaultdict(list)
    for start, end, operands in hits:
        if start in scoped:
            scope, line = scoped[start]
            build, kind = _BUILD[data[start:start + 1]]
            grouped[scope, build, operands].append((start, end, line, kind))
    if not grouped:
        return data
    raw = obj.read_bytes()
    module = read_constants(raw)
    wanted = {key[0] for key in grouped}
    evidence_by_key = defaultdict(list)
    for scope, code in _walk(module):
        if scope not in wanted:
            continue
        offsets = defaultdict(list)
        for build, operands, start in _collections(code):
            key = scope, build, operands
            if key in grouped:
                offsets[key].append(start)
        for key, positions in offsets.items():
            evidence_by_key[key].append((code, positions))
    edits = []
    for key, occurrences in grouped.items():
        scope, _, operands = key
        matches = evidence_by_key[key]
        if len(matches) != 1 or len(matches[0][1]) != len(occurrences):
            continue  # do not guess between two methods or unrelated lists
        code, offsets = matches[0]
        indexes = [i for i in operands if isinstance(i, int)]
        values = [code.co_consts[i] for i in indexes]
        if all(type(v) is int and v == i for i, v in zip(indexes, values)):
            continue
        # SRC: Python 2.7 Include/code.h CO_FUTURE_UNICODE_LITERALS.
        rendered = [_literal(v, bool(code.co_flags & 0x20000)) for v in values]
        for (start, end, line, kind), offset in zip(occurrences, offsets):
            it = iter(rendered)
            replacement = re.sub(rb"\b[0-9]+\b", lambda _: next(it).encode("ascii"), data[start:end])
            evidence = {"scope": ".".join(scope) or "<module>", "line": line,
                        "offset": offset, "first": indexes[0], "count": len(operands)}
            if len(indexes) != len(operands):
                evidence["operands"] = list(operands)
                evidence["loads"] = list(struct.iter_unpack(
                    "<BH", code.co_code[offset:offset + len(operands) * 3]))
            elif indexes != list(range(indexes[0], indexes[0] + len(indexes))):
                evidence["indexes"] = indexes
            edits.append((start, end, replacement, evidence, kind))
    if not edits:
        return data
    row["object"] = row["path"][:-3] + ".o"
    row["object_sha256"] = hashlib.sha256(raw).hexdigest()
    row["original_module_code_bytes"] = len(module.co_code)
    edits.sort()
    for _, kind in _BUILD.values():
        records = [edit[3] for edit in edits if edit[4] == kind]
        if records:
            row["literal_" + kind] = records
            row["changes"].append(f"restored {len(records)} constant {kind} using X9 co_code and co_consts")
    for start, end, replacement, _, _ in reversed(edits):
        data = data[:start] + replacement + data[end:]
    return data
