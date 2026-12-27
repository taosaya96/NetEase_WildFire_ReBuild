"""Python 2.7 X9 camera adapters over the installed OSE camera factories.

No camera is created or activated by install(). Every camera instance must
come from the native engine. Track editing and playback are not implemented.
"""
from __future__ import absolute_import
from bisect import bisect_left


_host = None
_saved = {}
_installed = {}
_active = None
_cursor = None
_math = None


def _finite(value):
    value = float(value)
    if not -float('inf') < value < float('inf'):
        raise ValueError('Expected a finite curve coordinate')
    return value


class Vector4Curve(object):
    """Piecewise interpolation returning an actual OSE Math.Vector4."""
    # SRC: client/system/curveinterp.py:13,27-33,76-88. Camera uses
    # outCubic (system/camera.py:800-818), guis/cclive.py:38 uses linear.
    def __init__(self):
        self._times = []
        self._keys = []

    @property
    def duration(self):
        return self._times[-1] if self._times else 0.

    def addTweenKey(self, t, val, tween):
        if tween not in ('linear', 'outCubic'):
            raise NotImplementedError('Unknown X9 tween: %s' % tween)
        t = _finite(t)
        if t < 0.:
            raise ValueError('Negative curve time')
        values = tuple(_finite(v) for v in val)
        if len(values) != 4:
            raise ValueError('Expected four components')
        index = bisect_left(self._times, t)
        if index < len(self._times) and self._times[index] == t:
            self._keys[index] = values, tween
        else:
            self._times.insert(index, t)
            self._keys.insert(index, (values, tween))

    def addBezierKey(self, t, val, inTangent, outTangent):
        raise NotImplementedError('X9 Bezier tangent conventions have not been verified')

    def interpValue(self, t):
        import Math
        if not self._times:
            raise ValueError('Cannot sample an empty curve')
        t = _finite(t)
        i = bisect_left(self._times, t)
        if i == len(self._times):
            return Math.Vector4(*self._keys[-1][0])
        if not i or self._times[i] == t:
            return Math.Vector4(*self._keys[i][0])
        a, tween = self._keys[i - 1]
        b, next_tween = self._keys[i]
        if tween != next_tween:
            raise NotImplementedError('Mixed X9 interpolation modes have not been verified')
        u = (t - self._times[i - 1]) / (self._times[i] - self._times[i - 1])
        if tween == 'outCubic':
            u = 1. - (1. - u) ** 3
        return Math.Vector4(*(x + (y - x) * u for x, y in zip(a, b)))


def verify_interpolation():
    """Optional in-engine diagnostic. Creates two curves and no cameras."""
    import Math
    samples = {}
    for mode, expected in (('linear', (4., 6., 3., 0.)), ('outCubic', (7., 9., 4.5, 0.))):
        curve = Math.Vector4Curve()
        curve.addTweenKey(0, (0., 2., 1., 0.), mode)
        curve.addTweenKey(1.5, (8., 10., 5., 0.), mode)
        vector = curve.interpValue(.75)
        actual = tuple(vector[i] for i in range(4))
        if curve.duration != 1.5 or actual != expected:
            raise ValueError('Incorrect %s interpolation: %r' % (mode, actual))
        samples[mode] = actual
    return samples


def native(value):
    if isinstance(value, _Proxy):
        return value._native
    return value


class _Proxy(object):
    __slots__ = ('_native', '_pending')
    _config_only = ()

    def __init__(self, target):
        if target is None:
            raise RuntimeError('OSE did not provide a camera or direction cursor')
        object.__setattr__(self, '_native', target)
        object.__setattr__(self, '_pending', {})

    def __getattr__(self, name):
        if name in self._pending:
            return self._pending[name]
        return getattr(self._native, name)

    def __setattr__(self, name, value):
        if name in self._config_only and not hasattr(self._native, name):
            # TODO: restore the X9 collision/aim extensions in native code.
            # Keep requested values for diagnostics, without claiming that
            # OSE applies parameters it does not expose.
            self._pending[name] = value
        else:
            setattr(self._native, name, native(value))

    def pending_attributes(self):
        return dict(self._pending)


class CursorCamera(_Proxy):
    # SRC: OSE lib/camera/cursor_camera.cpp::pyNew. The X9 script also uses
    # isinstance(cam, BigWorld.CursorCamera), so this binding must be a type.
    __slots__ = ()

    def __init__(self, *args):
        _Proxy.__init__(self, _saved['CursorCamera'](*args))


class CursorExCamera(CursorCamera):
    # SRC: client/system/camera.py::BattleCamera and ObserverCamera.
    __slots__ = ()
    def getPitchMatrix(self, active):
        # SRC: client/system/camera.py::activateCamera. The OSE provider
        # follows the actual view, including pitch. X9's separate aim offset
        # is unavailable until a player and a target camera exist.
        return active.invViewMatrix

    _config_only = ('minSceneCheckInterval', 'boundRemain', 'pivotCheckHeight',
                    'minNearPlane', 'maxNearPlane', 'aimMinHeight', 'aimMaxHeight',
                    'canRotate', 'lockHorizontal')


class FreeCamera(_Proxy):
    __slots__ = ()

    def __init__(self, *args):
        _Proxy.__init__(self, _saved['FreeCamera'](*args))

    def __setattr__(self, name, value):
        # SRC: OSE free_camera.cpp::update. fixed controls all motion. It
        # cannot lock the keyboard and mouse independently.
        if name == 'responseMouse' and not hasattr(self._native, name):
            if not value:
                raise NotImplementedError('OSE FreeCamera has no separate mouse lock')
            self._native.fixed = False
            return
        _Proxy.__setattr__(self, name, value)


class TrackCamera(FreeCamera):
    # SRC: client/system/camera.py:1028-1030,1313-1314. A fixed native
    # FreeCamera accepts matrices, but cannot interpret the X9 track format.
    __slots__ = ()

    def __init__(self):
        FreeCamera.__init__(self)
        self._native.fixed = True

    def __setattr__(self, name, value):
        if name == 'showTrack':
            if value:
                raise NotImplementedError('X9 track visualization is unavailable')
            self._pending[name] = False
        elif name == 'locked':
            self._native.fixed = bool(value)
        else:
            FreeCamera.__setattr__(self, name, value)

    def __getattr__(self, name):
        if name == 'locked':
            return self._native.fixed
        return _Proxy.__getattr__(self, name)

    def _unsupported(self, *args, **kwargs):
        raise NotImplementedError('X9 camera keyframes and playback are unavailable')

    newTrack = deleteKey = getKey = getKeyByMatrix = getKeyCount = _unsupported
    handleTrackKeyEvent = play = stop = pushKey = setKey = setStopCallback = _unsupported


class _DirectionCursor(_Proxy):
    # SRC: OSE lib/camera/direction_cursor.cpp. Native yaw, pitch, matrix,
    # sensitivity, limits and yawReference all pass through unchanged.
    __slots__ = ('_saved_sensitivity',)
    _config_only = ('keepNormalizedPitch',)

    def __init__(self, target):
        _Proxy.__init__(self, target)
        object.__setattr__(self, '_saved_sensitivity', None)

    def _release(self):
        if self._saved_sensitivity is not None:
            if self._native.mouseSensitivity == 0.:
                self._native.mouseSensitivity = self._saved_sensitivity
            object.__setattr__(self, '_saved_sensitivity', None)

    def __getattr__(self, name):
        if name == 'canRotate' and not hasattr(self._native, name):
            return self._saved_sensitivity is None
        if name == 'mouseSensitivity' and self._saved_sensitivity is not None:
            return self._saved_sensitivity
        return _Proxy.__getattr__(self, name)

    def __setattr__(self, name, value):
        # SRC: client/system/camera.py:1928-1932. OSE direction_cursor.cpp:
        # 271-305 applies mouse deltas multiplied by the current sensitivity.
        # This locks mouse input only. Direct pitch/yaw writes remain valid.
        if name == 'canRotate' and not hasattr(self._native, name):
            if value:
                self._release()
            elif self._saved_sensitivity is None:
                sensitivity = self._native.mouseSensitivity
                self._native.mouseSensitivity = 0.
                object.__setattr__(self, '_saved_sensitivity', sensitivity)
        elif name == 'mouseSensitivity' and self._saved_sensitivity is not None:
            object.__setattr__(self, '_saved_sensitivity', _finite(value))
        else:
            _Proxy.__setattr__(self, name, value)


def dcursor():
    global _cursor
    value = _saved['dcursor']()
    if _cursor is None or native(_cursor) is not value:
        if _cursor is not None:
            _cursor._release()
        _cursor = _DirectionCursor(value)
    return _cursor


def camera(*args):
    # SRC: OSE client/camera_app.cpp:239-274 takes a native BaseCameraPtr.
    # Query the engine even if another subsystem changed the active camera.
    global _active
    if not args:
        current = _saved['camera']()
        if _active is not None and native(_active) is current:
            return _active
        _active = None
        return current
    if len(args) != 1:
        raise TypeError('camera() accepts zero or one argument')
    result = _saved['camera'](native(args[0]))
    _active = args[0] if isinstance(args[0], _Proxy) else None
    return result


def install():
    """Call before importing system.camera, after BigWorld initialized."""
    global _host, _math
    import BigWorld, Math
    if _host is BigWorld:
        return sorted(_installed) + (['Math.Vector4Curve'] if _math is not None else [])
    if _host is not None:
        raise RuntimeError('Another BigWorld host is already installed')
    replacements = {}
    if not hasattr(BigWorld, 'CursorExCamera'):
        replacements.update(CursorCamera=CursorCamera, CursorExCamera=CursorExCamera)
    if not hasattr(BigWorld, 'TrackCamera'):
        replacements.update(FreeCamera=FreeCamera, TrackCamera=TrackCamera)
    if replacements:
        replacements.update(camera=camera, dcursor=dcursor)
    for name in replacements:
        if name not in ('CursorExCamera', 'TrackCamera'):
            original = getattr(BigWorld, name)
            if not callable(original):
                raise TypeError('Missing native factory BigWorld.' + name)
            _saved[name] = original
    _host = BigWorld
    for name, function in replacements.items():
        setattr(BigWorld, name, function)
        _installed[name] = function
    if not hasattr(Math, 'Vector4Curve'):
        Math.Vector4Curve = Vector4Curve
        _math = Math
    return sorted(_installed) + (['Math.Vector4Curve'] if _math is not None else [])


def uninstall():
    global _host, _active, _cursor, _math
    if _math is not None and getattr(_math, 'Vector4Curve', None) is Vector4Curve:
        del _math.Vector4Curve
    if _cursor is not None:
        _cursor._release()
    for name, function in list(_installed.items()):
        if getattr(_host, name, None) is function:
            if name in _saved:
                setattr(_host, name, _saved[name])
            else:
                delattr(_host, name)
    _installed.clear()
    _saved.clear()
    _active = _cursor = _host = _math = None
