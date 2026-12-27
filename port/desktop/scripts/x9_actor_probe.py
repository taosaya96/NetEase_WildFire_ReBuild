"""Opt-in model inspection inside x9_scene_probe's already loaded space.

Call start(model_path, on_report) after a successful scene sample. Call stop()
before releasing the space. Neither import nor playback creates a game entity.
"""
from __future__ import absolute_import, print_function
import json
import math


_active = None
_last = None


def _copy(value):
    return json.loads(json.dumps(value, allow_nan=False))


def _vector(value):
    result = tuple(float(value[i]) for i in range(3))
    if any(math.isnan(v) or math.isinf(v) for v in result):
        raise ValueError('Non-finite model or view coordinates')
    return result


def _path(value):
    name = value.replace('\\', '/')
    if (not name.lower().endswith('.model') or ':' in name or '\0' in name or
            any(part in ('', '.', '..') for part in name.split('/'))):
        raise ValueError('Expected a relative .model resource path')
    return name


def _load(bw, path):
    # SRC: lib/duplo/pymodel.cpp:1207-1219,1640. Resource IDs come from
    # the loaded SuperModel. Do not accept an empty model or a substitute.
    model = bw.Model(path)
    if model is None or path.lower() not in [_path(p).lower() for p in model.sources]:
        raise ValueError('BigWorld.Model did not load ' + path)
    if model.attached or model.inWorld:
        raise RuntimeError('Expected a newly constructed, unattached PyModel')
    return model


def _placement(bw, point):
    import x9_scene_probe
    from cdata.spheres.sphere_9 import data
    scene = x9_scene_probe.status()
    if not scene or scene.get('phase') != 'sampled' or scene['path'] != data['map']:
        raise RuntimeError('The original practice scene must finish sampling first')
    sid = scene['space_id']
    if not sid or bw.camera().spaceID != sid or not bw.worldDrawEnabled():
        raise RuntimeError('The practice view is no longer active')
    if bw.player() is not None:
        raise RuntimeError('Refusing a diagnostic actor during a player session')
    if point not in ('camp1', 'camp2', 'start'):
        raise ValueError('Expected a practice spawn or start point')
    ray = scene['rays'].get(point)
    if not ray or not ray['hit']:
        raise ValueError('No native collision at ' + point)
    position = _vector(ray['position'])
    chunk = bw.findChunkFromPoint(position, sid)
    if not chunk or chunk != scene['chunks'][point]:
        raise RuntimeError('The sampled practice chunk is no longer bound')
    # SRC: common/cdata/spheres/sphere_9.py:1046-1051. At the central
    # start point use camp one's direction. Never substitute a missing hit.
    camp = 2 if point == 'camp2' else 1
    yaw = _vector(data['RelivePoints'][camp, 1]['direction'])[2]
    return dict(space_id=sid, point=point, chunk=chunk, ground=position,
                material=ray['material'], requested_yaw=yaw)


def _framing(bw, model):
    import Math
    # SRC: lib/duplo/pymodel.cpp:1417-1437. Only valid in the world. Bounds
    # map a unit cube to the exported box, not to the current animation pose.
    box = Math.Matrix(model.bounds)
    view = Math.Matrix(bw.camera().matrix)
    projection = bw.projection()
    # SRC: lib/camera/projection_access.cpp:181-199. Vertical FOV in radians.
    width, height = bw.getScreenState()[:2]
    if width <= 0 or height <= 0 or not 0 < projection.fov < math.pi:
        raise ValueError('Invalid native viewport or field of view')
    sy = math.tan(projection.fov / 2.)
    sx = sy * float(width) / height
    points = [_vector(box.applyPoint((x, y, z))) for x in (0., 1.)
              for y in (0., 1.) for z in (0., 1.)]

    def inside(world):
        x, y, z = _vector(view.applyPoint(world))
        return (projection.nearPlane <= z <= projection.farPlane and
                abs(x) <= z * sx and abs(y) <= z * sy)

    center = _vector(box.applyPoint((.5, .5, .5)))
    return dict(center=center, center_in_view=inside(center),
                corners_in_view=sum(inside(p) for p in points),
                y_range=[min(p[1] for p in points), max(p[1] for p in points)],
                viewport=[width, height], vertical_fov=projection.fov)


class _Actor(object):
    def __init__(self, sink):
        self.sink = sink
        self.report = dict(phase='idle', parts={})
        self.body = self.timer = None
        self.parts = {}
        self.closed = False

    def emit(self, phase):
        global _last
        self.report['phase'] = phase
        _last = _copy(self.report)
        if self.sink is not None:
            self.sink(_copy(_last))
        else:
            print('X9 actor:', json.dumps(_last, sort_keys=True))

    def begin(self, model_path, point, action, sword_path, sheath_path):
        import BigWorld as bw
        self.bw = bw
        path = _path(model_path)
        self.report.update(model_path=path, point=point)
        self.emit('preflight')
        self.report.update(_placement(bw, point))
        self.emit('loading')
        self.body = model = _load(bw, path)
        # SRC: client/helper/modelfactory.py:372,382-386. Keep authored
        # world units. Hero 3 has no scale override and loads at unit scale.
        model.position = self.report['ground']
        model.yaw = self.report['requested_yaw']
        self.report.update(sources=list(model.sources), scale=_vector(model.scale),
                           height=float(model.height), yaw=float(model.yaw))
        if not 0 < self.report['height'] < float('inf') or min(self.report['scale']) <= 0:
            raise ValueError('Invalid model dimensions')
        # SRC: client/helper/weaponmodel.py:43-58 and OSE lib/duplo/pymodel.cpp:
        # 848-853,910-915 expose HP_hand_* as attributes without the prefix.
        for slot, resource in (('hand_right', sword_path), ('hand_left', sheath_path)):
            if resource is not None:
                part = _load(bw, _path(resource))
                if getattr(model, slot) is not None:
                    raise RuntimeError('Occupied hardpoint ' + slot)
                self.parts[slot] = part
                setattr(model, slot, part)
                if getattr(model, slot) is not part or not part.attached:
                    raise RuntimeError('Failed to attach ' + slot)
                self.report['parts'][slot] = dict(sources=list(part.sources))
        self.emit('binding')
        # SRC: lib/space/global_embodiments.cpp:58-93. The explicit space ID
        # avoids relying on the ambient camera space. The call returns None.
        bw.addModel(model, self.report['space_id'])
        self.inspect()
        if action is not None:
            self.play(action)
        self.emit('bound')
        if not self.closed:
            self.timer = bw.callback(0., self.check)

    def inspect(self):
        model = self.body
        position = _vector(model.position)
        count = sum(item is model for item in self.bw.models())
        self.report.update(position=position, attached=bool(model.attached),
                           in_world=bool(model.inWorld), visible=bool(model.visible),
                           registrations=count, yaw=float(model.yaw))
        if count != 1 or not model.attached or not model.inWorld:
            raise RuntimeError('Native registration, attachment or space entry failed')
        if any(abs(a - b) > 0.0001 for a, b in zip(position, self.report['ground'])):
            raise RuntimeError('Native position differs from the measured hit')
        if not math.cos(self.report['yaw'] - self.report['requested_yaw']) > 0.999999:
            raise RuntimeError('Native orientation differs from the exported heading')
        for slot, child in self.parts.items():
            self.report['parts'][slot].update(attached=bool(child.attached), in_world=bool(child.inWorld))
            if getattr(model, slot) is not child or not child.attached or not child.inWorld:
                raise RuntimeError('Missing weapon attachment ' + slot)
        if self.bw.camera().spaceID != self.report['space_id']:
            raise RuntimeError('Camera left the practice space')
        self.report['framing'] = _framing(self.bw, model)
        bottom, top = self.report['framing']['y_range']
        self.report.update(bounds_height=top - bottom, ground_offset=bottom - position[1])
        if top <= bottom:
            raise RuntimeError('Missing world-space model bounds')
        if not model.visible or not self.report['framing']['center_in_view']:
            raise RuntimeError('Model is hidden or its center is outside the current view')

    def check(self):
        self.timer = None
        if not self.closed:
            try:
                self.inspect()
                self.emit('verified')
            except Exception as exc:
                self.fail(exc)
                raise

    def play(self, name):
        # SRC: lib/duplo/pymodel.cpp:1939-1964. A missing action is an
        # explicit ValueError. No animation is synthesized for a static asset.
        if not name:
            raise ValueError('Expected an OSE model action name')
        try:
            queue = self.body.action(name)
        except ValueError as exc:
            self.report['action'] = dict(name=name, state='unavailable', error=str(exc))
            return False
        queue()
        self.report['action'] = dict(name=name, state='queued')
        return True

    def close(self):
        if self.closed:
            return
        if self.timer is not None:
            self.bw.cancelCallback(self.timer)
            self.timer = None
        if self.body is not None:
            # SRC: lib/duplo/pymodelnode.cpp:477-543 and
            # lib/space/global_embodiments.cpp:106-150. Never reset models().
            for slot, part in self.parts.items():
                if getattr(self.body, slot) is part:
                    setattr(self.body, slot, None)
                self.report['parts'].setdefault(slot, {})['after_remove'] = dict(
                    attached=bool(part.attached), in_world=bool(part.inWorld))
                if part.attached or part.inWorld:
                    raise RuntimeError('Weapon still attached at ' + slot)
            if any(item is self.body for item in self.bw.models()):
                self.bw.delModel(self.body)
            self.report['after_remove'] = dict(
                registrations=sum(item is self.body for item in self.bw.models()),
                attached=bool(self.body.attached), in_world=bool(self.body.inWorld))
            if any(self.report['after_remove'].values()):
                raise RuntimeError('Native actor still registered or attached')
        self.parts.clear()
        self.body = None
        self.closed = True
        self.report['probe_references_released'] = True

    def fail(self, exc):
        self.report.update(failed_phase=self.report['phase'], error='%s: %s' % (type(exc).__name__, exc))
        try:
            self.close()
        except Exception as cleanup:
            self.report['cleanup_error'] = str(cleanup)
        self.emit('error')


def start(model_path, on_report=None, point='camp1', action=None, sword_path=None, sheath_path=None):
    """Bind one real actor to a sampled point. No files are written."""
    global _active
    if _active is not None and not _active.closed:
        raise RuntimeError('Stop the current actor probe first')
    if on_report is not None and not callable(on_report):
        raise TypeError('on_report must be callable')
    _active = _Actor(on_report)
    try:
        _active.begin(model_path, point, action, sword_path, sheath_path)
    except Exception as exc:
        _active.fail(exc)
        raise
    return status()


def play(name):
    if _active is None or _active.closed:
        raise RuntimeError('No actor probe is active')
    queued = _active.play(name)
    _active.emit(_active.report['phase'])
    return queued


def status():
    return _copy(_last)


def stop():
    if _active is not None and not _active.closed:
        try:
            _active.close()
        except Exception as exc:
            _active.report.update(cleanup_error=str(exc), failed_phase='removing')
            _active.emit('error')
            raise
        _active.emit('stopped')
    return status()
