"""Reconstruct the local Win32 X9 development project without starting a game."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess as sp
import sys

from build_client import BUILD, DEPS, ROOT
import compiler
from script_build import build_scripts
from probe_client import stage, index_resources, EXE, BIN

HERE=Path(__file__).resolve().parent
PYTHON=[sys.executable,'-X','utf8','-B']
REQUIRES={'uncompyle6':'3.9.3', 'xdis':'6.1.7'}


def find_root(root=None):
    options=[root,os.environ.get('WF_PROJECT_ROOT'),ROOT,*ROOT.parents]
    for p in filter(None,options):
        p=Path(p).resolve()
        if all((p/f).exists() for f in (
                'research/ENTITIES_PY/client/tw2.py','research/UNPACK3/entities/defs',
                'client/res/entities.bag','client/game/tw2.xml','viewer-webgpu/native_resources.py')):
            return p
        if root:
            break
    raise FileNotFoundError('Use --root with the full WildFire project including client and research')


def run(script,*args,env=None):
    print('Running',script.name,*args,flush=True)
    sp.run([*PYTHON,script,*args],cwd=ROOT,check=True,env=env)


def setup_python(fetch):
    path=DEPS/'x9dev'
    if path.is_dir():
        sys.path.insert(0,str(path))
    def version(name):
        try:return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:return None
    if any(version(k)!=v for k,v in REQUIRES.items()):
        if not fetch:raise RuntimeError('The Python tools are missing or mismatched. Use restore.py --fetch.')
        sp.run([*PYTHON,'-m','pip','install','--disable-pip-version-check','--target',path,
                *(f'{k}=={v}' for k,v in REQUIRES.items())],check=True)
    env=dict(os.environ)
    if path.is_dir():
        env['PYTHONPATH']=os.pathsep.join(filter(None,[str(path),env.get('PYTHONPATH')]))
    return env


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path)
    parser.add_argument('--fetch',action='store_true',help='Acquire missing pinned dependencies')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--build',action='store_true',help='Build the editable script tree, recovering it only on first use')
    mode.add_argument('--verify',action='store_true',help='Verify existing script source hashes without regenerating')
    parser.add_argument('--configure',action='store_true',help='Regenerate the native build files')
    parser.add_argument('--jobs',default='6')
    args=parser.parse_args()
    root=find_root(args.root)
    print('Using client inputs under',root,flush=True)
    for name in ['checkout_engine.py','fetch_tools.py']:
        run(HERE/name,*([] if args.fetch else ['--check']))
    recovered=BUILD/'recovered'
    recover=not args.build or not (recovered/'manifest.json').is_file()
    env=setup_python(args.fetch) if recover else None
    run(HERE/'build_client.py',*(['--configure'] if args.configure or not args.build else []),'--jobs',args.jobs)
    host=compiler.build()
    if recover:
        env['WF_DESKTOP_COMPILER']=str(host)
        run(ROOT/'port/recover_scripts.py','--root',root,'--arch','x86','--output',recovered,
            *(['--verify'] if args.verify else []),env=env)
    scripts=build_scripts(recovered,host,BUILD/'entities-py27.zip')
    print('CPython 2.7 bytecode:',json.dumps(scripts),flush=True)
    index=index_resources(root,BUILD/'bag-paths.txt')
    if index['skipped_mismatches']:
        raise ValueError(f"Invalid entity index entries: {index['skipped_mismatches'][:5]}")
    print('Indexed BAG paths:',index['files'],flush=True)
    os.environ.pop('WF_OVERLAY_ONLY',None)
    stage(root)
    print('Win32 build:',EXE)
    print('Editable X9 modules:',len((BIN/'x9-modules.tsv').read_text(encoding='utf8').splitlines()))
    print('Run probe_client.py separately to check runtime compatibility.')

if __name__=='__main__':
    main()

