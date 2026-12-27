"""Local X9 space bindings for the Windows BigWorld OSE client (Python 2.7).

Resource metadata and live geometry mappings have independent lifetimes.
Only the engine allocates a space or reports loading progress.
"""
from __future__ import absolute_import

import math
import os


_host = None
_missing = object()
_optimization_keys = ('enableloadingoptimizing99', 'enableloadingoptimizing2')


def _game_options():
    # SRC: client/option.ini [Game], system/spacemanager.py::config.
    res = os.environ.get('WF_X9_RES')
    if not res:
        return {}
    path = os.path.join(os.path.dirname(os.path.normpath(res)), 'option.ini')
    if not os.path.isfile(path):
        return {}
    result = {}
    in_game = False
    with open(path, 'rb') as stream:
        for raw in stream:
            line = raw.strip()
            if line.startswith(b'['):
                in_game = line.lower() == b'[game]'
            elif in_game and b'=' in line:
                key, value = line.split(b'=', 1)
                key = str(key.strip().lower().decode('ascii', 'ignore'))
                if key in _optimization_keys + ('loadingoptimizingratio', 'checknetwork'):
                    result[key] = str(value.strip().decode('ascii'))
    return result


def _space_path(path):
    path = path.replace('\\', '/').rstrip('/')
    if '/' not in path:
        path = 'universes/eg/' + path
    if any(c in path for c in ('\x00', ':', ';')) or any(
            part in ('', '.', '..') for part in path.split('/')):
        raise ValueError('Expected a relative BigWorld space path')
    return path


class _Spaces(object):
    def __init__(self, bw, resources):
        self.bw = bw
        self.resources = resources
        self.options = _game_options()
        self.native = {}
        self.installed = {}
        self.metadata = {}
        self.local = {}
        self.camera_id = 0
        self.optimized = all(callable(getattr(bw, name, None)) for name in (
            'enablePersonalitySpaceInterface', 'forceSpaceTick',
            'setSpaceInUse', 'loadSpaceChunks', 'getAllSpaceInfo'))

    def bind(self, name, function, wrap=False):
        old = getattr(self.bw, name, _missing)
        if old is not _missing and not wrap:
            return
        if old is not _missing:
            self.native[name] = old
        setattr(self.bw, name, function)
        self.installed[name] = function

    def getGameOption(self, name, default=''):
        key = name.lower()
        # The development build otherwise defaults to all 255 feature bits.
        # OSE lacks X9's dormant-space tick and background preload machinery.
        # Select X9's existing normal loading branch before it allocates a
        # practice space, instead of falsely reporting it as already loaded.
        if key in _optimization_keys and not self.optimized:
            return '0'
        return self.options.get(key, default)

    def getPhysicsMemoryInfo(self):
        # SRC: helper/clientutils.py::is_large_memory uses MiB. The launcher
        # reads both counters from one GlobalMemoryStatusEx snapshot.
        available = os.environ.get('WF_X9_AVAILABLE_MEMORY_MB')
        total = os.environ.get('WF_X9_MEMORY_MB')
        if available is None or total is None:
            raise RuntimeError('Missing Windows physical memory snapshot')
        available, total = int(available), int(total)
        if not 0 <= available <= total or not total:
            raise ValueError('Invalid Windows physical memory snapshot')
        return available, total

    def enablePersonalitySpaceInterface(self, enabled):
        if enabled:
            raise NotImplementedError('OSE does not implement X9 personality space reuse')
        return False

    def forceSpaceTick(self, enabled):
        if not enabled:
            raise NotImplementedError('OSE does not support suspending unused spaces')
        return True

    def inspect_space(self, path, check_chunks=False):
        """Read space.settings once. A successful read does not create a space."""
        path = _space_path(path)
        if path not in self.metadata:
            section = self.resources.openSection(path + '/space.settings')
            if section is None:
                raise IOError('No mounted space.settings for ' + path)
            # SRC: port/desktop/resource_audit.py::Assets.space and OSE
            # lib/chunk/geometry_mapping.cpp, chunk_grid_size.hpp.
            missing = -2147483647
            bounds = tuple(section.readInt('bounds/' + key, missing)
                           for key in ('minX', 'maxX', 'minY', 'maxY'))
            x1, x2, z1, z2 = bounds
            size = section.readFloat('chunkSize', 100.0)
            if missing in bounds or x1 > x2 or z1 > z2 or not 0 < size < float('inf'):
                raise ValueError('Invalid space.settings for ' + path)
            self.metadata[path] = dict(path=path, bounds=bounds, chunk_size=size,
                                       declared_chunks=section.readInt('totalChunk', -1))
        info = self.metadata[path]
        if check_chunks and 'chunk_pairs' not in info:
            x1, x2, z1, z2 = info['bounds']
            if not (-16 <= x1 <= x2 < 16 and -16 <= z1 <= z2 < 16):
                raise NotImplementedError('Chunk subdirectory layout in ' + path)
            count = 0
            for x in range(x1, x2 + 1):
                for z in range(z1, z2 + 1):
                    leaf = '%s/%04x%04xo' % (path, x & 65535, z & 65535)
                    if self.resources.isFile(leaf + '.chunk') and self.resources.isFile(leaf + '.cdata'):
                        count += 1
            info['chunk_pairs'] = count
        return dict(info)

    def createSpace(self):
        # SRC: client/script_bigworld.cpp::createLocalSpace. IDs are assigned
        # by ConnectionControl, not by the application.
        sid = self.native['createLocalSpace']()
        if not sid or sid in self.local:
            raise RuntimeError('Invalid OSE local space ID %r' % (sid,))
        self.local[sid] = {}
        return sid

    def addSpaceGeometryMapping(self, sid, matrix, path):
        handle = self.native['addSpaceGeometryMapping'](sid, matrix, path)
        if handle is None:
            raise RuntimeError('OSE did not return a geometry mapping handle')
        if sid in self.local:
            self.local[sid][handle] = path.replace('\\', '/').rstrip('/')
        return handle

    def delSpaceGeometryMapping(self, sid, handle):
        result = self.native['delSpaceGeometryMapping'](sid, handle)
        if sid in self.local:
            self.local[sid].pop(handle, None)
        return result

    def getAllSpaceInfo(self):
        # SRC: system/spacemanager.py::get_space_name_by_id expects semicolon
        # separated paths, without a trailing empty entry.
        return [(sid, ';'.join(mappings[k] for k in sorted(mappings)))
                for sid, mappings in sorted(self.local.items())]

    def releaseSpace(self, sid):
        # SRC: guis/logon/createrole.py::destroyEnv calls clearSpace and then
        # releaseSpace. OSE clears both in one call. Guard repeat/foreign IDs
        # before clearLocalSpace, which otherwise dereferences a null space.
        if sid not in self.local:
            return False
        self.native['clearLocalSpace'](sid)
        del self.local[sid]
        if self.camera_id == sid:
            self.camera_id = 0
        return True

    def clearLocalSpace(self, sid):
        # Preserve the native RETVOID contract and its ValueError on bad IDs.
        if not self.releaseSpace(sid):
            raise ValueError('No managed local space %r' % (sid,))

    def cameraSpaceID(self, *args):
        # OSE cameraSpaceID() with no arguments *clears* the current camera.
        # Never call it merely to inspect the active space.
        sid = self.native['cameraSpaceID'](*args)
        self.camera_id = sid
        return sid

    def spaceMaxLoadPath(self):
        # SRC: ChunkManager::autoSetPathConstraints. spaceLoadStatus remains
        # OSE's own camera-space query, including 0 when no camera exists.
        far = float(self.bw.projection().farPlane)
        size = 100.0
        mappings = self.local.get(self.camera_id)
        if mappings:
            path = mappings[min(mappings)]
            size = self.inspect_space(path)['chunk_size']
        return math.sqrt(2.0) * (far + size)


def _unavailable(name):
    def unsupported(*args, **kwargs):
        raise NotImplementedError('BigWorld.' + name + ' requires the X9 space manager')
    return unsupported


def install():
    """Call from BWAutoImport after the platform adapter, before tw2.init."""
    global _host
    import BigWorld
    import ResMgr
    if _host is not None:
        if _host.bw is not BigWorld:
            raise RuntimeError('Space adapter already bound to another engine')
        return _host
    host = _Spaces(BigWorld, ResMgr)
    local_binding = not hasattr(BigWorld, 'createSpace')
    if local_binding:
        required = ('createLocalSpace', 'clearLocalSpace', 'addSpaceGeometryMapping',
                    'delSpaceGeometryMapping', 'cameraSpaceID')
        missing = [k for k in required if not callable(getattr(BigWorld, k, None))]
        if missing:
            raise RuntimeError('Missing OSE space functions: ' + ', '.join(missing))
    for name in ('getGameOption', 'getPhysicsMemoryInfo', 'enablePersonalitySpaceInterface',
                 'forceSpaceTick', 'spaceMaxLoadPath'):
        host.bind(name, getattr(host, name))
    if local_binding:
        for name in required:
            fn = host.createSpace if name == 'createLocalSpace' else getattr(host, name)
            host.bind(name, fn, wrap=True)
        host.bind('getAllSpaceInfo', host.getAllSpaceInfo)
        host.bind('createSpace', host.createSpace)
        for name in ('releaseSpaceEx', 'clearSpace', 'releaseSpace'):
            host.bind(name, host.releaseSpace)
    for name in ('createSpaceEx', 'setSpaceInUse', 'isSpaceInUse', 'loadSpaceChunks'):
        host.bind(name, _unavailable(name))
    _host = host
    return host


def uninstall():
    global _host
    if _host is None:
        return
    if _host.local:
        raise RuntimeError('Release live local spaces before uninstalling')
    for name, fn in _host.installed.items():
        if getattr(_host.bw, name, None) is fn:
            if name in _host.native:
                setattr(_host.bw, name, _host.native[name])
            else:
                delattr(_host.bw, name)
    _host = None
