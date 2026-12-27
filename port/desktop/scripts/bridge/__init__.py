"""Install the supported X9 bindings before importing the client personality.

Call install(platform_info=...) from the host after BigWorld is initialized.
No script runs at import time. A second call never replaces an existing
extension or host method. uninstall() releases only bindings we installed.
"""
from __future__ import absolute_import

import sys
try:
    _string = basestring
except NameError:
    _string = str


_PLATFORM = (
    ('OSDesc', 'os_desc', 'WF_X9_OS_DESC'),
    ('PhysicsMemoryTotal', 'memory_mb', 'WF_X9_MEMORY_MB'),
    ('isPublishedVersion', 'published', 'WF_X9_PUBLISHED'),
    ('alreadyHasInstance', 'multiple_clients', 'WF_X9_MULTIPLE_CLIENTS'),
)
_MODULES = {'Sound': 'audio', 'Opera': 'operations', 'Physics': 'physics',
            '_bsddb': 'database'}
_info = {}
_bindings = {}
_modules = {}


def _get_platform(platform_info):
    # SRC: common/utils.py::isCacheBDBNecessary and client/tw2.py:31.
    # The launcher supplies its memory snapshot, process check and game
    # release marker. Do not guess the platform from a 32-bit process.
    values = {}
    if platform_info is None:
        import os
        platform_info = dict((key, os.environ[var]) for _, key, var in _PLATFORM
                             if var in os.environ)
    known = set(key for _, key, _ in _PLATFORM)
    for key, value in platform_info.items():
        if key not in known:
            raise ValueError('Unknown platform field: ' + key)
        if key == 'memory_mb':
            value = int(value)
            if value <= 0:
                raise ValueError('Invalid physical memory size')
        elif key == 'os_desc':
            if not isinstance(value, _string) or not value.strip():
                raise ValueError('Missing OS description')
        elif value in (0, 1, '0', '1'):
            value = value in (1, '1')
        else:
            raise ValueError('Expected a boolean for ' + key)
        values[key] = value
    return values


def _reader(key):
    def read():
        if key not in _info:
            raise NotImplementedError('Host must supply platform_info[%r]' % key)
        return _info[key]
    return read


def _load(name):
    # Prefer already registered and discoverable native extensions. Broken
    # native modules must report their actual import error to the launcher.
    if name in sys.modules:
        if sys.modules[name] is None:
            raise ImportError(name + ' is disabled by the host')
        return sys.modules[name]
    try:
        return __import__(name, {}, {}, (), 0)
    except ImportError as exc:
        if (name in sys.builtin_module_names or
                str(exc) not in ('No module named ' + name, 'No module named ' + repr(name))):
            raise
    binding = __import__(__name__ + '.' + _MODULES[name], {}, {}, ['*'], 0)
    return binding


def install(platform_info=None, modules=('Sound', 'Opera', 'Physics', '_bsddb'),
            profile_root=None):
    """Return a capability report. Missing host readings fail when queried."""
    import BigWorld
    modules = tuple(modules)
    unknown = set(modules).difference(_MODULES)
    if unknown:
        raise ValueError('Unsupported X9 module: ' + ', '.join(sorted(unknown)))
    values = _get_platform(platform_info)
    bindings = [(name, _load(name)) for name in modules]
    if profile_root is not None:
        db = dict(bindings).get('_bsddb')
        if db is None or db is not sys.modules.get(__name__ + '.database'):
            raise NotImplementedError('An isolated profile requires the offline table adapter')
        db.configure(profile_root)
    _info.update(values)
    status = {}
    for name, key, _ in _PLATFORM:
        if not hasattr(BigWorld, name):
            fn = _reader(key)
            setattr(BigWorld, name, fn)
            _bindings[name] = BigWorld, fn
        owner, reader = _bindings.get(name, (None, None))
        status['BigWorld.' + name] = 'engine'
        if owner is BigWorld and reader is getattr(BigWorld, name):
            status['BigWorld.' + name] = 'host value' if key in _info else 'unavailable'
    for name, binding in bindings:
        if name not in sys.modules:
            _modules[name] = sys.modules[name] = binding
        status[name] = binding.CAPABILITIES if binding is _modules.get(name) else 'engine'
    return status


def uninstall():
    """Cancel scheduled actions and release only this package's bindings."""
    for name, module in list(_modules.items()):
        if hasattr(module, 'shutdown'):
            module.shutdown()
        if sys.modules.get(name) is module:
            del sys.modules[name]
    for name, (owner, fn) in list(_bindings.items()):
        if getattr(owner, name, None) is fn:
            delattr(owner, name)
    _bindings.clear()
    _modules.clear()
    _info.clear()
