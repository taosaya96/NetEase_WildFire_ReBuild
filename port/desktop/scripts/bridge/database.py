"""Single-process, byte-key profile tables for the X9 offline host.

The original BDB file format and DB environments are deliberately unsupported.
Client database names are logical labels only. No source database is opened.
The host can opt into a private append-only file inside a dedicated profile.
"""
from __future__ import absolute_import

import binascii
import os
import zlib


__version__ = 'x9-profile-1'
CAPABILITIES = 'local byte tables only, no Berkeley DB environment'
PROFILE_FILE = 'x9-local-profile-v1.bin'
_HEADER = b'X9 local profile v1\n'
# Internal API tokens, never written as Berkeley DB flag values.
DB_HASH = 'profile-hash'
DB_CREATE, DB_RDONLY, DB_TRUNCATE = 1, 2, 4


# SRC: common/cachebdb.py and client/helper/exceptionchannel.py.
class DBError(Exception):
    pass


class DBLockDeadlockError(DBError):
    pass


class DBRunRecoveryError(DBError):
    pass


class DBPageNotFoundError(DBError):
    pass


class DBPermissionsError(DBError):
    pass


class DBInvalidArgError(DBError):
    pass


class DBNotFoundError(DBError, KeyError):
    pass


class DBEnv(object):
    def __init__(self, *args, **kwargs):
        raise NotImplementedError('Berkeley DB shared locks and encrypted environments are unavailable')


def _bytes(data):
    if not isinstance(data, bytes):
        raise TypeError('Keys and values must be byte strings')
    return data


def _label(name):
    return name if isinstance(name, bytes) else name.encode('utf8')


def _record(op, pair, key, value):
    parts = [binascii.hexlify(x) for x in pair + (key, value)]
    payload = b' '.join([op] + parts)
    checksum = b'%08x' % (zlib.crc32(payload) & 0xffffffff)
    return payload + b' ' + checksum + b'\n'


class _Profile(object):
    def __init__(self, root):
        self.tables = {}
        self.path = None
        self.pending = []
        self.size = 0
        if root is None:
            return
        if (not os.path.isabs(root) or root.startswith(('\\\\', '//')) or
                not os.path.isdir(root)):
            raise ValueError('An existing local profile directory is required')
        self.path = os.path.join(os.path.realpath(root), PROFILE_FILE)
        if os.path.islink(self.path):
            raise DBPermissionsError('Profile cannot be a link')
        if os.path.exists(self.path):
            with open(self.path, 'rb') as f:
                if f.read(len(_HEADER)) != _HEADER:
                    raise DBRunRecoveryError('Unrecognized local profile')
                for line in f:
                    self._replay(line)
                self.size = f.tell()

    def _replay(self, line):
        try:
            op, filename, name, key, value, checksum = line.split(b' ')
            pair = binascii.unhexlify(filename), binascii.unhexlify(name)
            key, value = binascii.unhexlify(key), binascii.unhexlify(value)
            if line != _record(op, pair, key, value):
                raise ValueError('record checksum')
            self.apply(op, pair, key, value, loading=True)
        except (ValueError, TypeError, binascii.Error, KeyError):
            raise DBRunRecoveryError('Invalid profile record')

    def apply(self, op, pair, key=b'', value=b'', loading=False):
        if op == b'C':
            self.tables.setdefault(pair, {})
        elif op == b'P':
            self.tables[pair][key] = value
        elif op == b'D':
            del self.tables[pair][key]
        elif op == b'T':
            self.tables[pair].clear()
        elif op == b'R':
            del self.tables[pair]
        else:
            raise ValueError('Unknown operation')
        if self.path and not loading:
            self.pending.append(_record(op, pair, key, value))

    def sync(self, page_size=4096):
        if not self.pending:
            return
        if not self.size:
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0)
            fd = os.open(self.path, flags, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(_HEADER)
            self.size = len(_HEADER)
        if os.path.islink(self.path) or getattr(os.stat(self.path), 'st_nlink', 1) > 1:
            raise DBPermissionsError('Profile cannot be a link')
        with open(self.path, 'r+b', page_size) as stream:
            if stream.read(len(_HEADER)) != _HEADER:
                raise DBRunRecoveryError('Profile replaced by another file')
            stream.seek(0, 2)
            if stream.tell() != self.size:
                raise DBRunRecoveryError('Profile changed by another writer')
            stream.writelines(self.pending)
            stream.flush()
            os.fsync(stream.fileno())
            self.size = stream.tell()
            self.pending[:] = []


_profile = _Profile(None)


def configure(profile_root):
    global _profile
    if _profile.path and profile_root and os.path.dirname(_profile.path) == os.path.realpath(profile_root):
        return
    _profile.sync()
    _profile = _Profile(profile_root)


def shutdown():
    configure(None)


class DB(object):
    # SRC: common/cachebdb.py::BDB_dict, set_version, get_version.
    def __init__(self, env=None):
        if env is not None:
            raise NotImplementedError('Local profiles do not use Berkeley DB environments')
        self._profile = _profile
        self._pair = None
        self._pagesize = 4096

    def set_pagesize(self, size):
        if self._pair or not 512 <= size <= 65536 or size & (size - 1):
            raise DBInvalidArgError('Invalid profile write-buffer size')
        self._pagesize = size

    def open(self, filename, dbname, dbtype=DB_HASH, flags=0):
        if self._pair or self._profile is not _profile:
            raise DBInvalidArgError('Handle in use or profile has changed')
        if dbtype != DB_HASH or flags & ~(DB_CREATE | DB_RDONLY | DB_TRUNCATE):
            raise NotImplementedError('Only the local hash table interface is available')
        self._readonly = bool(flags & DB_RDONLY)
        if self._readonly and flags != DB_RDONLY:
            raise DBInvalidArgError('Conflicting read-only flags')
        pair = _label(filename), _label(dbname)
        if pair not in _profile.tables:
            if not flags & DB_CREATE:
                raise DBNotFoundError(pair)
            _profile.apply(b'C', pair)
        self._pair = pair
        if flags & DB_TRUNCATE:
            self.truncate()

    def _table(self, write=False):
        if self._profile is not _profile or self._pair not in self._profile.tables:
            raise DBError('Profile table unavailable or closed')
        if write and self._readonly:
            raise DBPermissionsError('Read-only profile')
        return self._profile.tables[self._pair]

    def __len__(self):
        return len(self._table())

    def __getitem__(self, key):
        return self._table()[_bytes(key)]

    def __setitem__(self, key, value):
        self._table(True)
        self._profile.apply(b'P', self._pair, _bytes(key), _bytes(value))

    def __delitem__(self, key):
        self._table(True)
        self._profile.apply(b'D', self._pair, _bytes(key))

    def __contains__(self, key):
        return _bytes(key) in self._table()

    has_key = __contains__

    def get(self, key, default=None):
        return self._table().get(_bytes(key), default)

    def keys(self):
        return list(self._table().keys())

    def values(self):
        return list(self._table().values())

    def items(self):
        return list(self._table().items())

    def truncate(self):
        count = len(self._table(True))
        self._profile.apply(b'T', self._pair)
        return count

    def remove(self, filename, dbname):
        if self._pair or self._profile is not _profile:
            raise DBInvalidArgError('Expected an unused handle')
        pair = _label(filename), _label(dbname)
        if pair not in _profile.tables:
            raise DBNotFoundError(pair)
        _profile.apply(b'R', pair)
        _profile.sync(self._pagesize)

    def sync(self):
        self._table()
        self._profile.sync(self._pagesize)

    def close(self):
        if self._pair:
            self.sync()
            self._pair = None
