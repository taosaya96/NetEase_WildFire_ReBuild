"""Offline spatial queries for the original client entity boxes."""
# SRC: helper/clientutils.py::create_entity_grid, system/havokmanager.py,
# icombat.py::init and guis/*/meleedistancetip.py.
from __future__ import division
import math
import weakref


class EntityBox(object):
    def __init__(self, entity):
        self._entity = weakref.ref(entity)
        self.camp = None
        self.filter_flag_melee_distance_tip = False
        self.stand_box_length = self.stand_model_height = 0.

    @property
    def entity(self):
        return self._entity()


class Grid(object):
    def __init__(self):
        self.on_entity_grid_ready = None
        self.boxes = set()
        self.geometry = None

    def available(self):
        return self.geometry is not None

    def create(self, cx, cz, width, depth, cell_size):
        if min(width, depth, cell_size) <= 0:
            raise ValueError('Invalid spatial bounds')
        self.destroy()
        self.geometry = cx, cz, width, depth, cell_size
        if self.on_entity_grid_ready:
            self.on_entity_grid_ready()

    def destroy(self):
        self.boxes.clear()
        self.geometry = None

    def add(self, box):
        if not self.available() or not isinstance(box, EntityBox):
            raise TypeError('An active grid and a valid EntityBox are required')
        self.boxes.add(box)

    def remove(self, box):
        self.boxes.discard(box)

    def find_entities(self, position, radius, up_height, down_height=0.):
        # A linear search keeps positions live even when the actor moves
        # without a Python update. This is a broad-phase, not a rigid body cast.
        result = []
        x,y,z = position
        for box in tuple(self.boxes):
            ent = box.entity
            if ent is None:
                self.remove(box)
                continue
            ex,ey,ez = ent.position
            if ey-y > up_height or ey-y+box.stand_model_height < -abs(down_height):
                continue
            limit = radius+box.stand_box_length*.5
            if (ex-x)**2+(ez-z)**2 <= limit**2:
                result.append(ent)
        return result

    def find_entities_in_angle(self, position, radius, yaw, degrees, up, down=0):
        x,y,z = position
        result = []
        for ent in self.find_entities(position, radius, up, down):
            dx,dz = ent.position[0]-x, ent.position[2]-z
            if dx*math.sin(yaw)+dz*math.cos(yaw) >= math.hypot(dx,dz)*math.cos(math.radians(degrees)*.5):
                result.append(ent)
        return result

    def find_entities_for_melee_distance_tip(self, position, radius, yaw, degrees, up, down, camp):
        return [ent for ent in self.find_entities_in_angle(position,radius,yaw,degrees,up,down)
                if ent.entityBox.camp != camp and ent.entityBox.filter_flag_melee_distance_tip]


_grid = Grid()


def EntityGrid():
    return _grid

