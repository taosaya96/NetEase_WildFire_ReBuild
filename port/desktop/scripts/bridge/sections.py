"""Optional profile-scoped settings API for use by an offline host.

This is not registered as ResMgr. The host may supply selected public defaults
from source XML. Only the two settings sections accept local changes.
"""
from __future__ import absolute_import

from . import database


# SRC: client/system/appsetting.py::AppSetting, common/utils.py:668.
CONF = '../game/conf.xml'
PERSONAL = '../game/personal.xml'
ENGINE = '../game/tw2.xml'
_PRESETS = tuple('system/conf.%d.xml' % i for i in range(5))


def _encoded(value):
    return value if isinstance(value, bytes) else value.encode('utf8')


class SettingsSection(object):
    def __init__(self, path, defaults):
        self._values = dict(defaults)
        self._table = None
        self._dirty = {}
        if path in (CONF, PERSONAL):
            self._table = database.DB()
            self._table.open('profile-settings', path, flags=database.DB_CREATE)
            for key, value in self._table.items():
                key = key.decode('utf8')
                if value == b'-':
                    self._values.pop(key, None)
                elif value.startswith(b'+'):
                    self._values[key] = value[1:].decode('utf8')
                else:
                    raise database.DBRunRecoveryError('Invalid profile setting')

    def has_key(self, name):
        return name in self._values

    def readString(self, name, default=''):
        return self._values.get(name, default)

    def writeString(self, name, value):
        if self._table is None:
            raise database.DBPermissionsError('Read-only section')
        self._dirty[_encoded(name)] = b'+' + _encoded(value)
        self._values[name] = value

    def deleteSection(self, name):
        if self._table is None:
            raise database.DBPermissionsError('Read-only section')
        if name in self._values:
            del self._values[name]
            self._dirty[_encoded(name)] = b'-'

    def save(self):
        if self._table is None:
            raise database.DBPermissionsError('Read-only section')
        for key, value in self._dirty.items():
            self._table[key] = value
        self._table.sync()
        self._dirty.clear()


class ProfileSections(object):
    def __init__(self, defaults):
        self._defaults = defaults
        self._sections = {}

    def openSection(self, path, create=False):
        if path not in (ENGINE, CONF, PERSONAL) + _PRESETS:
            raise NotImplementedError('Not a profile setting: ' + path)
        if path not in self._sections:
            if path not in self._defaults and not create and path not in (CONF, PERSONAL):
                return None
            self._sections[path] = SettingsSection(path, self._defaults.get(path, {}))
        return self._sections[path]
