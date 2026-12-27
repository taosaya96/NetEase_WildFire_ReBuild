# -*- coding: utf-8 -*-
"""Local X9 UI bindings for original Python code, backed by Win32 and OSE."""
# SRC: guis/font.py, guis/cursor.py, guis/xnui.py and tw2.py
from __future__ import absolute_import
from collections import OrderedDict
import _x9win
import math
import os
import re
import itertools
import time
import weakref
import x9_worldgui

_fonts = {}
_font_ids = itertools.count(1)
_dirty = True
_enabled = True
_active = _hover = _captured = None
_sizes = {}
_size_times = {}
_cache_descriptions = True
_resource_interval = 0
_async_images = False
_pending_sizes = weakref.WeakSet()
_pending_ready = weakref.WeakSet()
_timelines = weakref.WeakSet()
# SRC: XAnimate starts at frame=60. The native X9 editor clock is absent
# from the Python source. Use the same default for keyed animation here.
_ui_fps = 60
_exclusive = []
_nodes = weakref.WeakValueDictionary()
_node_ids = itertools.count(1)
_layer_ids = itertools.count(1)
_frames = 0
_reported_size = False
_manual_input = False
_args = re.compile(r"""([A-Za-z_]\w*)=(?:'([^']*)'|"([^"]*)"|(\S+))""")


def _parse(text):
    result = {}
    for name, quoted, double, value in _args.findall(text):
        raw = quoted or double or value
        if value:
            try:
                raw = int(value)
            except ValueError:
                try:
                    raw = float(value)
                except ValueError:
                    pass
        result[name] = raw
    return result


def _unicode(s):
    if isinstance(s, unicode):
        return s
    return s.decode('gbk', 'replace')


# SRC: tw2.py::init / init_once_life. Keep image dimensions independent
# from the native D3D texture cache, which is owned by the render thread.
def enableGetLevelDescOptimize(enabled):
    global _cache_descriptions
    _cache_descriptions = bool(enabled)
    if not enabled:
        _sizes.clear()
        _size_times.clear()


def set_resource_cache_check_interval(seconds):
    global _resource_interval
    if seconds < 0:
        raise ValueError('negative UI resource interval')
    _resource_interval = float(seconds)


def _dimensions(image):
    import _x9draw
    now = time.time()
    if _cache_descriptions and image in _sizes:
        if not _resource_interval or now - _size_times.get(image, 0) < _resource_interval:
            return _sizes[image]
    dims = _x9draw.dimensions(image)
    if _cache_descriptions:
        _sizes[image] = dims
        _size_times[image] = now
    return dims


def asyncLoadEnable(enabled):
    global _async_images
    _async_images = bool(enabled)
    if not enabled:
        _resolve_sizes()


def _resolve_sizes():
    for node in list(_pending_sizes):
        if node.alive:
            _geometry(node)
        _pending_sizes.discard(node)
    for node in list(_pending_ready):
        if node.alive and _children_ready(node):
            _pending_ready.discard(node)
            _send(node, 300018)  # SRC: guis/xnui.py::msg_children_load_ready


def _descendants(node):
    for child in node.children:
        yield child
        for sub in _descendants(child):
            yield sub


def _within(node, parent):
    while node is not None:
        if node is parent:
            return True
        node = node.owner
    return False


def _children_ready(node):
    kinds = node.attrs.get('load_filter')
    for child in _descendants(node):
        if kinds and child.kind not in kinds:
            continue
        if child in _pending_sizes or child.attrs.get('image_missing'):
            return False
    return True


def set_loadready_filter(node, kinds):
    # SRC: guis/city/.../mallfunctionpanel.py uses 'image;scale_image'.
    node.attrs['load_filter'] = set(filter(None, kinds.split(';')))


def show_exclusive_frame(node):
    # SRC: guis/guimanager.py::visible_and_except.
    global _dirty
    if not node:
        del _exclusive[:]
    elif node.alive and node not in _exclusive:
        _exclusive.append(node)
    _dirty = True


def remove_exclusive_frame(node):
    global _dirty
    if node in _exclusive:
        _exclusive.remove(node)
        _dirty = True


class font(object):
    """Font specification and measured text cache in client pixels."""
    def __init__(self, name, size, weight=400, italic=False, underline=False,
                 shadow=False, intensity=1., edge=0, glow=0, stroke=1):
        self.name = _unicode(name)
        self.size, self.weight = int(size), int(weight)
        # SRC: guis/font.py TEXT_14h uses -400. Its original sign semantics
        # are unknown. Preserve the script value and use the GDI magnitude.
        self.draw_weight = abs(self.weight)
        self.italic, self.underline = bool(italic), bool(underline)
        self.shadow, self.intensity = shadow, intensity
        self.edge, self.glow, self.stroke = edge, glow, stroke
        self._cache = OrderedDict()
        self._id = next(_font_ids)
        _fonts[self._id] = self

    def __int__(self):
        return self._id

    def __index__(self):
        return self._id

    def measure(self, text):
        key = _unicode(text)
        dims = self._cache.pop(key, None)
        if dims is None:
            dims = _x9win.measure(self.name, self.size, self.draw_weight,
                                  self.italic, self.underline, key)
        self._cache[key] = dims
        if len(self._cache) > 512:
            self._cache.popitem(last=False)
        return dims


def font_cache_text(style, text):
    return style.measure(text)


class _MiniMap(object):
    def __init__(self):
        self.masks = {}
        self.mask_enabled = False
        self.scene = ''
        self.image = None
        self.scale = 1.
        self.panel = self.container = None
        self.enabled = True
        self.topmost = False
        self.order = 0
        self.topElementId = -1
        self.level = self.angle = 0
        self.alpha = 255
        self.iconScale = 1.
        self.center = (0.,0.)
        self.fixed = False
        self.zoom = 1.
        self.click_rect = (0,0,0,0)
        self.onClickEvent = None
        self.entityEnterCb = self.entityLeaveCb = None
        self.checkEntityEnterLeave = False
        self.hover_key = -1
        self.attached = weakref.WeakValueDictionary()
        self.entities = OrderedDict()
        self.entity_fow = {}
        self._markers = itertools.count(1)
        self._preload = False
        self._resources = set()

    def initMiniMap(self, wrapper, parent, background, icons, path, x, y,
                    outer, inner, width, height, offx, offy, message, scale):
        # SRC: guis/xnui.py::XMinimap and guis/minimap.py::init_ui.
        if self.panel is not None and self.panel.alive:
            destroy(self.panel)
        self.panel = create(wrapper,parent,'minimap',x+offx,y+offy,message,'')
        self.topElementId = int(self.panel)
        self.image_path = path.rstrip('/')
        self.background = background
        self.icons = icons
        self.resize(outer,inner,width,height,scale)
        self.setBgImage(self.image,self.zoom)
        return self.panel

    def resize(self, outer, inner, width, height, scale):
        global _dirty
        if width <= 0 or height <= 0 or scale <= 0:
            raise ValueError('invalid X9 minimap extent or scale')
        self.outer,self.inner = outer,inner
        self.scale = float(scale)
        self.panel.w,self.panel.h = int(width),int(height)
        self.panel.attrs.update(width=self.panel.w,height=self.panel.h)
        _dirty = True

    def setFixedMode(self, fixed, x=0, z=0):
        global _dirty
        self.fixed,self.center = bool(fixed),(float(x),float(z))
        _dirty = True

    def setMapLeftTopScreenPos(self, x, y):
        if self.panel is not None:
            dx,dy = self.panel.owner.absolute()
            minimap_setposition(x-dx,y-dy)

    def setTargetImage(self, image, size):
        self.target = (image,size)

    def setMaskImage(self, path, size=0):
        global _dirty
        self.mask = path
        if not self.panel:
            return
        self.panel.attrs.pop('image_mask',None)
        if path:
            dims = (size,size) if size else _dimensions(path)
            if dims:
                self.panel.attrs['image_mask'] = ((self.panel.w-dims[0])//2,
                    (self.panel.h-dims[1])//2,path,dims)
        _dirty = True

    def setMouseOffset(self, left, top, right, bottom):
        self.mouse_offset = left,top,right,bottom

    def setClickRectSize(self, left, top, right, bottom):
        self.click_rect = left,top,right,bottom

    def getClickRectSize(self):
        return self.click_rect

    def setCursorFile(self, enabled, path=''):
        self.cursor_path = path if enabled else ''

    def setBgFilter(self, filtering):
        self.bg_filter = filtering

    def getUtilCoord(self):
        # SRC: guis/minimap.py::resize_minimap passes 1 / configured scale.
        # Fixed backgrounds use bg_scale in mini_map_config_data.py. Tiled
        # maps and engine-specific zoom levels still need scene calibration.
        unit = self.zoom if self.image else 1. / self.scale
        return unit,unit

    def getCoordByPos(self, x, z):
        # Panel-local pixels. +Z faces up at 0 degrees.
        dx,dz = x-self.center[0],z-self.center[1]
        angle = math.radians(self.angle)
        sn,cs = math.sin(angle),math.cos(angle)
        sx,sy = self.getUtilCoord()
        return (self.panel.w*.5+(dx*cs+dz*sn)*sx,
                self.panel.h*.5+(dx*sn-dz*cs)*sy)

    def getPosByCoord(self, x, y):
        sx,sy = self.getUtilCoord()
        dx,dy = (x-self.panel.w*.5)/sx,(y-self.panel.h*.5)/sy
        angle = math.radians(self.angle)
        sn,cs = math.sin(angle),math.cos(angle)
        return (self.center[0]+dx*cs+dy*sn,self.center[1]+dx*sn-dy*cs)

    def enableFowMask(self, flag, path=None):
        self.mask_enabled = bool(flag)
        if path:
            self.masks[0] = path

    def setFowMaskPath(self, mode, path):
        self.masks[mode] = path

    def setBgImage(self, path, zoom):
        global _dirty
        if zoom <= 0:
            raise ValueError('invalid X9 minimap background scale')
        self.image,self.zoom = path,float(zoom)
        if self.panel:
            self.panel.attrs.update(filename=path or self.background,path=self.image_path)
            _geometry(self.panel)
        _dirty = True

    def setEntityFow(self, key, view_range, mode):
        self.entity_fow[key] = view_range,mode

    def delEntityFow(self, key):
        self.entity_fow.pop(key,None)

    def enableBatchDP(self, enabled):
        self._preload = bool(enabled)
        if self._preload:
            for path in self._resources:
                _dimensions(path)

    def addBatchResourceID(self, path):
        if path:
            self._resources.add(path)
            if self._preload:
                _dimensions(path)

    def addEntity(self, matrix, key, kind, image='', scale=1., layer=0,
                  clickable=True, extra='', extra_scale=1.):
        global _dirty
        self.entities[key] = dict(matrix=matrix,kind=kind,image=image,scale=scale,
            layer=layer,clickable=clickable,extra=extra,extra_scale=extra_scale,visible=True)
        _dirty = True

    def setEntitySamplerType(self, key, sampler):
        self.entities[key]['sampler'] = sampler

    def setEntityRenderOption(self, key, visible):
        global _dirty
        if key in self.entities:
            self.entities[key]['visible'] = bool(visible)
            _dirty = True

    def setEntityAttachedUiHandle(self, key, node):
        # SRC: MinimapHpBar reuses panels. Each attached bar has a single
        # owner and follows its local origin, including the offsets defined
        # in editor_data/ui_template/py/minimapblood.py.
        global _dirty
        old = self.attached.pop(key,None)
        if old:
            old.attrs['map_suppressed'] = True
        if node:
            for prev,bar in list(self.attached.items()):
                if bar is node:
                    del self.attached[prev]
            self.attached[key] = node
        _dirty = True

    def update_attached(self):
        if not self.attached:
            return
        visible = (self.panel and self.enabled and not self.panel.hidden and
                   (self.container is None or not self.container.hidden))
        for node in self.attached.values():
            node.attrs['map_suppressed'] = True
        if not visible:
            return
        left,top = self.panel.absolute()
        for key,entry,x,y in self.markers():
            node = self.attached.get(key)
            if node and node.alive and node.owner:
                px,py = node.owner.absolute()
                node.x,node.y = int(round(left+x-px)),int(round(top+y-py))
                node.attrs.pop('map_suppressed',None)

    def delEntity(self, key):
        global _dirty
        self.entities.pop(key,None)
        self.setEntityAttachedUiHandle(key,None)
        if self.hover_key == key:
            self.hover(-1,*get_cursor_pos())
        self.delEntityFow(key)
        _dirty = True

    def addFixedEntity(self, pos, kind, animation, image='', layer=0, scale=1.):
        key = -1-next(self._markers)
        self.addEntity(None,key,kind,image,scale,layer,False)
        self.entities[key].update(pos=tuple(pos),animation=animation)
        return key

    def delFixedEntity(self, key):
        self.delEntity(key)

    def delEntitiesOfType(self, kind):
        for key,entry in list(self.entities.items()):
            if entry['kind'] == kind:
                self.delEntity(key)

    def clearAllEntity(self):
        global _dirty
        if self.hover_key != -1:
            self.hover(-1,*get_cursor_pos())
        for node in self.attached.values():
            node.attrs['map_suppressed'] = True
        self.attached.clear()
        self.entities.clear()
        self.entity_fow.clear()
        _dirty = True

    def markers(self):
        import Math
        for key,entry in sorted(self.entities.items(),key=lambda item:item[1]['layer']):
            if not entry['visible']:
                continue
            if 'pos' in entry:
                pos = entry['pos']
            else:
                pos = Math.Matrix(entry['matrix']).applyToOrigin()
            x,y = self.getCoordByPos(pos[0],pos[2])
            if 0 <= x < self.panel.w and 0 <= y < self.panel.h:
                yield key,entry,x,y

    def clickMiniMapEntity(self, x, y):
        # SRC: guis/minimapmanager.py::click uses index zero and -1 for a miss.
        if self.panel and self.enabled and not self.panel.hidden:
            left,top = self.panel.absolute()
            l,t,r,b = self.click_rect
            for key,entry,cx,cy in reversed(list(self.markers())):
                if entry['clickable'] and -l <= x-left-cx <= r and -t <= y-top-cy <= b:
                    return (key,)
        return (-1,)

    def commands(self, left, top, alpha):
        # Draw only markers with a real texture. Unnamed indices into a
        # scene-specific atlas and .texanim definitions need their own reader.
        for key,entry,x,y in self.markers():
            for icon,scale in ((entry['image'],entry['scale']),
                               (entry['extra'],entry['extra_scale'])):
                if not icon or not icon.lower().endswith(('.wap','.png','.tga','.dds','.bmp')):
                    continue
                path = icon if icon.startswith('gui/') else self.image_path+'/'+icon.lstrip('/')
                size = _dimensions(path)
                if size and scale > 0 and self.iconScale > 0:
                    w,h = (max(1,int(round(v*scale*self.iconScale))) for v in size)
                    yield ('image',path,left+x-w*.5,top+y-h*.5,w,h,_with_alpha(0xffffffff,alpha))

    def mouse(self, message):
        if message not in (2,3) or self.onClickEvent is None:
            return False
        x,y = get_cursor_pos()
        left,top = self.panel.absolute()
        px,pz = self.getPosByCoord(x-left,y-top)
        self.onClickEvent(px,pz,message == 2)
        return True

    def hover(self, key, x, y):
        # SRC: MiniMap.on_entity_mouse_enter / on_entity_mouse_leave.
        if key == self.hover_key:
            return
        old,self.hover_key = self.hover_key,key
        if old != -1 and self.entityLeaveCb:
            self.entityLeaveCb(old,x,y)
        if key != -1 and self.hover_key == key and self.entityEnterCb:
            self.entityEnterCb(key,x,y)


_map = _MiniMap()


def minimap():
    return _map


def mappanel():
    # SRC: guis/minimap.py::set_map_to_top positions at -width-offset.
    return _anchors[8]


def minimap_setposition(x,y):
    global _dirty
    if _map.panel:
        _map.panel.x,_map.panel.y = int(x),int(y)
        _dirty = True


def enableMiniMap(enabled):
    global _dirty
    _map.enabled = bool(enabled)
    if not _map.enabled and _map.hover_key != -1:
        _map.hover(-1,*get_cursor_pos())
    _dirty = True


def setIsMiniMapContainer(node, enabled):
    global _dirty
    _map.container = node if enabled else None
    _dirty = True


def minimap_topmost(enabled):
    global _dirty
    _map.topmost = bool(enabled)
    _dirty = True


def minimap_draw_order(order):
    global _dirty
    if order not in (0,1,2,3):
        raise ValueError('invalid minimap draw order')
    _map.order = order
    _dirty = True


def getVideoModes():
    # SRC: system/appsetting.py, BigWorld.listVideoModes returns index first.
    import BigWorld
    return [(w, h, depth, index) for index,w,h,depth,_ in BigWorld.listVideoModes()]


def setVideoMode(width, height, depth, refresh, windowed, samples, widescreen):
    # SRC: system/appsetting.py::resolution_apply. OSE's resizeWindow
    # operates on the client area only. Never switch the display mode.
    global _dirty
    import BigWorld
    width,height = int(width),int(height)
    current = tuple(int(v) for v in BigWorld.windowSize())
    requested = width,height
    manual = os.environ.get('WF_X9_VISIBLE') == '1' and _manual_input
    if not windowed or not BigWorld.isVideoWindowed() or width <= 0 or height <= 0:
        print('X9: refused video mode %dx%d, windowed mode required' % requested)
        return False
    if requested != current:
        if not manual:
            print('X9: refused automatic or hidden resize to %dx%d, retaining %dx%d' %
                  (requested+current))
            return False
        BigWorld.resizeWindow(width,height)
        _dirty = True
        current = tuple(int(v) for v in BigWorld.windowSize())
        if current != requested:
            print('X9: requested window %dx%d, current window %dx%d' % (requested+current))
            return False
    # OSE's windowed resize does not set MSAA or the monitor refresh rate.
    if samples or depth != 32:
        print('X9: window %dx%d retained, no display or MSAA mode change' % current)
        return False
    return True


def get_cursor_pos():
    return _x9win.cursor()


def set_cursor_pos(x, y):
    return _x9win.cursor(int(x), int(y))


def cursor_pos(x, y):
    # SRC: guis/cursor.py::UICursor.__visible_set. The off-screen sentinel
    # must not move a Windows desktop mouse to the edge of a monitor.
    if (x, y) == (-20000, -20000):
        return get_cursor_pos()
    return set_cursor_pos(x, y)


_cursor_image = ''
_cursor_visible = True


def cursor_in_clientRect():
    x, y = get_cursor_pos()
    w, h = _x9win.state()[:2]
    return 0 <= x < w and 0 <= y < h


def cursor_show(value):
    global _cursor_visible, _dirty
    _cursor_visible = bool(value)
    _dirty = True


def cursor(name, previous=None):
    # SRC: guis/cursor.py::UICursor.set_image saves and restores an image.
    if not name:
        return wapCursor(previous or '')
    return wapCursor('cursor/' + name + '.wap')


def wapCursor(path):
    global _cursor_image, _dirty
    old = _cursor_image
    path = path.replace('\\', '/')
    _cursor_image = ('gui/' + path if path and not path.startswith('gui/') else path)
    _dirty = True
    return old


class _Node(object):
    def __init__(self, owner, name, anchor=None):
        self.handle = next(_node_ids)
        self.stack_order = next(_layer_ids)
        _nodes[self.handle] = self
        self.owner, self.name, self.anchor = owner, name, anchor
        self.children, self.wrapper = [], None
        if owner is not None:
            # SRC: editor_data/ui_template/project/loginnewmultilogindlg.py
            # stores img_tipbg before lbl_tips. The corresponding generated
            # py template creates dialog children front to back. XPanel's
            # own backImage, in contrast, is constructed first.
            if getattr(owner,'kind',None) in ('dialog','xdialog'):
                owner.children.insert(0,self)
            else:
                owner.children.append(self)
        self.x = self.y = self.w = self.h = 0
        self.hidden, self.alpha = False, 255
        self.attrs = {'flags': 0, 'scale': 100}
        self.alive = True

    def __int__(self):
        # SRC: XPanel.raise_child, XEdit.set_next use %d on get_instance().
        return self.handle

    __index__ = __int__

    def absolute(self):
        if self.anchor is not None:
            import BigWorld
            x, y = self.anchor
            return int(BigWorld.screenWidth()*x), int(BigWorld.screenHeight()*y)
        x,y = self.owner.absolute() if self.owner else (0,0)
        return self.x+x,self.y+y


# SRC: guis/xnui.py::get_anchor and LEFT_TOP ... RIGHT_TOP.
_anchors = tuple(_Node(None, 'anchor', p) for p in (
    (0,0),(.5,1),(.5,.5),(0,1),(1,1),(0,.5),(1,.5),(.5,0),(1,0)))
_side = _Node(None,'side',(1,.5))


def parent():
    return _anchors


def sidePanel():
    return _side


def ui_obj_set(node, wrapper):
    if not node.alive:
        raise ReferenceError('X9 UI object was destroyed')
    node.wrapper = wrapper


def destroy(node):
    global _dirty, _active, _hover, _captured
    _dirty = True
    if node is _active:
        _active = None
    if node is _hover:
        _hover = None
    if node is _captured:
        _captured = None
    if not node.alive:
        return
    for child in node.children[:]:
        destroy(child)
    if node.owner:
        node.owner.children.remove(node)
    node.alive = False
    _nodes.pop(node.handle, None)
    _pending_sizes.discard(node)
    _pending_ready.discard(node)
    _timelines.discard(node)
    if node is _map.container:
        _map.container = None
    if node is _map.panel:
        _map.clearAllEntity()
        _map.panel = None
        _map.topElementId = -1
        _map.onClickEvent = _map.entityEnterCb = _map.entityLeaveCb = None
        _map._resources.clear()
    remove_exclusive_frame(node)
    if node.attrs.get('style') == 'password':
        node.attrs.pop('string', None)
    # SRC: XBase.destroy sets its instance to 0. Destroying a parent also
    # releases every native child, without calling XBase.destroy on each
    # wrapper. Invalidate those wrappers so XBase.do_command's own guard
    # protects deferred callbacks such as XButton._correct_color.
    wrapper = node.wrapper
    if (wrapper is not None and hasattr(wrapper,'get_instance') and
            wrapper.get_instance() is node and hasattr(wrapper,'set_instance')):
        wrapper.set_instance(0)
    node.owner = node.wrapper = None


def enable3DGui():
    # SRC: XBase.is_xframe, XDialog.__init__, XPanel.__init__. Anchored
    # roots are X9 frames. Their layered screen projection is drawn through
    # _x9draw. Mesh overlays and spatial transitions need separate support.
    return True


def set_overlay(node, overlay):
    global _dirty
    node.attrs['overlay'] = overlay
    _dirty = True


def set_overlay_rect(node, left, top, width, height):
    global _dirty
    node.attrs['overlay_rect'] = (left,top,width,height)
    _dirty = True


def set_overlay_underlay(node, underlay):
    global _dirty
    node.attrs['underlay'] = bool(underlay)
    _dirty = True


def assoiateTopElement(node, element):
    # Original API spelling in XBase.assoiate_top_ui_element.
    global _dirty
    node.attrs['top_element'] = element
    _dirty = True


def create(wrapper, owner, name, x, y, message, arg):
    global _dirty
    if not owner.alive:
        raise ReferenceError('Cannot attach to a destroyed parent')
    node = _Node(owner, name)
    node.kind = name
    node.x, node.y = x,y
    node.wrapper = wrapper
    node.attrs.update(_parse(arg))
    # SRC: guis/xnui.py::XDialog sets visible = not use_3d. Inactive
    # preloaded X9 windows stay hidden until the owning script shows them.
    node.hidden = name == 'xdialog'
    # SRC: XBox and XBoxEx constructors pass byte alpha. XBase.set_alpha
    # subsequently uses percentages in the range 0 to 100.
    if name == 'frame' and 'alpha' in node.attrs:
        node.alpha = max(0, min(255, int(node.attrs['alpha'])))
    if _async_images and (node.attrs.get('optimizeLoad') or owner.attrs.get('optimizeLoad')) and _image(node):
        _pending_sizes.add(node)
    else:
        _geometry(node)
    _dirty = True
    return node


def _image(node):
    attrs = node.attrs
    path = attrs.get('filename','').replace('\\','/')
    if not path or path.startswith('gui/'):
        return path
    return attrs.get('path','gui').rstrip('/')+'/'+path.lstrip('/')


def _geometry(node):
    a = node.attrs
    if 'size' in a:
        pair = re.match(r'^\(\s*(\d+)\s*,\s*(\d+)\s*\)$',a['size'])
        if pair:
            a['width'],a['height'] = map(int,pair.groups())
    width, height = 0,0
    image = _image(node)
    if image:
        dims = _dimensions(image)
        a['image_missing'] = not bool(dims)
        width,height = dims or (0,0)
        a['image_extent'] = (width,height)
    else:
        a.pop('image_missing', None)
    face = _fonts.get(a.get('font_id', a.get('font')))
    if face:
        w,h = face.measure(_shown_text(node) or ' ')
        width,height = max(w,width),max(h,height)
        if node.kind in ('layout','rich_label','richedit'):
            lines = _wrap_text(node, face)
            a['lines'] = lines
            h = face.measure(' ')[1]
            a['line_height'] = h
            height = len(lines) * h + max(len(lines) - 1, 0) * int(a.get('line_space', 0))
            a['content_height'] = height
    node.w, node.h = int(a.get('width',width)), int(a.get('height',height))


def _shown_text(node):
    value = node.attrs.get('string','')
    if node.kind == 'gedit' and node.attrs.get('style') == 'password':
        return '*' * len(_unicode(value))
    return value


def _wrap_text(node, face):
    # SRC: XRichLabel / XLayout width, line_space and LoginWarning's '#r'.
    text = _unicode(_shown_text(node)).replace(u'#r', u'\n')
    width = int(node.attrs.get('width',0))
    lines = []
    for paragraph in text.split(u'\n'):
        start = 0
        while width > 0 and start < len(paragraph):
            low, high = start + 1, len(paragraph)
            while low < high:
                middle = (low + high + 1) // 2
                if face.measure(paragraph[start:middle])[0] <= width:
                    low = middle
                else:
                    high = middle - 1
            lines.append(paragraph[start:low])
            start = low
        if not paragraph or width <= 0:
            lines.append(paragraph)
    return lines


def _edit_replace(node, value):
    # SRC: XEdit's get_text, add_string, set_max_number, select_all and msg_char.
    global _dirty
    props = node.attrs
    old = _unicode(props.get('string', ''))
    start, end = props.get('selection', (len(old), len(old)))
    new = old[:start] + _unicode(value) + old[end:]
    limit = props.get('num', 0)
    if limit > 0:
        new = new[:limit]
    if props.get('style') == 'number' and new and not new.isdigit():
        return False
    if props.get('style') == 'float' and not re.match(r'^[+-]?\d*\.?\d*$', new):
        return False
    position = min(len(new), start + len(_unicode(value)))
    props['selection'] = (position, position)
    if old == new:
        return False
    props['string'] = new.encode('gbk','replace')
    _dirty = True
    _geometry(node)
    _send(node, 200012)
    return True


def _interpolate(props, key, dest, now):
    global _dirty
    motion = props.get(key)
    if motion is None:
        return dest
    start, duration, origin = motion
    t = max(0., (now - start) / duration)
    if t >= 1:
        del props[key]
        return dest
    _dirty = True
    return tuple(int(round(o + (d - o) * t)) for o,d in zip(origin, dest))


def _mask_rect(props, now):
    x,y,w,h = props.get('mask_rect', (0,0,1,1))
    return _interpolate(props, 'mask_motion', (x,y), now) + (w,h)


def _rate(props, now):
    return _interpolate(props, 'rate_motion', (props.get('rate',1000),), now)[0]


def _ease(name, t):
    # SRC: editor_data/ui_template/uiani/data/*.py uses these six curves.
    if name == 'inOutQuad':
        return 2*t*t if t < .5 else 1-2*(1-t)**2
    if name == 'outQuad':
        return 1-(1-t)**2
    if name == 'outInQuad':
        return .5-.5*(1-2*t)**2 if t < .5 else .5+.5*(2*t-1)**2
    if name == 'inOutCubic':
        return 4*t**3 if t < .5 else 1-4*(1-t)**3
    if name == 'outCubic':
        return 1-(1-t)**3
    return t


def _apply_tracks(node, frame):
    p = node.attrs
    for name,keys in p.get('tracks',{}).items():
        # Timestamps are integer frame numbers in uiani. If two keys target
        # the same frame, anim_modify_key replaces the existing key.
        before = max([k for k in keys if k <= frame] or [min(keys)])
        after = min([k for k in keys if k >= frame] or [max(keys)])
        first,last = keys[before],keys[after]
        t = (frame - before) / float(after - before) if before != after else 0.
        t = _ease(first.get('type','linear'), t)
        def value(field):
            return int(round(first[field] + (last[field]-first[field])*t))
        if name == 'coord':
            x,y = p.get('animation_origin',(0,0))
            node.x,node.y = x+value('x'),y+value('y')
        elif name == 'alpha':
            node.alpha = min(255,max(0,value('value')*255//100))
        elif name == 'scale':
            p['scale'] = max(0,value('value'))


def _tick_tracks(now):
    global _dirty
    for node in list(_timelines):
        p = node.attrs
        if not node.alive or 'anim_start' not in p:
            _timelines.discard(node)
            continue
        end = p.get('frames',0)
        at = max(0., (now-p['anim_start']) * _ui_fps)
        if end and p.get('loop'):
            at %= end
        if at >= end:
            at = end
            p.pop('anim_start')
            _timelines.discard(node)
        else:
            _dirty = True
        _apply_tracks(node,at)


def do_command(node, command, arg=''):
    global _dirty, _active, _hover, _captured
    if not node.alive:
        raise ReferenceError('X9 UI object was destroyed')
    a = _parse(arg)
    props = node.attrs
    if command == 'name':
        return node.name
    if node in _pending_sizes and command in ('get_size','get_width','get_height','dialog_get_size'):
        _geometry(node)
        _pending_sizes.discard(node)
    if command in ('get_size','dialog_get_size'):
        return node.w,node.h
    if command == 'get_width':
        return node.w
    if command == 'get_height':
        return node.h
    if command == 'layout_get_height':
        return len(props.get('lines', [])) * props.get('line_height', 0)
    if command == 'line_amount':
        return len(props.get('lines', []))
    if command == 'line_height':
        return props.get('line_height', 0)
    if command == 'get_content_height':
        return props.get('content_height', node.h)
    if command == 'edit_count':
        return len(_unicode(props.get('string','')))
    if command in ('get_absolute_coord','get_absolute_coord_scale'):
        return node.absolute()
    if command == 'is_hide':
        return node.hidden
    if command == 'get_attribute':
        return int(round(node.alpha * 100. / 255)) if a['key']=='alpha' else props.get(a['key'],0)
    if command == 'get_absolute_scale':
        return props['scale']
    if command == 'get_text':
        return props.get('string','')
    if command == 'gscroll_get_current':
        return props.get('current',0)
    if command == 'get_rate':
        return _rate(props, time.time())
    if command == 'is_active':
        return node is _active
    if command == 'is_children_load_ready':
        return _children_ready(node)
    if command in ('get_key','dialog_get_key'):
        return props.get('key',0)
    if command=='set_flags' and a.get('flags')==-1:
        return props['flags']

    _dirty = True
    if command == 'set_coord':
        node.x, node.y = a['x'],a['y']
    elif command == 'hide':
        node.hidden = bool(a['hide'])
        if node.hidden and node.kind == 'animate':
            props.pop('cycle_start',None)
        if not node.hidden and node.kind in ('gclick_animate','gclick_animate_scale'):
            props['cycle_start'] = time.time()
        if node.hidden:
            if _within(_active, node):
                current, _active = _active, None
                _send(current, 200006)  # msg_atom_hide
            if _within(_hover, node):
                _hover = None
            if _within(_captured, node):
                _captured = None
    elif command == 'raise':
        child = _nodes.get(a['child'])
        # SRC: guis/city/chatcitydlg.py::ChatCityNewDlg.init_ui raises
        # con_list, whose owner in editor_data/ui_template/py/chatcitynewdlg.py
        # is show_content. Preserve ownership and bring that branch forward.
        if child is None or child is node or not _within(child,node):
            raise ValueError('X9 raise requires a descendant')
        while child is not node:
            owner = child.owner
            owner.children.remove(child)
            owner.children.append(child)
            child = owner
    elif command == 'topmost':
        if node.owner is not None:
            node.owner.children.remove(node)
            node.owner.children.append(node)
            node.stack_order = next(_layer_ids)
    elif command == 'set_alpha':
        node.alpha = max(0,min(255,int(a['alpha']) * 255 // 100))
    elif command == 'set_name':
        node.name = a.get('name','')
    elif command == 'set_panel_angle':
        props['angle'] = a['angle'] / 100.
    elif command == 'set_state_style':
        props.setdefault('state_styles',{})[a['state']] = a['style']
    elif command == 'set_panel_filter':
        props['panel_filter'] = a
    elif command == 'set_panel_maskblur':
        props['mask_blur'] = bool(a['value'])
    elif command in ('capture_message','release_message'):
        _captured = node if command=='capture_message' else None
    elif command in ('set_panel_cap_rect','set_overlay_rect'):
        props['clip'] = a
    elif command == 'icon_path':
        # SRC: XRichLabel, XLayout, XRichEdit. Keep the icon base separate
        # from the background image path.
        props['icons'] = (a['format'], a['path'], a['speed'])
    elif command == 'set_default_color':
        props['color'] = a['color']
    elif command == 'gpanel_set_rect':
        node.x, node.y = a['X'], a['Y']
        node.w, node.h = a['width'], a['height']
        props.update(width=node.w, height=node.h)
    # SRC: guis/xnui.py::XMask.set_mask, move_mask. This moves the
    # panel's local clipping window, leaving its children in place.
    elif command == 'gclipablepanel_set_clip_rect':
        node.w, node.h = max(0,a['width']), max(0,a['height'])
        props['mask_rect'] = (a['X'], a['Y'], node.w, node.h)
        props.pop('mask_motion', None)
    elif command == 'gclipablepanel_set_dest_pos':
        now = time.time()
        x,y,w,h = _mask_rect(props, now)
        props['mask_rect'] = (a['X'], a['Y'], w, h)
        props.pop('mask_motion', None)
        if a['ttime'] > 0:
            props['mask_motion'] = (now, a['ttime'] / 1000., (x,y))
    # SRC: XMaskImage, XImageEx.set_mask and XBase.set_dialog_mask.
    # Do not replace the displayed image with its mask. An empty filename
    # clears a previously configured mask.
    elif command in ('image_set_mask','set_mask','set_panel_mask_texture'):
        if command == 'set_panel_mask_texture':
            mask = a['file'].replace('\\','/')
            if mask.endswith('/'):
                mask = ''
        else:
            mask = a['filename'].replace('\\','/')
            if mask and not mask.startswith('gui/'):
                mask = a['path'].rstrip('/')+'/'+mask.lstrip('/')
        if mask:
            props['image_mask'] = (a.get('x',0), a.get('y',0), mask, _dimensions(mask))
        else:
            props.pop('image_mask',None)
    elif command == 'set_region':
        props['image_region'] = (a['x'],a['y'],max(0,a['w']),max(0,a['h']))
    # SRC: guis/xnui.py::XProgress.set_rate passes time in milliseconds.
    elif command in ('set_rate','auto_set_rate'):
        now = time.time()
        old = _rate(props, now)
        props['rate'] = min(1000, max(0, a.get('auto_rate', a.get('rate',0))))
        props.pop('rate_motion',None)
        if a.get('totime',0) > 0:
            props['rate_motion'] = (now, a['totime'] / 1000., (old,))
    elif command in ('progress_set_horiz','set_forward','set_align','progress_set_type',
                     'set_initial_terminal_degree'):
        props.update(a)
    elif command in ('set_blinkpoint','set_max_image'):
        props[command[4:]] = a['path'].rstrip('/')+'/'+a['filename'].lstrip('/') if a['filename'] else ''
    # SRC: guis/xnui.py::XClickAnimate and XClickAnimateEx. The scaled
    # variant uses the same filename and size fields as XImageEx.
    elif command in ('gclick_animate_set_speed','gclick_animate_scale_set_speed'):
        props['speed'] = a['speed']
        props['cycle_start'] = time.time()
    elif command == 'gclick_animate_set_range':
        if a['max_frame'] >= a['min_frame']:
            props.update(a)
            props['frame'] = a['min_frame']
            props['cycle_start'] = time.time()
    # SRC: guis/xnui.py::XAnimate
    elif command == 'set_picture_frame':
        props['picture_frame'] = max(1,a['frame'])
    elif command in ('set_speed','set_frame','set_cycle'):
        props.update(a)
        if command == 'set_cycle':
            props['cycle_start'] = time.time()
            props['frame'] = 0
            node.hidden = not a['ani_cycle']
        elif command == 'set_frame' and node.kind == 'animate':
            props['cycle_start'] = time.time()
        elif command == 'set_speed' and a['speed'] >= 604800:
            props['frame'] = props.get('shown_frame', props.get('frame',0))
        elif command == 'set_speed' and 'cycle_start' in props:
            props['cycle_start'] = time.time()
    # SRC: guis/xnui.py::XScrollButton, XScrollBar and XListBox.
    elif command in ('gscroll_set_max','gscroll_set_current'):
        if 'max' in a:
            props['max'] = max(0, int(a['max']))
        current = a.get('current', props.get('current',0))
        props['current'] = min(props.get('max',100), max(0, int(current)))
    elif command == 'gscroll_set_mouse_step':
        props['mouse_step'] = a['mouse_step']
    elif command == 'gscroll_set_sensor_width':
        props['sensor_width'] = a['width']
    elif command == 'gscroll_set_region':
        props['region'] = (a['x'],a['y'],a['w'],a['h'])
    elif command == 'gscroll_resize':
        node.w, node.h = a['width'],a['height']
        props.update(width=node.w, height=node.h)
    elif command in ('disable','select_disable','set_clickable'):
        props['disable'] = not bool(a['clickable']) if command == 'set_clickable' else bool(a['disable'])
        if props['disable'] and _captured is node:
            _captured = None
    elif command == 'set_select':
        props['selected'] = bool(a['select'])
    elif command == 'select_disable_right':
        props['disable_right'] = bool(a['disable'])
    elif command == 'set_optimize_load':
        props['optimizeLoad'] = bool(a['value'])
    elif command == 'mark_children_load_dirty':
        for child in _descendants(node):
            if _image(child):
                _pending_sizes.add(child)
        _pending_ready.add(node)
        if not _async_images:
            _resolve_sizes()
    elif command == 'post_message':
        import BigWorld
        BigWorld.callback(0, lambda: _send(node, int(a['msg'])))
    # SRC: guis/xnui.py::XImageEx.set_image/set_size send the texture and
    # its target size in the same command. Recalculate before the next hit.
    elif command in ('dialog_set_color_size','dialog_set_color_bkg','resize','set_image','set_image_scale',
                     'gclick_animate_scale_set_size','set_text',
                     'set_line_space','rlabel_line_height') or command.endswith('_set_size'):
        if command == 'set_text':
            props.pop('selection',None)
        if command == 'dialog_set_color_bkg':
            props['background_colour'] = a['color']
        if command == 'set_image':
            props.pop('size',None)
        props.update(a)
        _geometry(node)
    elif command == 'clear':
        props['selection'] = (0, len(_unicode(props.get('string',''))))
        _edit_replace(node, '')
    elif command == 'add_string':
        _edit_replace(node, a['string'])
    elif command == 'set_edit_command':
        if a['cmd'] == 1:
            props['selection'] = (0,len(_unicode(props.get('string',''))))
        elif a['cmd'] == 2:
            props['select_colours'] = (a['selcolor'],a['selcolordis'])
        else:
            raise NotImplementedError('Unsupported X9 edit command %r' % a['cmd'])
    elif command == 'active':
        flag = a.get('active',a.get('value',1))
        if flag:
            _active = node
        elif _active is node:
            _active = None
    # SRC: XBase.active_ani and editor_data/ui_template/uiani/data.
    elif command in ('clear_anim','create_anim'):
        _timelines.discard(node)
        for key in ('tracks','anim_start','animation_origin','frames'):
            props.pop(key,None)
        if command == 'create_anim':
            props['frames'] = max(0,a['frames'])
    elif command in ('anim_add_key','anim_modify_key'):
        track = props.setdefault('tracks',{}).setdefault(a['track'],{})
        track[a['frame']] = a
    elif command in ('play_anim','seek_anim'):
        if command == 'play_anim':
            props['loop'] = bool(a['loop'])
            props['animation_origin'] = (node.x,node.y) if a['relative_coord'] else (0,0)
            _timelines.add(node)
        if node in _timelines:
            props['anim_start'] = time.time() - a['frame'] / float(_ui_fps)
        _apply_tracks(node,a['frame'])
    elif command == 'stop_anim':
        _timelines.discard(node)
        props.pop('anim_start',None)
    elif command == 'anim_get_fps':
        return _ui_fps
    elif command in ('button_lock_state','set_color','set_flags','enable_scroll','set_spacing','set_underline',
                     'set_button_style','set_horiz','set_label_horiz','set_label_space',
                     'gpanel_can_move','set_mode','dialog_set_autohide','layout_text_vcenter',
                     'edit_set_edge','cursor_width','cursor_blink_speed','set_line',
                     'set_image_rotation','set_image_rotate','gedit_set_max_num','set_image_gray',
                     'frame_set_color','frame_set_color2','set_top_layer','set_panel_scale','set_key'):
        props.update(a)
    else:
        raise NotImplementedError('Unsupported X9 UI command '+command)


def set_xdialog_drawsize(node, width, height):
    global _dirty
    node.w, node.h = width, height
    node.attrs.update(width=width, height=height)
    _dirty = True


def enableUI(value=None):
    global _enabled,_dirty
    if value is not None:
        _enabled = bool(value)
        _dirty = True
    return _enabled


def _visible(node, parent_alpha):
    if node.hidden or not node.alive or not node.alpha or node.attrs.get('map_suppressed'):
        return
    alpha = (parent_alpha * node.alpha) // 255
    if not alpha:
        return
    if node.owner is not None and node.owner.anchor is not None:
        # SRC: XBase.get_visible and GuiManager.on_ui_visible_changed.
        # A managed panel may override visibility, or replace its native
        # root. During an animated hide the panel is drawn until completion.
        wrapper = node.wrapper
        if wrapper is not None and hasattr(type(wrapper),'get_instance'):
            if wrapper.get_instance() is not node:
                return
            if (not getattr(wrapper,'hiding',False) and hasattr(type(wrapper),'get_visible')
                    and not wrapper.get_visible()):
                return
    if node.anchor is None:
        yield node,alpha
    for child in node.children:
        for entry in _visible(child,alpha):
            yield entry


def _screen():
    if _enabled:
        _map.update_attached()
        # SRC: XBase.set_top_layer and GuiManager.create_ui give sort IDs
        # to roots in different anchors. Child order remains hierarchical.
        roots = [node for anchor in _anchors+(_side,) if anchor.alive and not anchor.hidden
                 for node in anchor.children]
        roots.sort(key=lambda n:(n.attrs.get('sortID',0),n.stack_order))
        if _map.panel is not None and _map.panel in roots:
            # SRC: guis/minimap.py defines FIRST, AFTER_BOUND_PANEL, LAST
            # and BEFORE_BOUND_PANEL. The map's anchor is independent.
            roots.remove(_map.panel)
            bound = _map.container
            if _map.enabled and (bound is None or (bound.alive and not bound.hidden)):
                if _map.topmost or _map.order == 2:
                    roots.append(_map.panel)
                elif _map.order in (1,3) and bound in roots:
                    roots.insert(roots.index(bound)+(_map.order==1),_map.panel)
                else:
                    roots.insert(0,_map.panel)
        for node in roots:
            for item in _visible(node,node.owner.alpha):
                if not _exclusive or any(_within(item[0], root) for root in _exclusive):
                    yield item


def _image_frame(path, state):
    if not state or not path.lower().endswith('.wap'):
        return path
    return path[:-4]+'.x9f%d.dds'%state


def _animation_frame(node, image, now, completed):
    global _dirty
    p = node.attrs
    current = max(0,int(p.get('frame',0)))
    if not image.lower().endswith('.wap') or 'cycle_start' not in p or p.get('image_missing'):
        return current
    # Probe only the frames the clock reaches. At the end of the first
    # cycle, find the last valid index even if an update skipped a frame.
    speed = p.get('speed',0)
    if node.kind == 'animate':
        # SRC: XAnimate.pause and guis/loadingui.py::ani_loading. A speed
        # of zero selects the supplied frame rate.
        if speed >= 604800:
            return current
        interval = speed if speed > 0 else 1. / p.get('picture_frame',_ui_fps)
    else:
        # XClickAnimate sends integral speeds. Treat one unit as a frame
        # at the UI clock rate until X9's native timebase is confirmed.
        interval = max(1,speed) / float(_ui_fps)
    elapsed = int(max(0.,now - p['cycle_start']) / interval)
    first = max(0,p.get('min_frame',0))
    frame = max(first,current) + elapsed
    last = p.get('max_frame')
    if p.get('cycle_image') != image:
        p['cycle_image'] = image
        p.pop('last_frame',None)
    if 'last_frame' not in p and frame:
        probe = min(4096,frame,last if last is not None else frame)
        if probe >= 4096 or not _dimensions(_image_frame(image,probe)):
            low,high = 0,probe
            while low+1 < high:
                mid = (low + high) // 2
                if _dimensions(_image_frame(image,mid)):
                    low = mid
                else:
                    high = mid
            p['last_frame'] = low
    if 'last_frame' in p:
        last = min(last,p['last_frame']) if last is not None else p['last_frame']
    if last is not None:
        first = min(first,last)
        count = last-first+1
        cycles = p.get('ani_cycle',-1)
        if cycles > 0 and frame-first >= cycles*count:
            p['frame'] = p['shown_frame'] = last
            p.pop('cycle_start',None)
            completed.append(node)
            return last
        frame = first + (frame-first) % count
    p['shown_frame'] = frame
    if last is None or last != first or p.get('ani_cycle',-1) > 0:
        _dirty = True
    return frame


def _scroll_thumb(node, x, y):
    # SRC: XScrollBar.init_ui reserves MOVE_BTN_H, and positions the start
    # of the scroll range at half the button's height.
    props = node.attrs
    maximum = props.get('max',100)
    rate = props.get('current',0) / float(maximum) if maximum else 0.
    if props.get('type'):
        x += node.w * rate
        y += node.h * .5
    else:
        y += node.h * rate
        x += node.w * .5
    width,height = props.get('image_extent',(node.w,node.h))
    return x - width*.5, y - height*.5, width, height


def _scroll_input(node, x, y, wheel=0):
    global _dirty
    p = node.attrs
    left, top = node.absolute()
    maximum = p.get('max',100)
    if wheel:
        desired = p.get('current',0) - (1 if wheel > 0 else -1) * p.get('mouse_step',10)
    else:
        offset,extent = (x-left,node.w) if p.get('type') else (y-top,node.h)
        desired = int(round(offset * maximum / float(max(1, extent))))
    new = max(0,min(maximum,desired))
    if new != p.get('current',0):
        p['current'] = new
        _dirty = True
        # XScrollButton.on_message reads gscroll_get_current on message 2.
        _send(node,2)


def _with_alpha(colour, alpha):
    value = int(colour) & 0xffffffff
    return (value & 0xffffff) | (((value >> 24) * alpha // 255) << 24)


def _image_transform(node):
    # SRC: XImageEx.set_rotate sends quarter turns for unmasked images.
    # Otherwise XImageEx sends tenths of a degree and two mirror bits.
    p = node.attrs
    if node is _map.panel:
        return _map.angle % 360,0
    rotate = p.get('rotate',-1)
    if rotate >= 0:
        return (rotate*90) % 360,0
    return (p.get('rotation',0) / 10.) % 360,(-1-rotate) & 3


def _draw_origin(node):
    x,y = node.absolute()
    # SRC: XCheckBox places XClickLabel at y=14; XLabel and XClickLabel
    # supply a baseline, while ID3DXFont.DrawText expects a top edge.
    # Use the nominal character height, keeping script coordinates intact.
    if node.kind in ('label','clickable_label'):
        face = _fonts.get(node.attrs.get('font_id'))
        if face:
            y -= face.size
    return x,y


def _rectangles(node, x, y, alpha):
    # SRC: XBox, XBoxEx and guis/frameui.py. Keep four border strips
    # disjoint, including at the corners, so transparency is applied once.
    w,h = node.w,node.h
    if w <= 0 or h <= 0:
        return
    p = node.attrs
    if node.kind == 'frame':
        colour = _with_alpha(p.get('color',0xffffffff),alpha)
        if p.get('type') != 'border' or w < 3 or h < 3:
            yield ('rect',x,y,w,h,colour)
        else:
            yield ('rect',x+1,y+1,w-2,h-2,_with_alpha(p['bcolor'],alpha))
            yield ('rect',x,y,w,1,colour)
            yield ('rect',x,y+h-1,w,1,colour)
            yield ('rect',x,y+1,1,h-2,colour)
            yield ('rect',x+w-1,y+1,1,h-2,colour)
    elif node.kind == 'select' and (p.get('selected') or node is _hover):
        colour = p['select' if p.get('selected') else 'selecting']
        yield ('rect',x,y,w,h,_with_alpha(colour,alpha))
    elif 'background_colour' in p:
        yield ('rect',x,y,w,h,_with_alpha(p['background_colour'],alpha))


def _intersect(rect, x, y, w, h):
    if rect is None:
        return x,y,w,h
    ax,ay,aw,ah = rect
    left,top = max(ax,x),max(ay,y)
    return left,top,max(0,min(ax+aw,x+w)-left),max(0,min(ay+ah,y+h)-top)


def _clip(node, now, cache):
    # SRC: XNumbers and XMaskPanel select a digit by moving the child
    # texture underneath a fixed mask. Each mask is in its own local space.
    if node is None or node.anchor is not None:
        return None
    if node in cache:
        return cache[node]
    clip = _clip(node.owner, now, cache)
    p = node.attrs
    if node is _map.panel:
        x,y = node.absolute()
        clip = _intersect(clip,x,y,node.w,node.h)
    if 'mask_rect' in p:
        x,y = node.absolute()
        dx,dy,w,h = _mask_rect(p, now)
        clip = _intersect(clip,x+dx,y+dy,w,h)
    if 'image_mask' in p:
        dx,dy,path,dims = p['image_mask']
        if dims:
            # Rectangular extent only. A nonrectangular texture mask also
            # needs per-pixel alpha sampling in the native renderer.
            x,y = node.absolute()
            clip = _intersect(clip,x+dx,y+dy,dims[0],dims[1])
    if 'image_region' in p:
        x,y = node.absolute()
        dx,dy,w,h = p['image_region']
        clip = _intersect(clip,x+dx,y+dy,w,h)
    if node.kind == 'gprogress':
        rate = _rate(p, now)
        if rate < 1000:
            x,y = node.absolute()
            w,h = node.w,node.h
            if p.get('horiz',1):
                w = node.w * rate // 1000
                if not p.get('forward',1):
                    x += node.w - w
            else:
                h = node.h * rate // 1000
                if not p.get('forward',1):
                    y += node.h - h
            clip = _intersect(clip,x,y,w,h)
    cache[node] = clip
    return clip


def _commands():
    global _reported_size
    import _x9draw
    rects = hasattr(_x9draw, 'supports_rect') and _x9draw.supports_rect()
    clips = hasattr(_x9draw, 'supports_clip') and _x9draw.supports_clip()
    transforms = hasattr(_x9draw, 'supports_transform') and _x9draw.supports_transform()
    _resolve_sizes()
    now,cache,previous = time.time(),{},None
    _tick_tracks(now)
    completed = []
    roots = {}
    current = None
    if hasattr(_x9draw,'viewport'):
        view_w,view_h = _x9draw.viewport()
    else:
        view_w,view_h = 0,0
    result = []
    if _enabled:
        for command in x9_worldgui.commands():
            if command[0] == 'text' and command[-1] < 0:
                command = command[:-1] + (abs(command[-1]),)
            result.append(command)
    for node,alpha in _screen():
        if not _reported_size:
            if node.owner.anchor is not None or current is None:
                current = type(node.wrapper).__name__
            roots[current] = roots.get(current,0) + 1
        x,y = _draw_origin(node)
        p = node.attrs
        if node is _map.panel:
            alpha = alpha*max(0,min(255,int(_map.alpha)))//255
        clip = _clip(node, now, cache)
        if clip is not None:
            if not clip[2] or not clip[3]:
                continue
            if node.w and node.h and node.kind != 'gscroll' and not (transforms and _image_transform(node)[0]):
                visible = _intersect(clip,x,y,node.w,node.h)
                if not visible[2] or not visible[3]:
                    continue
        if clips and clip != previous:
            result.append(('clip',) + (clip or ()))
            previous = clip
        if rects:
            result.extend(_rectangles(node,x,y,alpha))
        image = _image(node)
        if node.kind == 'gprogress' and p.get('max_image') and _rate(p,now) == 1000:
            image = p['max_image']
        if node.kind == 'selectex' and (p.get('selected') or node is _hover):
            choice = 'selectedfilename' if p.get('selected') else 'selectingfilename'
            if p.get(choice):
                image = p.get('path','gui').rstrip('/') + '/' + p[choice].lstrip('/')
        if image:
            state = max(0,int(p.get('frame',0)))
            if node.kind in ('animate','gclick_animate','gclick_animate_scale'):
                state = _animation_frame(node,image,now,completed)
            elif node.kind in ('text_button','clickable_image'):
                if p.get('disable'):
                    state = 3
                elif p.get('lock_state',-1) >= 0:
                    state = p['lock_state']
                elif node is _hover:
                    state = 2 if node is _captured else 1
            target = _image_frame(image,state)
            if state and _dimensions(target):
                image = target
            width,height = node.w,node.h
            if node.kind == 'gscroll':
                x,y,width,height = _scroll_thumb(node,x,y)
            elif p.get('scale',100) != 100:
                width,height = width*p['scale']//100,height*p['scale']//100
                if width <= 0 or height <= 0:
                    continue
            tint = p.get('color',0xffffffff) if node.kind in ('image','scale_image') else 0xffffffff
            command = ('image',image,x,y,width,height,_with_alpha(tint,alpha))
            if transforms:
                angle,mirror = _image_transform(node)
                if angle or mirror:
                    command += (angle,mirror)
            result.append(command)
        if node is _map.panel:
            result.extend(_map.commands(x,y,alpha))
        text = _shown_text(node)
        face = _fonts.get(p.get('font_id', p.get('font')))
        if text and face:
            width,height = face.measure(text)
            if node.kind=='text_button':
                x += (node.w-width)//2
                y += (node.h-height)//2
            color = _with_alpha(p.get('color',0xffffffff),alpha)
            if 'lines' in p:
                first = max(0, int(p.get('line',0)))
                for line in p['lines'][first:]:
                    result.append(('text',line,x,y,node.w+2,p['line_height']+2,
                                   color,face.name,face.size,face.draw_weight))
                    y += p['line_height'] + p.get('line_space',0)
                continue
            result.append(('text',_unicode(text),x,y,max(node.w,width)+2,
                           max(node.h,height)+2,color,face.name,face.size,face.draw_weight))
    if previous is not None:
        result.append(('clip',))
    # Handlers can destroy or reorder controls and start the next animation.
    for node in completed:
        _send(node,200010)  # SRC: XAnimate.on_message, msg_ani_completed
    if _cursor_visible and _cursor_image and cursor_in_clientRect() and _dimensions(_cursor_image):
        x, y = get_cursor_pos()
        result.append(('image', _cursor_image, x, y, 0, 0, 0xffffffff))
    # Keep geometry in client coordinates. Discard only draws provably
    # outside the viewport, and scissor updates with no draw between.
    if view_w > 0 and view_h > 0:
        visible = []
        wanted = active = ('clip',)
        for row in result:
            if row[0] == 'clip':
                wanted = row
                continue
            at = 1 if row[0] == 'rect' else 2
            x,y,w,h,colour = row[at:at+5]
            if not (colour >> 24):
                continue
            rotated = row[0] == 'image' and len(row) == 9 and row[7]
            if not rotated and (x >= view_w or y >= view_h or (w and x+w <= 0) or (h and y+h <= 0)):
                continue
            if active != wanted:
                visible.append(wanted)
                active = wanted
            visible.append(row)
        if active != ('clip',):
            visible.append(('clip',))
        if not _reported_size and len(result) >= 256:
            _reported_size = True
            counts = {}
            for row in visible:
                counts[row[0]] = counts.get(row[0],0)+1
            print('X9 UI frame: nodes=%d raw=%d visible=%d types=%s roots=%s' %
                  (sum(roots.values()), len(result), len(visible), counts,
                   sorted(roots.items(),key=lambda item:-item[1])[:24]))
        return visible
    return result


def flush():
    global _dirty,_frames
    moving_map = _map.panel and _map.enabled and not _map.panel.hidden and _map.entities
    if not _dirty and not x9_worldgui._roots and not moving_map:
        return
    import _x9draw
    _dirty = False
    try:
        commands = _commands()
        _x9draw.set_frame(commands)
    except Exception:
        _dirty = True
        raise
    _frames += 1
    return len(commands)


def _hit(x,y):
    _resolve_sizes()
    now,cache = time.time(),{}
    for node,alpha in reversed(list(_screen())):
        if node.attrs.get('disable'):
            continue
        if node.kind not in ('gedit','clickable_image','clickable_label','text_button','gscroll','select','selectex',
                             'gclick_animate','gclick_animate_scale','minimap'):
            continue
        clip = _clip(node,now,cache)
        if clip is not None:
            cx,cy,cw,ch = clip
            if not (cx <= x < cx+cw and cy <= y < cy+ch):
                continue
        left,top = _draw_origin(node)
        width,height = node.w,node.h
        if node.kind == 'gscroll':
            if 'region' in node.attrs:
                rx,ry,width,height = node.attrs['region']
                left,top = left+rx,top+ry
            elif node.attrs.get('type'):
                height = max(height,node.attrs.get('sensor_width',0))
            else:
                width = max(width,node.attrs.get('sensor_width',0))
        if left <= x < left+width and top <= y < top+height:
            return node


def _send(node, message):
    if node and node.alive and node.wrapper is not None:
        if node is _map.panel and message in (2,3):
            return _map.mouse(message)
        node.wrapper.on_message(message)
        return True
    return False


def handleMouseEvent(dx,dy,dz):
    global _hover,_dirty
    if _cursor_image and _cursor_visible:
        _dirty = True
    x,y = get_cursor_pos()
    current = _hit(x,y)
    if _map.panel is not None:
        marker = -1
        if current is _map.panel and _map.checkEntityEnterLeave:
            marker = _map.clickMiniMapEntity(x,y)[0]
        _map.hover(marker,x,y)
    if _captured and _captured.kind == 'gscroll':
        _scroll_input(_captured,x,y)
    elif dz and current and current.kind == 'gscroll':
        _scroll_input(current,x,y,dz)
    if current is not _hover:
        old,_hover = _hover,current
        _dirty = True
        _send(old,1)
        _send(_hover,0)
    return current is not None or _captured is not None


def handleKeyEvent(down,key,vk,mods):
    global _captured,_dirty,_manual_input
    if down and os.environ.get('WF_X9_VISIBLE') == '1':
        _manual_input = True
    # SRC: keys.py + guis/xnui.py::XClick.on_message. Click dispatch
    # requires the press/release pair and the script's own click locker.
    if key not in (256,257):
        return _edit_key(key) if down and _active is not None else False
    handleMouseEvent(0,0,0)
    right = key==257
    _dirty = True
    if down:
        if right and _hover and _hover.attrs.get('disable_right'):
            return False
        _captured = _hover
        if not right and _captured and _captured.kind == 'gscroll':
            _scroll_input(_captured,*get_cursor_pos())
            return True
        return _send(_captured,4 if right else 2)
    target = _captured
    _captured = None
    return _send(target,5 if right else 3)


def handleCharEvent(char):
    # Only an explicitly focused local edit consumes an event from the client.
    if not _active or _active.kind not in ('gedit','richedit'):
        return False
    if isinstance(char, int):
        char = unichr(char)
    if not char or ord(char[0]) < 32:
        return False
    return _edit_replace(_active, char)


def _edit_key(key):
    # SRC: client/keys.py and guis/xnui.py::XEdit.on_message.
    if _active.kind not in ('gedit','richedit'):
        return False
    dispatch = {1:200011, 15:200010, 28:200009, 156:200009, 200:200014, 208:200015}
    if key in dispatch:
        return _send(_active, dispatch[key])
    props = _active.attrs
    size = len(_unicode(props.get('string','')))
    start,end = props.get('selection',(size,size))
    if key in (14,211):  # backspace / delete
        if start == end:
            if key == 14:
                start = max(0, start - 1)
            else:
                end = min(size, end + 1)
        props['selection'] = (start,end)
        return _edit_replace(_active, '')
    positions = {199:0, 207:size, 203:max(0,start-1), 205:min(size,end+1)}
    if key in positions:
        pos = positions[key]
        props['selection'] = (pos,pos)
        return True
    return False


def _entries(path, is_dir):
    import ResMgr
    section = ResMgr.openSection(path)
    if section is None:
        return []
    return sorted(k for k in section.keys()
                  if bool(ResMgr.isDir(path.rstrip('/') + '/' + k)) == is_dir)


def listDirs(path):
    return _entries(path, True)


def listFiles(path):
    return _entries(path, False)

