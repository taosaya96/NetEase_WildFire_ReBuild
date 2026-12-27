"""Build the project's compile-only CPython host from bwclient's static library."""
from pathlib import Path
import subprocess as sp
import sys

from build_client import ROOT, BASE, SRC, OUT, DEPS, environment
sys.path.insert(0,str(ROOT/'port'))
from native_python import HOST

def build():
    path=BASE/'compiler'
    path.mkdir(exist_ok=True)
    host=path/'host.c'
    host.write_text(HOST,encoding='ascii')
    exe=path/'x9-compile.exe'
    python=SRC/'third_party/python'
    # Avoid a host-specific PATH when building through powershell.exe.
    compiler=DEPS/'vc/Contents/VC/Tools/MSVC/14.16.27023/bin/Hostx64/x86/cl.exe'
    flags=['/nologo','/O2','/MD','/Gy','/DPy_BUILD_CORE','/DPy_NO_ENABLE_SHARED',
           '/DNDEBUG', '/I'+str(python/'Include'), '/I'+str(python/'PC')]
    cmd=[compiler,*flags,host,'/Fe'+str(exe),'/link','/OPT:REF','/INCREMENTAL:NO',
         OUT/'static-libs/python27.lib','advapi32.lib','shell32.lib','user32.lib']
    sp.run(cmd,check=True,cwd=path,env=environment())
    actual=sp.check_output([exe],input=b'\x03\0\0\0a=1',cwd=path).splitlines()
    if len(actual)!=2 or actual[0]!=b'CPython 2.7.7 32-bit' or not actual[1].startswith(b'ok '):
        raise RuntimeError(actual)
    print('Native compiler self-test:',*map(bytes.decode,actual))
    return path

if __name__=='__main__':
    build()

