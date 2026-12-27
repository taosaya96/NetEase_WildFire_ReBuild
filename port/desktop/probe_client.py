"""Run only our isolated native client and collect its own diagnostics."""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import time

from build_client import ROOT, BASE, DEPS, LOG, BUILD
BIN=BASE/'game/bin/client/win32'
RES=BASE/'game/res'
EXE=BIN/'bwclient_h.exe'


def index_resources(root, target):
    # SRC: original space.settings, .chunk, .model and .visual references.
    sys.path.insert(0,str(ROOT))
    from port.desktop.scene import load_scene
    from port.desktop.bag.paths import build_paths
    return build_paths(root, target, extra_paths=load_scene(root).resource_paths())


def stage_scene(root, baked=True):
    import hashlib
    sys.path.insert(0,str(ROOT))
    from port.desktop.scene import materials
    # Include the original input version and adapter in the directory key.
    # Each generated overlay is isolated from the stock engine and game.
    stamp=hashlib.sha256()
    for source in sorted(Path(materials.__file__).parent.glob('*.py')):
        stamp.update(source.read_bytes())
    if baked:
        from port.desktop.lighting import apply_lighting
        for source in sorted((ROOT/'port/desktop/lighting').iterdir()):
            if source.is_file() and source.suffix in ('.py','.fx','.fxh'):
                stamp.update(source.read_bytes())
    for bag in sorted((root/'client/res').glob('*.bag')):
        stamp.update(str((bag.name,bag.stat().st_size,bag.stat().st_mtime_ns)).encode())
    folder=BASE/'overlays'/stamp.hexdigest()[:16]
    if not (folder/'x9scene/materials.json').exists():
        materials.build_overlay(root,folder,ose_res=RES,copy_textures=True)
    if baked:
        apply_lighting(folder,RES)
    return folder


def stage_actor(root, base):
    import hashlib
    from port.desktop.actors import build_actor_overlay
    stamp=hashlib.sha256(base.name.encode())
    for source in sorted((ROOT/'port/desktop/actors').glob('*.py')):
        stamp.update(source.read_bytes())
    out=BASE/'overlays'/('model-'+stamp.hexdigest()[:16])
    report=out/'x9actors/actor.json'
    if not report.is_file():
        build_actor_overlay(root,out,ose_res=RES,idle=True)
    return out,json.loads(report.read_text('utf8'))


def stage_scripts(root,engine):
    # Keep the editable game sources and OSE runtime separate. The original
    # common/lib contains vendor packages as well as a different Python stdlib.
    dst=RES/'scripts'
    recovered=BUILD/'recovered/ENTITIES_PY'
    if not (recovered/'client/tw2.py').is_file():
        raise RuntimeError('Run port/recover_scripts.py first')
    entities=root/'research/UNPACK3/entities'
    if not (dst/'common/bw_site.py').is_file():
        shutil.copytree(engine/'scripts/common',dst/'common',dirs_exist_ok=True)
    if not (dst/'entities.xml').is_file():
        shutil.copytree(entities/'defs',dst/'entity_defs',dirs_exist_ok=True)
        shutil.copyfile(entities/'entities.xml',dst/'entities.xml')
    paths={}
    for folder in ('client','common'):
        for parent,dirs,files in os.walk(recovered/folder):
            rel=Path(parent).relative_to(recovered)
            target=dst/rel
            target.mkdir(exist_ok=True,parents=True)
            current={f.name.lower():f for f in os.scandir(target)}
            for name in files:
                if not name.endswith('.py'):continue
                prev=current.get(name.lower())
                src=Path(parent)/name
                if prev and (rel.parts[:2]==('common','lib') and
                    (engine/'scripts'/rel/name).exists()):continue
                relfile=rel/name
                pieces=relfile.with_suffix('').parts[1:]
                if pieces[0]=='lib':pieces=pieces[1:]
                if pieces and pieces[-1]=='__init__':pieces=pieces[:-1]
                key='.'.join(pieces).lower()
                if key:
                    if key in paths:raise ValueError(f'Duplicate X9 module {key}')
                    paths[key]='../../../res/scripts/'+relfile.as_posix()
                if rel.as_posix() in ('common/consts','common/cdata/spheres'):
                    # SRC: const.py and sphere_data.py enumerate entities/*.
                    view=RES/'entities'/rel
                    view.mkdir(exist_ok=True,parents=True)
                    if not (view/name).is_file() or (view/name).read_bytes()!=src.read_bytes():
                        shutil.copy2(src,view/name)
                if prev and (target/name).read_bytes()==src.read_bytes():continue
                shutil.copy2(src,target/name)
    with (BIN/'x9-modules.tsv').open('w',encoding='utf8') as index:
        for k,v in sorted(paths.items()): index.write(f'{k}\t{v}\n')
    shutil.copytree(Path(__file__).with_name('scripts'),dst/'common',
                    dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))


def stage(root):
    sys.path.insert(0, str(root/'viewer-webgpu'))
    from native_resources import package
    from resource_hash import path_hash
    RES.mkdir(parents=True,exist_ok=True)
    # Use the open engine's own shaders for the 14.4.1 rendering pipeline.
    engine=DEPS/'bw-assets/game/res/bigworld'
    if os.getenv('WF_OVERLAY_ONLY')=='1' and (BIN/'x9-modules.tsv').exists():
        shutil.copytree(Path(__file__).with_name('scripts'),RES/'scripts/common',
            dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    else:
        stage_scripts(root,engine)
    for folder in ('shaders','system','materials','helpers'):
        if not (RES/folder).exists():
            shutil.copytree(engine/folder,RES/folder)
    # SRC: 14.4.1 terrain_settings.cpp expects a terrain section even
    # for mesh-only maps. Check the real chunk set before adding metadata.
    sys.path.insert(0,str(ROOT))
    from port.desktop.scene import PRACTICE
    from port.desktop.resource_audit import Assets
    from port.desktop.terrain import practice_settings
    settings=RES/PRACTICE/'space.settings'
    if os.getenv('WF_OVERLAY_ONLY')!='1' or not settings.is_file():
        body=practice_settings(Assets(root),(RES/'system/data/terrain2.xml').read_bytes())
        settings.parent.mkdir(parents=True,exist_ok=True)
        settings.write_bytes(body)
    shutil.copyfile(engine/'texture_details.xml',RES/'texture_details.xml')
    shutil.copy2(ROOT/'port/engine/callbacks.py',RES/'scripts/common/x9_callbacks.py')
    raw=package('system.bag').read(path_hash('resources.xml'))
    assert raw[:4]==b'EN\xa1b'
    # SRC: helper/client_services/clientservicemanager.py. An absent file
    # starts USLogService. The isolated local profile has no remote services.
    (RES/'client_service_config.xml').write_bytes(b'<root/>')
    from configuration import materialize
    materialize(RES,engine,raw)
    if not (RES/'engine_config.xml').exists():
        shutil.copyfile(root/'client/game/tw2.xml',RES/'engine_config.xml')
    (BIN/'paths.xml').write_text('<paths><Path>../../../res</Path></paths>\n')
    from window_profile import stage_window
    profile=stage_window(BIN,RES)
    print('Win32 window:',profile['action'],profile['width'],profile['height'],flush=True)
    dx=DEPS/'sdk/microsoft.dxsdk.d3dx/build/native/release/bin/x86'
    for dll in ('D3DX9_43.dll','D3DCompiler_43.dll'):
        if not (BIN/dll).exists():
            shutil.copyfile(dx/dll,BIN/dll)


def windows(pid):
    user=ct.WinDLL('user32')
    cb=ct.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    result=[]
    @cb
    def visit(handle,_):
        target=wt.DWORD()
        user.GetWindowThreadProcessId(wt.HWND(handle),ct.byref(target))
        if target.value!=pid:return True
        text=ct.create_unicode_buffer(2048)
        user.GetWindowTextW(wt.HWND(handle),text,len(text))
        if text.value: result.append(text.value)
        user.EnumChildWindows(wt.HWND(handle),child,0)
        return True
    @cb
    def child(handle,_):
        text=ct.create_unicode_buffer(2048)
        user.GetWindowTextW(wt.HWND(handle),text,len(text))
        if text.value: result.append(text.value)
        return True
    user.EnumWindows(visit,0)
    return list(dict.fromkeys(result))


def latest_frame(paths):
    samples=[]
    for path in paths:
        try:
            row=json.loads(path.read_text(encoding='utf8'))
            if isinstance(row,dict) and isinstance(row.get('frame'),int):
                samples.append(row)
        except (ValueError,OSError):
            continue
    return max(samples,key=lambda x:x['frame'],default={})


def request_close(process, frame):
    # SRC: client/bw_winmain.cpp::handleCloseRequest. Check the actual
    # process before posting WM_CLOSE to the handle returned by the client.
    if not frame.get('hwnd') or process.poll() is not None:
        return False
    window=wt.HWND(frame['hwnd'])
    owner=wt.DWORD()
    user=ct.WinDLL('user32')
    user.GetWindowThreadProcessId(window,ct.byref(owner))
    return owner.value==process.pid and bool(user.PostMessageW(window,0x0010,0,0))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path)
    parser.add_argument('--seconds',type=float,default=50)
    parser.add_argument('--visible',action='store_true',help='Show the isolated client for manual inspection')
    parser.add_argument('--imports',action='store_true',help='Collect per-script dependency failures before normal startup')
    parser.add_argument('--layout',action='store_true',help='Inspect the real tw2 login panel and its original account form after startup')
    parser.add_argument('--capture',action='store_true',help='Capture the first UI draw in the native D3D9 back buffer')
    parser.add_argument('--scene',action='store_true',help='Inspect local practice space and collision after the login UI')
    parser.add_argument('--actor',action='store_true',help='Inspect the original default offline hero at the first spawn')
    parser.add_argument('--offline',action='store_true',help='Exercise the original DebugManager entry point')
    parser.add_argument('--stock-lighting',action='store_true',help='Compare with stock 14.4.1 dual diffuse shaders')
    parser.add_argument('--staged',action='store_true',help='Reuse staged copies and update only the desktop bindings')
    parser.add_argument('--prepare',action='store_true',help='Stage files without launching a process')
    args=parser.parse_args()
    from restore import find_root
    args.root=find_root(args.root)
    if not 0 < args.seconds <= 7200:
        parser.error('Set a positive time limit of up to 7200 seconds')
    if args.staged:os.environ['WF_OVERLAY_ONLY']='1'
    if args.actor:args.scene=True
    if args.offline and (args.scene or args.layout):
        parser.error('Use only one startup branch for offline, scene and login layout checks')
    if args.scene:
        os.environ['WF_X9_SCENE']='1'
        args.capture=True
    if args.capture:
        os.environ['WF_X9_CAPTURE']=str(LOG/('frame-%d.bmp'%time.time_ns()))
    if args.layout:
        args.imports=True
        os.environ['WF_X9_LAYOUT']='1'
        os.environ['WF_X9_LAYOUT_BMP']=str(LOG/('login-%d.bmp'%time.time_ns()))
    if args.imports:os.environ['WF_X9_IMPORT_REPORT']='1'
    guard=sp.run(['powershell.exe','-NoProfile','-Command',
        'if ((Get-Process wf -ErrorAction SilentlyContinue) -or (Get-Process bwclient_h -ErrorAction SilentlyContinue)) {exit 3}; exit 0'])
    if guard.returncode:raise SystemExit('A client is active or the process guard failed')
    stage(args.root.resolve())
    res_paths=str(RES)
    if args.scene or args.offline:
        overlay=stage_scene(args.root.resolve(),not args.stock_lighting)
        res_paths=str(overlay)+';'+str(RES)
        if args.offline:
            os.environ['WF_X9_OFFLINE']='1'
            (BIN/'x9-offline.json').write_bytes(b'')
        if args.actor:
            model_root,actor=stage_actor(args.root.resolve(),overlay)
            res_paths=str(model_root)+';'+res_paths
            os.environ['WF_X9_ACTOR']=actor['model']
            for slot,weapon in actor['weapons'].items():
                os.environ['WF_X9_'+slot.upper()]=weapon['model']
            for suffix in ('actor','release'):
                (BIN/('x9-'+suffix+'.json')).write_bytes(b'')
        (BIN/'x9-scene.json').write_bytes(b'')
        (BIN/'x9-camera.json').write_bytes(b'')
    start=sp.STARTUPINFO()
    if args.prepare:return 0
    if not args.visible:
        start.dwFlags|=sp.STARTF_USESHOWWINDOW
        start.wShowWindow=0
    LOG.mkdir(parents=True,exist_ok=True)
    result={'exe':EXE.name,'windows':[],'diagnostic':bool(os.getenv('WF_X9_IMPORT_REPORT'))}
    if result['diagnostic']:
        (BIN/'x9-imports.json').write_bytes(b'')
    with (LOG/'startup.log').open('wb') as log:
        frames=[BIN/('x9-frame-%d.json'%i) for i in (0,1)]
        for path in frames:path.write_bytes(b'')
        (BIN/'x9-client.log').write_bytes(b'')
        class Memory(ct.Structure):
            _fields_=[('length',wt.DWORD),('load',wt.DWORD),('total',ct.c_uint64),
                      ('other',ct.c_uint64*6)]
        mem=Memory()
        mem.length=ct.sizeof(mem)
        if not ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(mem)):raise ct.WinError()
        env=dict(os.environ,WF_X9_TRACE='1',WF_X9_RES=str(args.root.resolve()/'client/res'),
                 WF_X9_OS_DESC='Windows 64-Bit' if os.getenv('PROCESSOR_ARCHITEW6432') or
                    sys.maxsize>2**32 else 'Windows 32-Bit',
                 WF_X9_MEMORY_MB=str(mem.total//1048576),
                 WF_X9_AVAILABLE_MEMORY_MB=str(mem.other[0]//1048576),
                 WF_X9_PUBLISHED='0',WF_X9_MULTIPLE_CLIENTS='0')
        search=BUILD/'bag-paths.txt'
        if not search.exists():
            index_resources(args.root.resolve(),search)
        env['WF_X9_PATHS']=str(search)
        env['DISABLE_RPYC']='1'
        if args.visible:env['WF_X9_VISIBLE']='1'
        else:env.pop('WF_X9_VISIBLE',None)
        p=sp.Popen([EXE,'-noConversion','--res',res_paths],cwd=BIN,stdout=log,stderr=log,startupinfo=start,env=env)
        try:
            stop=time.monotonic()+args.seconds
            while time.monotonic()<stop and p.poll() is None:
                for title in windows(p.pid):
                    if title not in result['windows']: result['windows'].append(title)
                if any('Guard trace:' in t or 'Critical Error' in t for t in result['windows']):
                    break
                time.sleep(.2)
            result['close_requested']=request_close(p,latest_frame(frames))
            if result['close_requested']:
                try:p.wait(timeout=14)
                except sp.TimeoutExpired:pass
            result['exit']=p.poll()
        finally:
            result['forced_stop']=p.poll() is None
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=10)
            result['stopped']=p.poll() is not None
    log=(BIN/'x9-client.log').read_text('utf8',errors='replace')
    (LOG/'native.log').write_text(log,encoding='utf8')
    result['mounted']='X9: mounted read-only BAG resources' in log
    result['definitions']='X9: parsed 139 entity definitions' in log
    result['initialized']='X9: tw2.init returned normally' in log
    result['started']='X9: tw2.start returned normally' in log
    result['finalized']='X9: tw2.fini returned normally' in log
    result['runtime']=latest_frame(frames)
    result['runtime'].pop('hwnd',None)
    result['errors']=[line[:300] for line in log.splitlines()
                      if ('Error: ' in line or 'EntityType::init: Could not' in line
                          or line.startswith(('X9: script error','App::initPersonality:', 'App::init (start personality):'))
                          or 'Guard trace:' in line or 'Traceback (most recent call last)' in line)]
    if args.capture:
        target=Path(os.environ['WF_X9_CAPTURE'])
        if target.is_file() and target.stat().st_size>54:
            result['capture']=target.name
        else:
            result['errors'].append('No native frame captured')
    if args.scene:
        if args.actor:
            try:
                actor=json.loads((BIN/'x9-actor.json').read_text('utf8'))
                result['actor']={key:actor.get(key) for key in ('phase','error','position','attached')}
                (LOG/'actor.json').write_text(json.dumps(actor,indent=2),encoding='utf8')
                if actor.get('phase')!='verified':
                    result['errors'].append('The actor was not verified')
                if not args.visible:
                    released=json.loads((BIN/'x9-release.json').read_text('utf8'))
                    result['actor']['released']=released.get('probe_references_released')
                    if not result['actor']['released'] or any(released.get('after_remove',{}).values()):
                        result['errors'].append('Incomplete actor removal')
            except (ValueError,OSError):
                result['errors'].append('Missing actor or release report')
        try:
            scene=json.loads((BIN/'x9-scene.json').read_text('utf8'))
            (LOG/'scene.json').write_text(json.dumps(scene,indent=2),encoding='utf8')
            result['scene']={key:scene.get(key) for key in ('phase','frame','chunks','ray_hits','error')}
            if scene.get('phase')!='sampled' or scene.get('ray_hits')!=3:
                result['errors'].append('Incomplete scene or collision check')
        except (ValueError,OSError):
            result['errors'].append('Missing scene report')
        try:
            view=json.loads((BIN/'x9-camera.json').read_text('utf8'))
            result['camera']=view
            if not args.visible and not all(view.get(k) for k in ('moved','restored','released')):
                result['errors'].append('Incomplete camera movement, reset or space release')
        except (ValueError,OSError):
            result['errors'].append('Missing camera report')
    if result['diagnostic']:
        try:
            modules=json.loads((BIN/'x9-imports.json').read_text(encoding='utf8'))
            result['imports']={'targets':len(modules['targets']),'loaded':len(modules['loaded']),
                               'ok':len(modules['passed']),'failed':len(modules['failed'])}
            if not modules['targets'] or sorted(modules['targets'])!=sorted(modules['passed']):
                result['errors'].append('Incomplete X9 import coverage')
            if args.layout:
                layout=modules.get('layout',{})
                draw=layout.get('draw',{})
                path=Path(os.environ['WF_X9_LAYOUT_BMP'])
                if (draw.get('saved') and path.is_file() and draw.get('images') and
                    draw.get('text') and not draw.get('errors') and not draw.get('missing')
                    and layout.get('origin')=='tw2' and layout.get('visible')):
                    result['layout']=path.name
                else:
                    result['errors'].append('Incomplete login layout inspection')
            (LOG/'imports.json').write_text(json.dumps(modules,indent=2),encoding='utf8')
        except (ValueError,OSError,KeyError):
            result['errors'].append('Incomplete X9 import report')
    # A live window or successful script imports alone cannot certify boot.
    runtime=result['runtime']
    at_login=bool(runtime.get('logon_state') and runtime.get('panel')=='LogonPanel' and runtime.get('visible'))
    if args.offline:
        try:
            record=json.loads((BIN/'x9-offline.json').read_text('utf8'))
            (LOG/'offline.json').write_text(json.dumps(record,indent=2),encoding='utf8')
            result['offline']={key:record.get(key) for key in ('phase','state','error','player','hero_types','in_world')}
        except (ValueError,OSError):
            result['errors'].append('Missing developer mode report')
            record={}
        at_login=bool(record.get('phase')=='entered' and record.get('in_world')
                      and len(record.get('hero_types',[]))>=2)
    draw=runtime.get('submitted',{})
    result['startup_ok']=(all(result[k] for k in ('mounted','definitions','initialized','started','stopped','finalized'))
        and runtime.get('frame',0)>=5 and runtime.get('elapsed',0)>0 and at_login
        and not runtime.get('flush_failed') and draw.get('frames',0)>0 and draw.get('images',0)>0
        and draw.get('text',0)>0 and draw.get('errors')==0 and draw.get('missing')==0
        and not result['errors'] and result['exit']==0 and not result['forced_stop']
        and 'Critical Error' not in result['windows']
        and not result.get('imports',{}).get('failed'))
    (LOG/'startup.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('windows','errors')}))
    for error in result['errors'][-4:]:print(error)
    return 0 if result['startup_ok'] else 1


if __name__=='__main__':
    sys.exit(main())
