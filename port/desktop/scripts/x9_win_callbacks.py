"""X9 window operations for the native client. No polling or global hooks."""
from __future__ import absolute_import, print_function


_owned = {}
_unsupported = set()


def _operation(native, name):
    operation = getattr(native, name, None)
    if callable(operation):
        return operation
    if name not in _unsupported:
        print('X9: native window operation unavailable: _x9win.' + name)
        _unsupported.add(name)
    return None


def _toggle(native, name):
    def apply(enabled):
        operation = _operation(native, name)
        if operation is None:
            return False
        return operation(bool(enabled))
    return apply


def install():
    """Install after x9_platform. Retain OSE bindings and propagate native errors."""
    import BigWorld as bw
    import _x9win as native

    # SRC: guis/logon/logonmanager.py:85-102 and system/appsetting.py:1028-1035.
    # The script queues these actions itself. Do not enqueue another frame.
    def center():
        operation = _operation(native, 'center')
        if operation is None:
            return False
        return operation()

    # SRC: guis/xnui.py:3338-3345,3443-3449,3491-3494. Positions are in
    # client coordinates, with scaling applied by the caller. Never warp.
    def cursor():
        operation = _operation(native, 'cursor')
        if operation is None:
            raise NotImplementedError('Native client cursor coordinates unavailable')
        return operation()

    def bind(name, function):
        if not hasattr(bw, name):
            setattr(bw, name, function)
            _owned[name] = (bw, function)

    bind('centerGameWnd', center)
    bind('getCursorPos', cursor)
    # SRC: guis/frameui.py:32-45.
    bind('enableWindowBorder', _toggle(native, 'border'))
    bind('lockGameWndResize', _toggle(native, 'lock_resize'))
    # SRC: logic/fsmgame.py:288 and system/camera.py:580-587.
    bind('sendMouseMovementToScript', _toggle(native, 'mouse_motion'))

    # SRC: system/appsetting.py:868-885 and helper/clientutils.py:5611-5619.
    # bridge normally supplies the same GlobalMemoryStatusEx total in MiB.
    if hasattr(bw, 'getPhysicsMemoryInfo'):
        def physical_memory_total():
            available, total = bw.getPhysicsMemoryInfo()
            if total <= 0 or not 0 <= available <= total:
                raise ValueError('Invalid physical memory snapshot in MiB')
            return total
        bind('PhysicsMemoryTotal', physical_memory_total)


def uninstall():
    """Remove only this adapter's bindings, leaving later replacements intact."""
    for name, (module, function) in _owned.items():
        if getattr(module, name, None) is function:
            delattr(module, name)
    _owned.clear()
    _unsupported.clear()
