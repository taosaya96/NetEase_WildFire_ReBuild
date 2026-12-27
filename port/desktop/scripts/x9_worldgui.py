# -*- coding: utf-8 -*-
"""World-space image and label roots for the original xngui wrappers."""
from __future__ import absolute_import
import math
import sys

_roots = []
_installed = None


def _add_root(obj, *args):
    if not isinstance(obj, WorldSpaceGUI):
        return _native_add(obj, *args)
    if obj not in _roots:
        _roots.append(obj)
        _invalidate()


def _del_root(obj, *args):
    if not isinstance(obj, WorldSpaceGUI):
        return _native_del(obj, *args)
    if obj in _roots:
        _roots.remove(obj)
        _invalidate()


def _all_roots():
    return list(_native_roots()) + _roots


def _invalidate():
    ui = sys.modules.get('C_ui')
    if ui is not None:
        ui._dirty = True


def _input_bridge(handler, constructor, cursor, key=False):
    # SRC: client/logic/fsmgame.py::{handle_mouse_event, handle_key_event}
    # calls GUI after C_ui declines an event. Ashes requires a single typed
    # object. Preserve direct native callers and their event identity.
    def forward(*args):
        if len(args) != 3:
            return handler(*args)
        if key:
            # SRC: lib/input/input.hpp and lib/input/py_input.cpp::pyNew.
            # Zero means initial press and -1 means release. X9 already
            # consumed VK at the C_ui boundary. GUI supplies no character.
            down, code, mods = args
            event = constructor(int(code), 0 if down else -1, int(mods), None,
                                cursor().position)
        else:
            dx, dy, dz = args
            event = constructor(int(dx), int(dy), int(dz), cursor().position)
        return handler(event)
    return forward


def install():
    # Native GUI.addRoot accepts only OSE SimpleGUIComponent instances.
    # Forward native objects unchanged and manage X9 roots in our draw layer.
    global _installed, _native_add, _native_del, _native_roots
    import GUI
    if _installed is GUI:
        return
    _native_add, _native_del, _native_roots = GUI.addRoot, GUI.delRoot, GUI.roots
    GUI.WorldSpaceGUI, GUI.WorldLabelGUI = WorldSpaceGUI, WorldLabelGUI
    GUI.addRoot, GUI.delRoot, GUI.roots = _add_root, _del_root, _all_roots
    import BigWorld
    GUI.handleMouseEvent = _input_bridge(GUI.handleMouseEvent, BigWorld.MouseEvent, GUI.mcursor)
    GUI.handleKeyEvent = _input_bridge(GUI.handleKeyEvent, BigWorld.KeyEvent, GUI.mcursor, key=True)
    _installed = GUI


def _pixel(value):
    return max(0, min(255, int(value)))


class WorldSpaceGUI(object):
    # SRC: guis/xngui.py::XEObject, XEImage, getLogo and setAlphaConfig.
    source = None
    biasPos = (0., 0., 0.)
    screenOffset = (0., 0.)
    size = (0., 0.)
    visible = True
    infront = False
    colour = (255, 255, 255, 255)
    horizontalAnchor = 'CENTER'
    verticalAnchor = 'CENTER'
    maxDistance = 0.
    fadeStart = fadeEnd = minAlpha = 0.
    zoff = vertexZoff = 0.
    edgeColor = spacing = 0
    texture = None
    angle = 0
    tiled = False
    tileWidth = tileHeight = 0
    materialFX = 'BLEND'
    filterType = 'LINEAR'
    syncDraw = False

    def __init__(self, textureName=''):
        self.textureName = textureName
        self.shaders = {}

    def addShader(self, shader, name):
        self.shaders[name] = shader

    def delShader(self, shader):
        for key, value in list(self.shaders.items()):
            if value is shader:
                del self.shaders[key]

    def setTexture(self, path, priority):
        self.textureName = path
        self.priority = priority
        self.texture = None

    def getTexture(self):
        return self.texture if self.texture is not None else self.textureName

    def rotateAngle(self, angle):
        self.angle = angle

    def _draw(self, x, y, colour):
        import C_ui
        path = self.textureName
        if not path or path == 'gui/':
            return
        w, h = self.size
        if not w or not h:
            extent = C_ui._dimensions(path)
            if not extent:
                return
            w, h = extent
        x, y = self._origin(x, y, w, h)
        return ('image', path, x, y, w, h, colour)

    def _origin(self, x, y, w, h):
        left = {'LEFT': 0, 'CENTER': .5, 'RIGHT': 1}[self.horizontalAnchor]
        top = {'TOP': 0, 'CENTER': .5, 'BOTTOM': 1}[self.verticalAnchor]
        return (x + self.screenOffset[0] - left * w, y + self.screenOffset[1] - top * h)

    def _colour(self, distance):
        r, g, b, alpha = self.colour
        if self.fadeEnd > self.fadeStart and distance > self.fadeStart:
            ratio = min(1., (distance - self.fadeStart) / (self.fadeEnd - self.fadeStart))
            alpha *= 1 - ratio * (1 - self.minAlpha)
        for shader in self.shaders.values():
            alpha *= getattr(shader, 'alpha', 1.)
        return (_pixel(alpha) << 24) | (_pixel(r) << 16) | (_pixel(g) << 8) | _pixel(b)


class WorldLabelGUI(WorldSpaceGUI):
    # SRC: guis/xngui.py::XELabel.create and the text/fontid properties.
    def __init__(self, text, font):
        super(WorldLabelGUI, self).__init__()
        self.text, self.fontid = text, font
        self.filterType = 'POINT'
        self.syncDraw = True

    def _draw(self, x, y, colour):
        import C_ui
        if not self.text or not self.fontid:
            return
        face = C_ui._fonts.get(int(self.fontid))
        if not face:
            return
        text = C_ui._unicode(self.text)
        w, h = face.measure(text)
        x, y = self._origin(x, y, w, h)
        return ('text', text, x, y, w + 2, h + 2, colour, face.name, face.size, face.weight)


def commands():
    # SRC: OSE lib/camera/base_camera.cpp, projection_access.cpp and
    # script_math.cpp. Camera.matrix is the view matrix and fov is vertical.
    items = [item for item in _roots if item.visible and item.source is not None]
    if not items:
        return []
    import BigWorld
    import Math
    camera = BigWorld.camera()
    projection = BigWorld.projection()
    if camera is None or projection is None:
        return []
    view = Math.Matrix(camera.matrix)
    width, height = BigWorld.screenWidth(), BigWorld.screenHeight()
    if not width or not height or not 0 < projection.fov < math.pi:
        return []
    focal = height * .5 / math.tan(projection.fov * .5)
    batch = []
    for item in items:
        pos = Math.Matrix(item.source).applyToOrigin()
        world = tuple(pos[i] + item.biasPos[i] for i in range(3))
        x, y, z = view.applyPoint(world)
        if z <= projection.nearPlane or z >= projection.farPlane:
            continue
        distance = math.sqrt(x*x + y*y + z*z)
        if item.maxDistance > 0 and distance > item.maxDistance:
            continue
        colour = item._colour(distance)
        if not (colour >> 24):
            continue
        px, py = width * .5 + x * focal / z, height * .5 - y * focal / z
        command = item._draw(px, py, colour)
        if command and command[2] + command[4] > 0 and command[3] + command[5] > 0:
            if command[2] < width and command[3] < height:
                batch.append(((bool(item.infront), -z - item.zoff - item.vertexZoff), command))
    return [cmd for key, cmd in sorted(batch, key=lambda pair: pair[0])]
