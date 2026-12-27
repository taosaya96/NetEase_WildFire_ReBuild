"""X9 animation event registry. No proprietary Havok Behavior runtime."""
# SRC: client/system/havokmanager.py, client/helper/modelfactory.py
from collections import namedtuple
ProjectLoadState = namedtuple('ProjectLoadState', 'bh_id project character cue behaviors assets')


class _BehaviorWorld(object):
    def __init__(self):
        self.onPhysicsReady = self.onFilterAnimation = None
        self.onUnloadAllAssert = None
        self.is_ticking = self.skip_tick = False
        self.enable_auto_unload_all_assets = False
        self._resources = {}

    def getLoadedResources(self):
        return tuple(sorted(self._resources))

    def filter_animation(self, *args):
        if not self.onFilterAnimation:
            raise RuntimeError('No X9 animation filter has been registered')
        return self.onFilterAnimation(*args)


_world = _BehaviorWorld()


def BehaviorWorld():
    return _world


def enableBehaviorPhysics(enable=None):
    if enable:
        raise NotImplementedError('Havok Behavior physics is not in the OSE SDK')
    return False

