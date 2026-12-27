"""Recreate the verified loose project locally. Run using Restore.ps1."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import uuid
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parent
KIT = TOOLS.parent
DATA = KIT / 'data'
BIN = 'bin/client/win32/'
CRT = ('msvcp140.dll','vcruntime140.dll')
sys.path.insert(0,str(TOOLS))
from project_checks import check
from native_resources import Bag
import rebuild


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, obj):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.part')
    with tmp.open('x', encoding='utf8') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write('\n')
    tmp.replace(path)


def setup(opts, private):
    packages = {}
    for item in json.loads((DATA / 'environment.json').read_bytes()):
        raw = opts['packages'].get(item['file'])
        if raw:
            path = Path(raw)
            if file_hash(path) != item['sha256']:
                raise ValueError(f'Changed environment package: {path}')
            packages.setdefault(item['role'], []).append(path)
    with ZipFile(packages['reader'][0]) as z:
        z.extractall(private / 'modules')
    sys.path.insert(0,str(private / 'modules'))
    import lzokay
    if sys.version_info[:3] != (3,13,14) or not callable(lzokay.decompress):
        raise RuntimeError('Unexpected Python environment')
    crt = private / 'crt'
    crt.mkdir()
    with ZipFile(packages['crt'][0]) as z:
        for name in CRT:
            path = 'Contents/VC/Redist/MSVC/14.16.27012/x86/Microsoft.VC141.CRT/' + name
            (crt / name).write_bytes(z.read(path))
    print('[3/5] Python',sys.version.split()[0], ' | lzokay 2.1.0 | VC141 CRT x86 OK', flush=True)
    return rebuild.prepare(opts, private, DATA, packages) if opts['dev'] else None


def recipe():
    data = json.loads(gzip.decompress((DATA / 'layout.json.gz').read_bytes()))
    inputs = json.loads((DATA / 'inputs.json').read_bytes())
    if data['format'] != 1 or any(data[k] != inputs[k] for k in ('stats','packages')):
        raise ValueError('Inconsistent deployment manifests')
    names = set()
    for path, size, digest, *src in data['files']:
        if ('\\' in path or ':' in path or path.casefold() in names or
            any(p in ('','.','..') or p.endswith((' ','.')) for p in path.split('/'))):
            raise ValueError(f'Invalid or duplicate file name: {path}')
        names.add(path.casefold())
        if src and (len(src) != 2 or src[0] not in data['packages']):
            raise ValueError(f'Invalid record: {path}')
    if len(names) != data['stats']['total']:
        raise ValueError('Incomplete file list')
    return data


def archives(opts, plan):
    res = Path(opts['res']).resolve(strict=True)
    bags = {}
    for name in plan['packages']:
        path = (res / name).resolve(strict=True)
        path.relative_to(res)
        bags[name] = Bag(path)
    for name, _, _, *source in plan['files']:
        if source and source[1] not in bags[source[0]].entries:
            raise ValueError(f'Missing original entry {source[0]} -> {name}')
    return bags


def copy_once(path, data, scratch):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = scratch / (uuid.uuid4().hex + '.part')
    with tmp.open('xb') as f:
        f.write(data)
    tmp.rename(path)


def materialize(target, plan, bags, resumed):
    target.mkdir(exist_ok=resumed)
    # Interrupted writes are never counted as resources on resume.
    scratch = target.parent / (target.name + '-writes')
    if scratch.is_junction() or scratch.is_symlink():
        raise ValueError(f'Unsafe pending directory: {scratch}')
    scratch.mkdir(exist_ok=True)
    skipped = 0
    with ZipFile(DATA / 'changes.zip') as changes:
        for i,(name, size, digest, *src) in enumerate(plan['files'], 1):
            out = target / name
            if resumed:
                out.resolve().relative_to(target)
                if out.exists():
                    if out.stat().st_size != size or file_hash(out) != digest:
                        raise ValueError(f'Incomplete output contains edits: {out}. Use a new -Output.')
                    skipped += 1
                    continue
            try:
                content = bags[src[0]].read(src[1]) if src else changes.read(digest)
            except Exception as e:
                raise ValueError(f'Failed to read {src or "changes.zip"} for {name}: {e}') from e
            if len(content) != size or sha(content) != digest:
                raise ValueError(f'Original version differs: {src or "changes.zip"} -> {name}. '
                                 'Use the matching original files. No output was replaced.')
            copy_once(out, content, scratch)
            if i % 5000 == 0:
                print(f'  {i}/{len(plan["files"])}    {name}', flush=True)
    if not any(scratch.iterdir()):
        scratch.rmdir()
    (target / 'logs').mkdir(exist_ok=True)
    return skipped


def check_tree(project, plan, private, build_hashes, strict=True):
    print('[4/5] 校验工程布局、模块表和所有文件的 SHA-256', flush=True)
    actual = check(project)
    errors = []
    mismatch = 0
    for name, size, digest, *src in plan['files']:
        path = project / name
        if name in build_hashes:
            digest = build_hashes[name]
        if not path.is_file() or file_hash(path) != digest:
            if name == BIN+'preferences.xml' and not strict and path.is_file():
                print('保留本地窗口设置', flush=True)
                continue
            mismatch += 1
            if len(errors) < 15:
                errors.append(name)
    for name in CRT:
        path = project / BIN / name
        if path.exists() and file_hash(path) != file_hash(private / 'crt' / name):
            errors.append(name)
        if strict and not path.is_file():
            errors.append(name)
    if mismatch or errors:
        raise ValueError(f'{mismatch} project files missing or changed. No edits overwritten. '
                         f'First differences: {errors}. Choose a new -Output to restore separately.')
    stats = plan['stats']
    for k in ('files','modules','bags','hkx','wap','trees'):
        if actual[k] != stats[k]:
            raise ValueError(f'{k}: expected {stats[k]}, got {actual[k]}')
    print('VERIFIED', json.dumps(actual), flush=True)
    return actual


def smoke(opts, project, result, report):
    if opts['no_launch'] or opts['verify']:
        print('[5/5] 仅校验文件，未启动客户端。', flush=True)
        return
    print('[5/5] 依次验证登录画面、练习场与角色预览', flush=True)
    for mode in ('login','practice'):
        args = [str(Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),
                '-NoProfile','-ExecutionPolicy','Bypass','-File',str(project/'Start.ps1'),
                '-Check','-Seconds',str(opts['seconds'])]
        if mode == 'practice':
            args += ['-Practice']
        code = subprocess.call(args, cwd=project)
        if code:
            raise RuntimeError(f'{mode} failed (exit={code}). See {project / BIN / "x9-client.log"}')
        info = json.loads((project / 'logs' / (mode+'.json')).read_text('utf-8-sig'))
        result[mode] = info
        if not info['passed'] or info['mountedBag'] or not info['loose']:
            raise RuntimeError(f'{mode}: invalid runtime report')
        write_json(report, result)


def run(opts, private, result, report):
    work = Path(opts['work']).resolve()
    output = Path(opts['output']).resolve()
    result['output'] = str(output)
    result['from_source'] = opts['dev']
    result['offline'] = opts['offline']
    plan = recipe()
    prepared = setup(opts, private)
    bags = {} if opts['verify'] else archives(opts, plan)
    if opts['prepare']:
        result['status'] = 'prepared'
        print('PREPARE_ONLY OK', flush=True)
        return
    slot = sha(str(output).casefold().encode())[:12]
    native_receipt = work / ('native-' + slot + '.json')
    if output.exists():
        # An existing project is never refreshed in place. Check hashes
        # before running any code, including when resuming a failed check.
        mode = output / 'source-build.json'
        hashes = json.loads(mode.read_bytes()) if mode.is_file() else {}
        if mode.is_file():
            if set(hashes) != {BIN+'bwclient_h.exe',BIN+'voip_h.dll'}:
                raise ValueError('Unexpected native build manifest')
            if not opts['verify'] and not opts['no_launch']:
                if not native_receipt.is_file() or hashes != json.loads(native_receipt.read_bytes()):
                    raise ValueError('No matching native build record in -Work. Use -VerifyOnly for a moved project.')
            result['from_source'] = True
        result['reused'] = True
        result['static'] = check_tree(output, plan, private, hashes, False)
    else:
        if opts['verify']:
            raise FileNotFoundError(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        stage = output.parent / ('.wf-' + slot)
        state = work / ('staging-' + slot + '.json')
        identity = {'output':str(output), 'kit':file_hash(DATA / 'layout.json.gz'),
                    'stage':str(stage),'source':opts['dev']}
        resumed = stage.exists()
        if resumed:
            if not state.is_file() or json.loads(state.read_bytes()) != identity or stage.is_junction() or stage.is_symlink():
                raise FileExistsError(f'Staging already exists. Choose a new -Output: {stage}')
        else:
            write_json(state, identity)
        result['stage'] = str(stage)
        write_json(report, result)
        hashes = {}
        if opts['dev']:
            if not resumed:
                result['build'] = rebuild.build(opts, prepared, stage, plan, DATA)
            # Native linker output varies with the build path. Compare it
            # with this run's own build, never trust the pending output.
            for name in ('bwclient_h.exe', 'voip_h.dll'):
                hashes[BIN+name] = file_hash(prepared[0] / 'port/build/desktop/game' / BIN / name)
            write_json(stage / 'source-build.json',hashes)
        else:
            result['reused_files'] = materialize(stage, plan, bags, resumed)
        for name in CRT:
            path = stage / BIN / name
            if not path.exists():
                copy_once(path, (private / 'crt' / name).read_bytes(), stage.parent)
        result['static'] = check_tree(stage, plan, private, hashes)
        if hashes:
            write_json(native_receipt, hashes)
        stage.rename(output)
        result.pop('stage')
        state.unlink()
        print('工程已生成', output, flush=True)
    result['verified_project_files'] = plan['stats']['total']
    result['original_records'] = plan['stats']['original']
    result['status'] = 'files_verified'
    write_json(report, result)
    smoke(opts, output, result, report)
    if 'practice' in result:
        result['status'] = 'verified_and_launched'
    print('DONE', result['status'], output, flush=True)


def main():
    options = Path(sys.argv[1]).resolve()
    opts = json.loads(options.read_text('utf-8-sig'))
    work = Path(opts['work'])
    report = work / 'reports' / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6] + '.json')
    report.parent.mkdir(exist_ok=True)
    result = {'status':'starting'}
    start = time.monotonic()
    try:
        run(opts, options.parent, result, report)
        return 0
    except Exception as exc:
        result.update(status='failed',error=str(exc))
        traceback.print_exc()
        return 1
    finally:
        result['elapsed_seconds'] = round(time.monotonic()-start,1)
        write_json(report, result)
        print('报告', report, flush=True)


if __name__=='__main__':
    raise SystemExit(main())
