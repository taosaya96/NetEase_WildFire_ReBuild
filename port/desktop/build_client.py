"""Native Win32 BigWorld client build, independent of the Web experiment."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys

if __package__:
    from .build_paths import ROOT, BUILD, BASE
else:
    from build_paths import ROOT, BUILD, BASE

DEPS=ROOT/'.tmp'
SRC=BASE/'programming/bigworld'
OUT=BASE/'win32'
LOG=BASE/'logs'

def environment():
    vc=DEPS/'vc/Contents/VC/Tools/MSVC/14.16.27023'
    sdk=DEPS/'sdk/microsoft.windows.sdk.cpp/c'
    libs=DEPS/'sdk/microsoft.windows.sdk.cpp.x86/c'
    dx=DEPS/'sdk/microsoft.dxsdk.d3dx/build/native'
    inc=sdk/'Include/10.0.19041.0'
    env=dict(os.environ)
    for variable, dirs in {
        'PATH':[vc/'bin/Hostx64/x86',vc/'bin/Hostx64/x64',sdk/'bin/10.0.19041.0/x64',
                DEPS/'cmake-tools/cmake/data/bin',DEPS/'cmake-tools/bin'],
        'INCLUDE':[vc/'include',vc/'atlmfc/include',inc/'ucrt',inc/'shared',inc/'um',inc/'winrt',dx/'include'],
        'LIB':[vc/'lib/x86',vc/'atlmfc/lib/x86',libs/'ucrt/x86',libs/'um/x86',dx/'release/lib/x86']
    }.items():
        for d in dirs:
            if not d.exists(): raise FileNotFoundError(str(d))
        env[variable]=';'.join(map(str,dirs))+(';' + os.environ['PATH'] if variable=='PATH' else '')
    env['VSLANG']='1033'
    env['_CL_']='/D_WINSOCK_DEPRECATED_NO_WARNINGS /D_CRT_SECURE_NO_WARNINGS /WX- /FS /bigobj'
    env['CC']=env['CXX']='cl.exe'
    env['DXSDK_DIR']=str(dx)+'\\'
    return env

def prepare():
    origin=DEPS/'bw14/programming/bigworld'
    if not SRC.exists():
        shutil.copytree(origin,SRC)
        shutil.copyfile(DEPS/'bw14/LICENSE',BASE/'LICENSE.BigWorld')
    # Current Windows SDK dxguid.lib lacks the D3DX9 legacy state-manager IID.
    # Instantiate the declarations from the Microsoft D3DX headers.
    cmake=SRC/'client/CMakeLists.txt'
    if 'x9_dx_guids' not in cmake.read_text():
        (SRC/'client/x9_dx_guids.cpp').write_text('#define INITGUID\n#include <d3dx9.h>\n')
        with cmake.open('a') as out:
            out.write('\nadd_library(x9_dx_guids STATIC x9_dx_guids.cpp)\ntarget_link_libraries(bwclient x9_dx_guids)\n')
    from adapt_engine import adapt
    adapt(SRC)
    LOG.mkdir(parents=True,exist_ok=True)
    OUT.mkdir(exist_ok=True)

def run(name, args, cwd=None):
    dest=LOG/(name+'.log')
    with dest.open('wb') as out:
        p=sp.run(args,env=environment(),cwd=cwd or OUT,stdout=out,stderr=sp.STDOUT)
    log=dest.read_bytes().decode('utf8','replace')
    errors=[l for l in log.splitlines() if 'error ' in l.lower() or 'error:' in l.lower()]
    print('\n'.join(errors[:9] or log.splitlines()[-6:]))
    if p.returncode:sys.exit(p.returncode)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--configure',action='store_true')
    parser.add_argument('--target',default='bwclient')
    parser.add_argument('--jobs',default='6')
    args=parser.parse_args()
    prepare()
    if args.configure or not (OUT/'build.ninja').exists():
        run('configure',[str(DEPS/'cmake-tools/cmake/data/bin/cmake.exe'),'-G','Ninja','-S',str(SRC),'-B',str(OUT),
            '-DBW_CMAKE_TARGET=client','-DBW_UNIT_TESTS_ENABLED=OFF','-DMSVC14=ON',
            '-DBUILTIN_MULTIBYTECODEC=ON',
            '-DCMAKE_BUILD_TYPE=Hybrid','-DCMAKE_EXPORT_COMPILE_COMMANDS=ON'])
    run('build',[str(DEPS/'cmake-tools/bin/ninja.exe'),'-j',args.jobs,'-k','12',args.target])

if __name__=='__main__':
    main()
