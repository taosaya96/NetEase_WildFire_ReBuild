"""Build an OSE D3D9 effect with the system DirectX 9 runtime."""
import ctypes as c
import os
import tempfile
import zipfile
from pathlib import Path


def compile_fx(headers, source, destination):
    if os.name != 'nt':
        raise OSError('Requires Windows and a matching DirectX June 2010 runtime')
    # Use the system copy for the calling Python architecture.
    try:
        sdk = c.WinDLL('d3dx9_43.dll', winmode=0x800)
    except OSError as error:
        raise OSError('The system DirectX June 2010 runtime is required for the preview.') from error
    ptr, u32, hr = c.c_void_p, c.c_uint32, c.c_int32
    function = sdk.D3DXCreateEffectCompilerFromFileW
    function.argtypes = [c.c_wchar_p, ptr, ptr, u32, c.POINTER(ptr), c.POINTER(ptr)]
    function.restype = hr

    def call(obj, slot, restype, argtypes=(), *args):
        # d3dx9effect.h ID3DXEffectCompiler, d3dx9core.h ID3DXBuffer.
        table = c.cast(obj, c.POINTER(c.POINTER(ptr))).contents
        method = c.WINFUNCTYPE(restype, ptr, *argtypes)(table[slot])
        return method(obj, *args)

    def content(buf):
        return c.string_at(call(buf, 3, ptr), call(buf, 4, u32))

    def release(buf):
        if buf:
            call(buf, 2, u32)

    def check(result, diagnostic):
        try:
            if result < 0:
                why = content(diagnostic).decode('utf8', 'replace').strip('\0') if diagnostic else ''
                raise ValueError(f'D3DX effect compiler HRESULT {result & 0xffffffff:08x} {why}')
        finally:
            release(diagnostic)

    effect = ptr()
    out = ptr()
    with tempfile.TemporaryDirectory() as workdir:
        work = Path(workdir)
        for name, content_bytes in headers.items():
            if Path(name).name != name or not name.endswith('.fxh'):
                raise ValueError('Unexpected include name')
            (work / name).write_bytes(content_bytes)
        shader = work / 'character.fx'
        shader.write_bytes(b'#define IN_GAME true\n#define BW_DEFERRED_SHADING 0\n' + source)
        try:
            errors = ptr()
            check(function(str(shader), None, None, 0, c.byref(effect), c.byref(errors)), errors)
            errors = ptr()
            # Slot 59 is CompileEffect, following the two literal controls.
            check(call(effect, 59, hr, (u32, ptr, ptr), 0, c.byref(out), c.byref(errors)), errors)
            binary = content(out)
        finally:
            release(out)
            release(effect)
    destination.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(destination, 'w') as archive:
        archive.writestr(zipfile.ZipInfo('effect'), binary, compress_type=zipfile.ZIP_DEFLATED)
    return len(binary)
