"""Recover the missing final else in the X9 settings reader, in memory."""
import hashlib
import re
import struct


PATH = "client/system/appsetting.py"
_NAME = "get_setting_file_value"
_FUNCTION = re.compile(
    rb"(?m)^def get_setting_file_value\(setting\):\r?\n(?:^[ \t]+[^\n]*(?:\n|\Z))+")
# SRC: research/ENTITIES_PY/client/system/appsetting.py:276-296, LF and no
# trailing newline. Scope the edit to the known decompilation of this function.
_SOURCE = "bfc977ee135aeb77c5909f64f9d1c30a66a6fb18714d8134b6d5a58158050307"
_OBJECT = "886b5d85059e06afee38e6a7d117ec79b7d9fcdfaca9918716fd26db94d72448"
_CODE = "6b8e26ed1d5bc10fb1d5bf21e8bdacf39121c8d07c57cff74c23ced28551c5e5"
_BEFORE = (b"    value = Obj.get(setting._key, -1.0)\n"
           b"    value = setting.validate(value)\n"
           b"    return value")
_AFTER = (b"    else:\n"
          b"        value = Obj.get(setting._key, -1.0)\n"
          b"        value = setting.validate(value)\n"
          b"    return value")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _verify(module):
    """Check the two exits from the resolution branch against original X9 opcodes."""
    functions = [c for c in module.co_consts if getattr(c, "co_name", None) == _NAME]
    if len(functions) != 1:
        raise ValueError("Expected a single module-level settings reader")
    func = functions[0]
    code = func.co_code
    # SRC: UNPACK3/entities/client/system/appsetting.o. The nested decision
    # stores local 4 then jumps to 288 for either screen-map outcome. Only
    # the false branch at 160 enters the generic getter at 252.
    if (_digest(code) != _CODE or func.co_varnames[4] != "value" or func.co_consts[1] != "solution"
            or struct.unpack_from("<BH", code, 96) != (147, 288)
            or struct.unpack_from("<BH", code, 127) != (121, 288 - 130)
            or struct.unpack_from("<BH", code, 160) != (99, 252)
            or code[288:] != b"\x62\x04\x00\x3d"):
        raise ValueError("Unexpected X9 settings control flow")


def recover_settings(path, body, obj=None, row=None, read_constants=None):
    """Return recovered bytes. Pass obj and read_constants for live .o checks.

    Without metadata the exact source fingerprint still gates the edit. Other
    paths are untouched. A new decompilation must be reviewed before patching.
    """
    if str(path).replace("\\", "/") != PATH:
        return body
    hits = list(_FUNCTION.finditer(body))
    if len(hits) != 1:
        raise ValueError("Missing or ambiguous settings reader")
    match = hits[0]
    original = match[0].rstrip(b"\r\n")
    block = original.replace(b"\r\n", b"\n")
    if block.endswith(_AFTER) and _digest(block[:-len(_AFTER)] + _BEFORE) == _SOURCE:
        return body
    if not block.endswith(_BEFORE) or _digest(block) != _SOURCE:
        raise ValueError("Unexpected get_setting_file_value source")
    if (obj is None) != (read_constants is None):
        raise ValueError("Pass both the .o file and its metadata reader")
    if obj is not None:
        raw = obj.read_bytes()
        if _digest(raw) != _OBJECT:
            raise ValueError("Unexpected appsetting.o revision")
        module = read_constants(raw)
        _verify(module)
        if row is not None:
            row.update(object=PATH[:-3] + ".o", object_sha256=_OBJECT,
                       original_module_code_bytes=len(module.co_code))
    if row is not None:
        row["settings_branch"] = {"function": _NAME, "code_sha256": _CODE,
                                  "jumps": [[96, 288], [127, 288], [160, 252]],
                                  "object_verified": obj is not None}
        row.setdefault("changes", []).append("restored settings reader final else from X9 control flow")
    fixed = block[:-len(_BEFORE)] + _AFTER
    if b"\r\n" in original:
        fixed = fixed.replace(b"\n", b"\r\n")
    return body[:match.start()] + fixed + body[match.start() + len(original):]
