"""Win32 development profile. No uploads, external devices or third-party SDK."""
from __future__ import absolute_import
import os
import sys

# SRC: client/tw2.py::init and fini, helper/exceptionchannel.py
settings = {'keys':set(), 'message_interval':None, 'focus':False,
            'background_fps':False, 'chat':None, 'capture':False}
disabled = set()


def unavailable(feature):
    if feature not in disabled:
        print 'X9: unavailable in local profile:',feature
        disabled.add(feature)
    return False


def set_option(name, value):
    old = settings.get(name)
    settings[name] = value
    return old


def focus(allowed):
    # Never bring a hidden diagnostic window to the foreground.
    return set_option('focus',bool(allowed))


def key_filter(key,enabled):
    if enabled:
        settings['keys'].add(key)
    else:
        settings['keys'].discard(key)


def local_error(identifier, trace):
    # Log only the identifier. The original report includes local variables.
    # sys.exc_info is not guaranteed to hold the original traceback here.
    print 'X9: script error',identifier
    return False


def install():
    import BigWorld as bw
    import _x9win
    import Physics
    import Sound
    import Pixie
    # SRC: system/appsetting.py::apply_DrawLevel uses the X9 quality scale.
    if not hasattr(Pixie, 'globalDrawLevel'):
        def draw_level(value):
            set_option('particle_draw_level', int(value))
            return unavailable('global particle quality')
        Pixie.globalDrawLevel = draw_level
    bw.postScriptError = local_error
    # SRC: tw2.init requests the X9 low-memory texture watcher even on
    # developer builds. Keep the native API for all other watcher names.
    write_watcher = bw.setWatcher
    def set_watcher(path, value):
        if path == 'Memory/enableReduceTexMem':
            return unavailable(path)
        return write_watcher(path, value)
    bw.setWatcher = set_watcher
    import x9_spaces
    x9_spaces.install()
    bw.canLostFocus = focus
    bw.cameraBindPlayer = lambda bind: set_option('follow_player',bool(bind))
    bw.isWindows64Bit = lambda: os.environ['WF_X9_OS_DESC']=='Windows 64-Bit'
    bw.primaryDisplaySize = _x9win.desktop
    bw.openApp = lambda visible: _x9win.show(bool(visible))
    bw.getScreenState = _x9win.state
    bw.limitBackgroundFPS = lambda value: set_option('background_fps', bool(value))
    bw.changeFilterKey = key_filter
    # SRC: OSE lib/input/input.cpp registers a fixed foreground raw
    # mouse. X9's optional runtime switch is absent in this client.
    if not hasattr(bw, 'enableRawMouse'):
        def request_raw_mouse(value):
            set_option('raw_mouse_requested', bool(value))
            return unavailable('switching native raw input mode')
        bw.enableRawMouse = request_raw_mouse
    bw.regHotKey = bw.unregHotKey = lambda *args: unavailable('global screenshot keys')
    bw.registerMailslot = lambda name: unavailable('external capture messages')
    bw.messageSendInterval = lambda value: set_option('message_interval',float(value))
    # SRC: effect/foottrigger.py::setFootSoundTag supplies the material
    # index and label pairs. Retain that lookup even with audio disabled.
    if not hasattr(bw, 'footSoundTag'):
        def material_tags(*pairs):
            settings['foot_materials'] = dict(pairs)
        bw.footSoundTag = material_tags
    bw.initChatBox = lambda pattern,root,font: set_option('chat',(pattern,root,font))
    bw.ccShutdown = lambda: set_option('capture',False)
    # Screen-space widgets are installed separately by x9_worldgui.
    Physics.enable = lambda: False
    # SRC: helper/clothmgr.py. OSE does not include Havok Cloth.
    Physics.enableClothWorld = lambda value: unavailable('cloth physics') if value else False
    Physics.clothSimulateDistance = lambda value: set_option('cloth_distance',float(value))
    Physics.clothTeleportThreshold = lambda value: set_option('cloth_teleport',float(value))
    Sound.setMusicContinue = lambda: unavailable('sound playback')
    Sound.playSimple = lambda *args: unavailable('sound playback')

