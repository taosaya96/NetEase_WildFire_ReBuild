"""Local view-range tracking. Map occlusion still requires X9 scene data."""
# SRC: client/effect/fogofwar.py
import math


class Fog(object):
    def __init__(self):
        self.views = {}
        self.visibility = {}
        self.on_state = self.on_mist = None
        self.enabled = self.locked = False
        self.camp, self.focus = -1, None
        self.area = (0,0,0,0)
        self.back = self.mist = False
        self.mode = 0

    def setStateChangeCallback(self, fn):
        self.on_state = fn

    def setMistStateChangeCallback(self, fn):
        self.on_mist = fn

    def setBattleArea(self, *bounds):
        self.area = bounds

    def enableBackViewType(self, enabled):
        self.back = bool(enabled)

    def enableMist(self, enabled):
        self.mist = bool(enabled)

    def setPlayerCamp(self, camp):
        self.camp = camp

    def setFocus(self, matrix):
        self.focus = matrix

    def enableFowTexCulling(self, flag):
        self.cull_texture = bool(flag)

    def setMultiThread(self, flag):
        # The local visibility query runs synchronously on the game thread.
        self.threading_requested = bool(flag)
        return False

    def enableHighQualityFow(self, flag):
        self.high_quality_requested = bool(flag)
        return False

    def setFowUpdateMode(self, mode):
        self.mode = mode

    def setEnable(self, flag):
        self.enabled = bool(flag)
        self.forceUpdateFow()

    def lockVisibilityChange(self, flag):
        self.locked = bool(flag)
        if not flag:
            self.forceUpdateFow()

    def clearFowEntities(self):
        self.views.clear()
        self.visibility.clear()

    def entityEntered(self, matrix, entity_id, camp, limits, flags, fixed, *opts):
        self.views[entity_id] = matrix, camp, limits, flags, fixed

    def entityLeaved(self, entity_id, fixed=False):
        self.views.pop(entity_id, None)
        self.visibility.pop(entity_id, None)

    def forceUpdateFow(self):
        if self.locked or not self.views:
            return
        import Math
        allies = [(Math.Matrix(m), r) for m,c,r,_,_ in self.views.values() if c==self.camp]
        for ent,(matrix,camp,_,_,_) in list(self.views.items()):
            visible = not self.enabled or self.camp == camp
            if not visible:
                dest = Math.Matrix(matrix).translation
                for src,(distance,reverse,angle,height) in allies:
                    dx,dz = dest.x-src.translation.x,dest.z-src.translation.z
                    radius = math.hypot(dx,dz)
                    front = dx*math.sin(src.yaw)+dz*math.cos(src.yaw)
                    limit = distance
                    if self.back and angle >= 0 and front < radius*math.cos(math.radians(angle*.5)):
                        limit = reverse
                    if radius <= limit:
                        visible = True
                        break
            state = 2 if visible else 0
            if self.visibility.get(ent) != state:
                self.visibility[ent] = state
                if self.on_state is not None:
                    self.on_state(ent,state)


_current = Fog()


def fow():
    return _current

