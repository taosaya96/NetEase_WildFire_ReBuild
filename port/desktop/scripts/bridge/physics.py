"""Local query primitives. No collision world or entity query backend."""
CAPABILITIES = 'local cylinder only, no world queries'


class Shape(object):
    # SRC: client/helper/clientutils.py::find_combatable_entities_havok.
    # The script places the lower cap at position.y - abs(down_height).
    def create(self):
        if self.type != 'cylinder':
            raise NotImplementedError('Only local cylinders are supported')
        radius, height = float(self.radius), float(self.height)
        if not (0 < radius < float('inf') and 0 < height < float('inf')):
            raise ValueError('Invalid cylinder dimensions')
        self._cylinder = radius, height

    def contains_local(self, point):
        x, y, z = point
        radius, height = self._cylinder
        return 0 <= y <= height and x * x + z * z <= radius * radius


def _unavailable(*args, **kwargs):
    raise NotImplementedError('X9 collision and rigid body world bindings are unavailable')


# SRC: client/helper/clientutils.py and client/tw2.py.
castRay = castRayPhantomOnly = castRayRBOnly = _unavailable
getPenetrations = getPenetrationsPh = enable = _unavailable
breakEffectCallback = breakSoundCallback = clothTeleportThreshold = _unavailable
