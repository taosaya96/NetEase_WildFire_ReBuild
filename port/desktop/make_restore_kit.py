"""Freeze a local loose project as a recipe against the user's original BAGs.

This developer task only reads the original and the reference project. It never
executes any game script. Keep the resulting kit private to the local project.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from bag_keys import _matching_key
from resource_audit import Assets
from project_checks import check

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'port/desktop'
KIT = ROOT / 'WildFire.RestoreKit'
DATA = KIT / 'data'
BIN = 'bin/client/win32/'
FIXED = ['Start.cmd', 'Practice.cmd', 'Start.ps1', 'README.md', 'project.json'] + [
    BIN + n for n in ('bwclient_h.exe', 'D3DCompiler_43.dll', 'D3DX9_43.dll',
                       'voip_h.dll', 'paths.xml', 'x9-modules.tsv', 'preferences.xml')]


def resource_source(assets, path, content):
    parts = path.lower().split('/')
    for i in range(len(parts) - 1, 0, -1):
        name = '/'.join(parts[:i])
        bag = assets.bags.get(name)
        if bag is not None:
            key = _matching_key('/'.join(parts[i:]), bag, assets)
            if key is not None:
                try:
                    if bag.read(key) == content:
                        return [bag.path.relative_to(assets.res).as_posix(), key]
                except ValueError:
                    # A damaged source record cannot supply this particular file.
                    pass
    return []


def put(z, name, data):
    obj = ZipInfo(name)
    obj.compress_type = ZIP_DEFLATED
    z.writestr(obj, data)


def build(root, project):
    DATA.mkdir(parents=True, exist_ok=True)
    stats = check(project)
    summary = json.loads((project / 'project.json').read_text('utf8'))
    if stats['files'] != summary['files'] or summary['mode'] != 'loose':
        raise ValueError((stats, summary))
    print('Checked reference', stats, flush=True)
    assets = Assets(root)
    layout = []
    packages = {}
    unique = set()
    original_bytes = 0
    all_names = sorted(FIXED + [file.relative_to(project).as_posix()
        for file in (project / 'res').rglob('*')
        if file.is_file() and file.suffix.lower() not in {'.pyo', '.pyc', '.anca'}])
    with ZipFile(DATA / 'changes.zip', 'w') as z:
        for index, name in enumerate(all_names, 1):
            data = (project / name).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            source = resource_source(assets, name[4:], data) if name.startswith('res/') else []
            if source:
                packages[source[0]] = (assets.res / source[0]).stat().st_size
                original_bytes += len(data)
            elif digest not in unique:
                unique.add(digest)
                put(z, digest, data)
            layout.append([name, len(data), digest, *source])
            if index % 5000 == 0:
                print(index, name, flush=True)
    stats = {k:v for k,v in stats.items() if k != 'caches'}
    stats.update(total=len(layout), size=sum(x[1] for x in layout),
                 original=sum(len(x) == 5 for x in layout), original_bytes=original_bytes,
                 changes=len(unique), packages=len(packages))
    recipe = dict(format=1, stats=stats, packages=packages, files=layout)
    (DATA / 'layout.json.gz').write_bytes(gzip.compress(json.dumps(
        recipe, ensure_ascii=False, separators=(',', ':')).encode(), mtime=0))
    (DATA / 'inputs.json').write_text(json.dumps(
        dict(stats=stats, packages=packages), ensure_ascii=False, indent=2) + '\n', 'utf8')
    # Only the Bag reader is needed in a new install. Retain the original
    # implementation and its digest/range limits, without the preview server.
    reader = (root / 'viewer-webgpu/native_resources.py').read_text('utf8')
    reader = reader[:reader.index('\n@lru_cache(maxsize=8)\ndef package(')]
    (KIT / 'tools').mkdir(exist_ok=True)
    (KIT / 'tools/native_resources.py').write_bytes(reader.rstrip().encode() + b'\n')
    shutil.copyfile(HERE / 'project_checks.py', KIT / 'tools/project_checks.py')
    print('Recipe:', stats, flush=True)


def sources():
    # Include only the actual tools, never the ignored build directories.
    files = [ROOT / p for p in (
        'WildFire.Client.ps1', 'WildFire.Client.sln', 'port/engine/callbacks.py',
        'port/native_python.py', 'port/recover_scripts.py')]
    files.extend(p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts
                 and p.suffix.lower() not in {'.pyc','.pyo'} and p != Path(__file__).resolve()
                 and p.name != 'test_restore_kit.py')
    # Prior manifests are developer-only. Freeze their verified path names
    # so a first import gets the same resource coverage without WorldEditor.
    paths = set((HERE / 'project_dependencies.txt').read_text('utf8').splitlines())
    for file in (ROOT / 'port/build/desktop/worldeditor/unpack-manifests').glob('*.json'):
        for row in json.loads(file.read_text('utf8'))['records']:
            name = row.get('resource')
            if (name and row['status'] == 'verified-decoded-payload'
                    and Path(name).suffix.lower() not in {'.anca','.o','.pyc','.pyo','.bag',
                                                       '.pdb','.record','.ogg','.avi'}
                    and Path(name).name != '__d__'):
                paths.add(name)
    with ZipFile(DATA / 'sources.zip','w') as z:
        for p in sorted(files):
            data = p.read_bytes()
            if p == HERE / 'project_dependencies.txt':
                data = ('\n'.join(sorted(paths)) + '\n').encode()
            put(z, p.relative_to(ROOT).as_posix(), data)
        for notice in ('LICENSE','THIRD-PARTY-NOTICES'):
            put(z, 'notices/BigWorld-' + notice, (ROOT/'.tmp/bw14'/notice).read_bytes())
    print('Source files',len(files),'path dependencies',len(paths))


def seal():
    protected = sorted(path for name in ('data', 'tools')
                       for path in (KIT / name).rglob('*')
                       if path.is_file() and path.name != 'checksums.json'
                       and '__pycache__' not in path.parts)
    protected.extend((KIT/'Restore.ps1', KIT/'Restore.cmd'))
    entries = [dict(file=path.relative_to(KIT).as_posix(),
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest())
               for path in protected]
    for item in json.loads((DATA/'environment.json').read_bytes()):
        path = KIT / 'packages' / item['file']
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
            raise ValueError(f'Unexpected package: {path}')
    (DATA/'checksums.json').write_bytes((json.dumps(entries, indent=2) + '\n').encode())
    print('Verified dependency hashes and locked', len(entries), 'recipe and tool files')


def archive():
    """Deliver one folder. Check all packaged bytes and exclude local caches."""
    proof = json.loads((DATA / 'verification.json').read_bytes())
    if proof['layout_sha256'] != hashlib.sha256((DATA / 'layout.json.gz').read_bytes()).hexdigest():
        raise ValueError('Publish only after verifying this exact project layout')
    dest = ROOT / 'port/build/delivery'
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / (KIT.name + '.zip')
    staged = target.with_suffix('.zip.part')
    top = ['.gitattributes', 'Restore.cmd', 'Restore.ps1', 'README.md',
           'AGENTS.md', 'AI一句话.txt', 'VERIFICATION.md']
    paths = [KIT / f for f in top] + [DATA/'checksums.json']
    paths += [KIT / row['file'] for row in json.loads((DATA/'checksums.json').read_bytes())]
    paths += [KIT / 'packages' / row['file']
              for row in json.loads((DATA/'environment.json').read_bytes()) if row['role'] != 'git']
    entries = {p.relative_to(ROOT).as_posix(): p for p in paths}
    with ZipFile(staged, 'w') as z:
        for name, path in sorted(entries.items()):
            if not path.resolve().is_relative_to(KIT.resolve()) or path.is_symlink():
                raise ValueError(path)
            put(z, name, path.read_bytes())
    with ZipFile(staged) as z:
        if set(z.namelist()) != set(entries):
            raise ValueError('Archive layout changed')
        for name, path in entries.items():
            if z.read(name) != path.read_bytes():
                raise ValueError(f'Corrupt archive member: {name}')
    staged.replace(target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix('.zip.sha256').write_bytes((digest + '  ' + target.name + '\n').encode())
    print(target.name, 'verified', len(entries), 'files,', target.stat().st_size, 'bytes, SHA-256', digest)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--project', type=Path, default=ROOT / 'WildFire.Project')
    parser.add_argument('--sources-only',action='store_true')
    parser.add_argument('--seal-only', action='store_true',
                        help='Refresh checksums after changing the deployment tools')
    parser.add_argument('--archive', action='store_true',
                        help='Create and verify the portable folder zip in port/build/delivery')
    a=parser.parse_args()
    if a.seal_only:
        seal()
        if a.archive:
            archive()
        raise SystemExit(0)
    if not a.sources_only:
        if not a.root:
            parser.error('--root is required to freeze input names and contents')
        build(a.root.resolve(),a.project.resolve())
    sources()
    seal()
    if a.archive:
        archive()
