"""Optional Win32 source build with a private interpreter and locked toolchain."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile


def run(script, *args, root, env, attempts=1):
    cmd = [sys.executable, '-X', 'utf8', '-B', str(script), *map(str, args)]
    for attempt in range(1, attempts + 1):
        print('[build]', Path(script).name, *args, flush=True)
        code = subprocess.call(cmd, cwd=root, env=env)
        if not code:
            return
        if attempt == attempts:
            raise RuntimeError(f'{script} failed (exit {code}). See {root}/port/build/desktop/logs')


def prepare(opts, private, data, packages):
    work = Path(opts['work'])
    home = Path(sys.executable).parent
    root = work / 'source'
    tools = root / 'port/desktop'
    dest = root / '.tmp'
    cache = Path(opts['cache']).resolve() if opts['cache'] else None
    offline = opts['offline']
    env = {n:v for n,v in os.environ.items() if not n.upper().startswith(('WF_', 'PYTHON', 'PIP_'))}
    env.update(PYTHONHOME=str(home), PYTHONPATH=str(private / 'modules'), PYTHONNOUSERSITE='1',
               PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1', GIT_TERMINAL_PROMPT='0',
               PIP_CONFIG_FILE=os.devnull)
    if opts['git']:
        git = Path(opts['git']).parent
    else:
        with ZipFile(packages['git'][0]) as z:
            z.extractall(private / 'git')
        git = private / 'git/cmd'
    env['PATH'] = os.pathsep.join([str(git), str(private / 'crt'), env['PATH']])
    for path in packages['dev']:
        with ZipFile(path) as z:
            z.extractall(private / 'modules')
    run('-c', 'import xdis, uncompyle6, lzokay, pip; print("Python packages",xdis.__version__,uncompyle6.__version__)',
        root=work, env=env)
    root.mkdir(exist_ok=True)
    if root.is_junction() or root.is_symlink():
        raise ValueError(f'Use a dedicated local work folder: {root}')
    with ZipFile(data / 'sources.zip') as src:
        for item in src.namelist():
            path = root / item
            path.resolve().relative_to(root.resolve())
            raw = src.read(item)
            if path.exists():
                if path.read_bytes() != raw:
                    raise ValueError(f'Source file already edited. Keep it and specify a new -Work: {path}')
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as out:
                out.write(raw)
    dest.mkdir(exist_ok=True)
    engine = tools / 'checkout_engine.py'
    if offline and any((dest / name).is_dir() for name in ('bw14', 'bw-assets')):
        # Never hydrate a partial checkout over the network in offline mode.
        run('-c', 'from port.desktop.checkout_engine import PROJECTS, DEFAULT, verify; '
            '[verify(DEFAULT / p.name, p) for p in PROJECTS if (DEFAULT / p.name).exists()]',
            root=root, env=env)
    if cache and (cache / 'bw14/.git').exists() and (cache / 'bw-assets/.git').exists():
        run(engine, '--from-local', cache, root=root, env=env)
    else:
        run(engine, *(['--check'] if offline else []), root=root, env=env, attempts=1 if offline else 2)
    # Use an external cache read-only. Even an incomplete cache may save
    # downloads. fetch_tools separately validates every finished tool tree.
    if cache and cache != dest.resolve():
        lock = json.loads((tools / 'tools.lock.json').read_bytes())
        for group in lock['groups']:
            target = dest / group['target']
            if target.exists():
                continue
            if group['target'] == 'cmake-tools' and (cache / group['target']).is_dir():
                shutil.copytree(cache / group['target'], target)
                continue
            for entry in group['archives']:
                path = dest / entry['file']
                src = cache / entry['file']
                if not path.exists() and src.is_file():
                    with src.open('rb') as f:
                        if hashlib.file_digest(f, 'sha256').hexdigest() != entry['sha256']:
                            print('Skipping unverified cache file', src, flush=True)
                            continue
                    path.parent.mkdir(exist_ok=True, parents=True)
                    shutil.copyfile(src, path)
    run(tools / 'fetch_tools.py', *(['--offline'] if offline else []),
        root=root, env=env, attempts=1 if offline else 2)
    return root, env


def canonicalize(game, plan, data):
    """Match the byte format of the known Windows checkout and stock cache.

    Only allow a newline conversion if the RESULT has the exact reference
    digest. No inferred edits to sources, assets, or application logic.
    """
    fixed = cached = 0
    with ZipFile(data / 'changes.zip') as z:
        for name, size, digest, *src in plan['files']:
            if not name.startswith('res/') or src:
                continue
            path = game / name
            if name.endswith('.fxo') and not path.name.startswith('wf_x9_'):
                if not path.exists():
                    content = z.read(digest)
                    if hashlib.sha256(content).hexdigest() != digest:
                        raise ValueError(f'Invalid stock shader cache {name}')
                    path.parent.mkdir(exist_ok=True, parents=True)
                    with path.open('xb') as f:
                        f.write(content)
                    cached += 1
                continue
            if not path.is_file() or path.stat().st_size >= size:
                continue
            body = path.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
            if len(body) == size and hashlib.sha256(body).hexdigest() == digest:
                path.write_bytes(body)
                fixed += 1
    print('Verified Windows line endings:', fixed, '| stock shader cache:', cached, flush=True)
    return {'line_endings':fixed, 'stock_shader_cache':cached}


def build(opts, prepared, target, plan, data):
    source, env = prepared
    original = Path(opts['res']).parents[1]
    tools = source / 'port/desktop'
    run(tools / 'restore.py', '--root', original, '--build', '--configure',
        '--jobs', str(opts['jobs']), root=source, env=env)
    # Shader resource IDs incorporate the byte content of the OSE headers.
    # Restore their Windows representation BEFORE lighting compiles the scene.
    result = canonicalize(source / 'port/build/desktop/game', plan, data)
    run(tools / 'import_project.py', '--root', original, '--output', target,
        root=source, env=env)
    return result
