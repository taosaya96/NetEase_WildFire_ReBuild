"""Explicit OSE local-space check. Importing this module has no game side effects.

Call start(on_report) after tw2.start on the client thread. The callback receives
JSON-compatible snapshots. Call stop() to release the probe and restore the view.
No account, player, entity, game state or client connection is created.
"""
from __future__ import absolute_import, print_function
import json
import math
import sys


_active = None
_last = None


def _vec(value):
    result = tuple(float(value[i]) for i in range(3))
    if any(math.isnan(v) or math.isinf(v) for v in result):
        raise ValueError('Non-finite camera or collision vector')
    return result


def _copy(value):
    return json.loads(json.dumps(value, allow_nan=False))


def _scene():
    # SRC: common/cdata/spheres/sphere_9.py:1046-1051,1135-1143 and
    # client/system/camera.py:31-33,256-257. The camera is a diagnostic
    # view from behind the first spawn, looking at the exported start point.
    from cdata.spheres.sphere_9 import data
    from system.camera import BATTLE_CAMERA_POSITION, BATTLE_CAMERA_DISTANCE
    if data['id'] != 9 or data['map'] != 'universes/eg/zd_gangtyztest':
        raise ValueError('Unexpected practice sphere or map')
    points = {'start': _vec(data['start_pos'])}
    for camp in (1, 2):
        points['camp%d' % camp] = _vec(data['RelivePoints'][camp, 1]['position'])
    a, b = points['camp1'], points['camp2']
    delta = (b[0] - a[0], 0., b[2] - a[2])
    length = math.sqrt(sum(v * v for v in delta))
    distance, pivot = float(BATTLE_CAMERA_DISTANCE), _vec(BATTLE_CAMERA_POSITION)
    if not length or not 0 < distance < float('inf'):
        raise ValueError('Degenerate practice camera baseline')
    eye = _vec([a[i] + pivot[i] - delta[i] * distance / length for i in range(3)])
    return data['map'], points, eye, distance


def _cast(bw, space, point, span):
    # SRC: common/py_physics2.cpp:66-130 and common/py_physics2.hpp:24-55.
    # No terrain flag: this scene's ground may come from a model BSP.
    x, y, z = point
    top, bottom = (x, y + span, z), (x, y - span, z)
    ray = dict(source=top, destination=bottom)
    result = bw.collide(space, top, bottom)
    if result is None:
        ray['hit'] = False
    else:
        position, triangle, material = result
        if len(triangle) != 3:
            raise ValueError('Unexpected collision triangle')
        ray.update(hit=True, position=_vec(position), material=int(material),
                   triangle=[_vec(p) for p in triangle])
    return ray


class _Probe(object):
    def __init__(self, sink, limit):
        self.sink = sink
        self.limit = limit
        self.data = dict(phase='idle', frame=0, space_id=None, mapping=None)
        self.handle = self.space = self.mapping = None
        self.camera = self.previous = None
        self.changed_draw = self.bound = False
        self.closed = False

    def emit(self, phase):
        global _last
        self.data['phase'] = phase
        _last = _copy(self.data)
        if self.sink is not None:
            self.sink(_copy(_last))
        else:
            print('X9 scene:', json.dumps(_last, sort_keys=True))

    def begin(self):
        self.emit('preflight')
        if 'tw2' not in sys.modules:
            raise RuntimeError('Run the scene check from the initialized tw2 client')
        import BigWorld as bw
        import Math
        import ResMgr
        import x9_spaces
        self.bw = bw
        if bw.player() is not None:
            raise RuntimeError('Refusing to take over an active player camera')
        self.host = x9_spaces._host
        if self.host is None or self.host.bw is not bw:
            raise RuntimeError('The OSE local-space adapter is not installed')
        path, self.points, eye, self.span = _scene()
        self.data.update(path=path, points=self.points, requested_eye=eye,
                         requested_target=self.points['start'])
        section = ResMgr.openSection(path + '/space.settings')
        if section is None:
            raise IOError('Missing practice space.settings')
        version = section.readInt('terrain/version', -1)
        self.data['terrain_version'] = version
        # SRC: lib/terrain/terrain_settings.cpp:179-195,270-281. An absent
        # section defaults to unsupported v100 and may be dereferenced.
        if version != 200:
            raise ValueError('Mount the validated OSE practice settings before mapping')
        self.data['resources'] = self.host.inspect_space(path, check_chunks=True)
        self.previous = bw.camera()
        if self.previous is None:
            raise RuntimeError('No camera to restore after the probe')
        # SRC: client/script_bigworld.cpp:176-205. cameraSpaceID() with no
        # argument *clears* the camera space. Use the adapter's last binding.
        self.previous_id = self.host.camera_id or self.previous.spaceID
        self.data['previous_space_id'] = self.previous_id
        self.emit('allocating')
        self.space = bw.createLocalSpace()
        if not self.space:
            raise RuntimeError('OSE did not allocate a local space')
        self.data['space_id'] = self.space
        self.emit('mapping')
        # SRC: client/script_bigworld.cpp:269-371, client/system/spacemanager.py:203.
        # None selects the native identity mapping. A salt of zero is legal.
        self.mapping = bw.addSpaceGeometryMapping(self.space, None, path)
        if self.mapping is None:
            raise RuntimeError('No mapping handle returned by OSE')
        self.data['mapping'] = self.mapping
        self.emit('camera')
        # SRC: lib/pyscript/script_math.cpp:385-409 and lib/camera/free_camera.cpp:169-199.
        view = Math.Matrix()
        direction = tuple(self.points['start'][i] - eye[i] for i in range(3))
        view.lookAt(eye, direction, (0., 1., 0.))
        self.camera = bw.FreeCamera()
        self.camera.fixed = True
        self.camera.spaceID = self.space
        self.camera.set(view)
        bw.camera(self.camera)
        self.bound = True
        if bw.cameraSpaceID(self.space) != self.space:
            raise RuntimeError('Camera was not bound to the probe space')
        if not bw.worldDrawEnabled():
            self.changed_draw = True
            bw.worldDrawEnabled(True)
        self.emit('loading')
        self.handle = bw.callback(0., self.tick)

    def tick(self):
        if self.closed:
            return
        self.handle = None
        try:
            self.sample()
        except Exception as exc:
            self.fail(exc)
            raise

    def sample(self):
        bw = self.bw
        self.data['frame'] += 1
        frame = self.data['frame']
        if bw.camera() is not self.camera or self.camera.spaceID != self.space:
            raise RuntimeError('The probe camera was replaced or moved to another space')
        # SRC: client/script_bigworld.cpp:462-487,2047-2060. The status is
        # an estimate. Require actual chunk identifiers at all three points.
        load_status = float(bw.spaceLoadStatus())
        if math.isnan(load_status) or math.isinf(load_status):
            raise ValueError('OSE returned a non-finite load estimate')
        self.data.update(load_status=load_status,
                         loading_chunks=bool(bw.isLoadingChunks()),
                         world_draw=bool(bw.worldDrawEnabled()),
                         camera=dict(position=_vec(self.camera.position),
                                     direction=_vec(self.camera.direction),
                                     space_id=self.camera.spaceID, fixed=bool(self.camera.fixed)))
        chunks, waiting = {}, {}
        for name, point in self.points.items():
            try:
                # SRC: common/py_chunk.cpp:74-107. Unbound chunks raise ValueError.
                chunk = bw.findChunkFromPoint(point, self.space)
            except ValueError as exc:
                waiting[name] = str(exc)
            else:
                if not chunk:
                    raise ValueError('Empty OSE chunk identifier')
                chunks[name] = chunk
        self.data.update(chunks=chunks, waiting=waiting)
        ready = not waiting and not self.data['loading_chunks']
        if ready or frame >= self.limit:
            self.data['rays'] = dict((name, _cast(bw, self.space, self.points[name], self.span))
                                     for name in sorted(chunks))
            self.data['ray_hits'] = sum(ray['hit'] for ray in self.data['rays'].values())
            self.emit('sampled' if ready else 'timeout')
            return
        if frame in (1, 2, 5, 10) or frame % 30 == 0:
            self.emit('loading')
        if not self.closed:
            self.handle = bw.callback(0., self.tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        errors = []

        def run(label, operation, *args):
            try:
                return operation(*args)
            except Exception as exc:
                errors.append('%s: %s' % (label, exc))

        if self.handle is not None:
            run('cancel callback', self.bw.cancelCallback, self.handle)
        if self.bound:
            if run('camera', self.bw.camera) is self.camera:
                run('restore view', self.bw.camera, self.previous)
                run('restore space', self.bw.cameraSpaceID, self.previous_id)
                if self.changed_draw:
                    run('restore draw', self.bw.worldDrawEnabled, False)
        # SRC: client/script_bigworld.cpp:394-459,2091-2109. Only free the
        # local space this probe owns. Do not clear a previously released ID.
        if self.space is not None and self.space in self.host.local:
            if self.mapping is not None and self.mapping in self.host.local[self.space]:
                run('unmap', self.bw.delSpaceGeometryMapping, self.space, self.mapping)
            run('clear local space', self.bw.clearLocalSpace, self.space)
        self.data['cleanup_errors'] = errors

    def fail(self, exc):
        self.data.update(failed_phase=self.data['phase'], error='%s: %s' % (type(exc).__name__, exc))
        self.close()
        self.emit('error')


def start(on_report=None, max_frames=600):
    """Explicitly start one diagnostic. The sampled view remains until stop()."""
    global _active
    if _active is not None and not _active.closed:
        raise RuntimeError('Stop the existing scene check before starting another')
    if on_report is not None and not callable(on_report):
        raise TypeError('on_report must be callable')
    if not isinstance(max_frames, int) or max_frames < 1:
        raise ValueError('max_frames must be a positive integer')
    _active = _Probe(on_report, max_frames)
    try:
        _active.begin()
    except Exception as exc:
        _active.fail(exc)
        raise
    return status()


def status():
    """Return an independent copy of the last emitted report, or None."""
    return _copy(_last)


def stop():
    if _active is not None and not _active.closed:
        _active.close()
        _active.emit('stopped')
    return status()
