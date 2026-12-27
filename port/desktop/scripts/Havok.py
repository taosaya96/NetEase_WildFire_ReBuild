"""Group filter field layout. Only the five accessors used by X9 scripts."""
# SRC: client/behaviordriver.py and client/icombat.py
# Field positions from hkpGroupFilter's documented bit layout.
from __future__ import absolute_import
import operator


def _field(value, mask):
    value = operator.index(value)
    if value < 0 or value > mask:
        raise ValueError('Collision filter field outside range')
    return value


def calcFilterInfo(layer, group, sub_id, dont_collide):
    return (_field(layer,31) | (_field(group,65535) << 16) |
            (_field(sub_id,31) << 5) | (_field(dont_collide,31) << 10))


def getLayerFromFilterInfo(info):
    return info & 31


def getSystemGroupFromFilterInfo(info):
    return (info >> 16) & 65535


def getSubSystemIdFromFilterInfo(info):
    return (info >> 5) & 31


def getSubSystemDontCollideWithFromFilterInfo(info):
    return (info >> 10) & 31

