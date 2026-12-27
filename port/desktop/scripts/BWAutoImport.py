# -*- coding: utf-8 -*-
"""Early X9 setup in 14.4.1's bw_site.py, before original entity classes."""
import os
import sys


def denied(*args, **kwargs):
    raise IOError("Network access is disabled in the local client project")


def offline():
    # SRC: client/account.py probes update endpoints as soon as it is imported.
    # In this offline build even the import-time requests must stay local.
    class OfflineSocket(object):
        __init__ = close = accept = bind = connect = connect_ex = fileno = denied
        listen = getpeername = getsockname = getsockopt = setsockopt = denied
        sendall = setblocking = settimeout = gettimeout = shutdown = ioctl = denied

    low = sys.modules['_socket'] = type(sys)('_socket')
    low.error = low.gaierror = low.herror = low.timeout = IOError
    low.socket = OfflineSocket
    # Winsock2.h constants used by the CPython 2.7 socket wrapper.
    low.AF_INET, low.AF_INET6, low.SOCK_STREAM, low.SOCK_DGRAM = 2, 23, 1, 2
    for name in ('getaddrinfo','gethostbyname','gethostname','gethostbyaddr',
                 'getnameinfo','gethostbyname_ex'):
        setattr(low, name, denied)
    select = sys.modules['select'] = type(sys)('select')
    select.select, select.error = denied, IOError
    import BigWorld
    BigWorld.connect = denied
    # SRC: helper/exceptionchannel.py::init_config. Metadata is local only.
    metadata = {}
    BigWorld.setResVersion = lambda value: metadata.update(version=value)
    BigWorld.setDmpUserData = metadata.update
    BigWorld._x9_local_metadata = metadata
    # SRC: helper/hijack.py. Retain the game's handler only. This profile
    # does not subscribe to, intercept or collect desktop/background input.
    def register_local_handler(fn):
        if fn is not None and not callable(fn):
            raise TypeError('Expected a message callback')
        BigWorld._x9_background_handler = fn
    BigWorld.set_bg_msg_check = register_local_handler
    BigWorld.getChildrenUnordered = lambda node: tuple(c.wrapper for c in node.children if c.wrapper is not None)
    # SRC: account.py:90 uses an empty local HeadCode setting in dev builds.
    settings = {'HeadCode': ''}
    BigWorld.getUpdateSetting = lambda key, default='': settings.get(key, default)


class SourceLoader(object):
    """Original .o paths are lower case even for mixed-case Python imports."""
    def __init__(self):
        self.files = {}
        self.loaded = []
        with file('x9-modules.tsv','rb') as paths:
            for line in paths:
                key, filename = line.strip().split('\t')
                self.files[key] = filename

    def find_module(self, fullname, path=None):
        if fullname.lower() in self.files:
            return self

    def load_module(self, fullname):
        key = fullname.lower()
        if key in sys.modules:
            sys.modules[fullname] = sys.modules[key]
            return sys.modules[key]
        # SRC: helper/notification/notificationcenter.py binds FsmGame with
        # ImportHelper.safe_import. Resolve its existing delayed import only
        # after the notification API is available to the camera constructor.
        if (key == 'logic.fsmgame' and
            'helper.notification.notificationcenter' in sys.modules and
            not hasattr(sys.modules.get('helper.notification'), 'add_observer')):
            raise ImportError('FsmGame depends on notification registration')
        path = self.files[key]
        mod = type(sys)(fullname)
        mod.__file__, mod.__loader__ = path, self
        if path.endswith('/__init__.py'):
            mod.__path__ = [path.rsplit('/',1)[0]]
        sys.modules[fullname] = sys.modules[key] = mod
        # Python 2 resolves "from system import MsgManager" on the package.
        # The GUIs reference the module recursively during its own import.
        package, _, leaf = fullname.rpartition('.')
        parent = sys.modules.get(package)
        if parent is not None:
            setattr(parent, leaf, mod)
        try:
            with file(path,'rb') as stream:
                body = stream.read()
            if key == 'utils':
                # SRC: common/utils.py. On second launch conf.xml exists.
                # OSE readString requires a string default, even when the
                # key is already present. Preserve the comparison with '1'.
                body = body.replace("sect.readString('advance/memcache', 0)",
                                    "sect.readString('advance/memcache', '0')", 1)
            if key == 'guis.logon.logonmanager':
                # The optional external account provider is absent offline.
                # Preserve the real import and its failure if requested.
                body = body.replace('from Crypto.Cipher import DES3',
                    "from helper import ImportHelper; DES3 = ImportHelper.delay_import('Crypto.Cipher.DES3', globals())", 1)
            code = compile(body,path,'exec',0,True)
            exec code in mod.__dict__
            # SRC: rc.py replaces its module with a Wrapper during import.
            sys.modules[key] = sys.modules[fullname]
            import x9_services
            x9_services.configure(key, sys.modules[key])
            self.loaded.append(fullname)
            return sys.modules[fullname]
        except:
            if parent is not None and getattr(parent, leaf, None) is mod:
                delattr(parent, leaf)
            sys.modules.pop(fullname,None)
            sys.modules.pop(key,None)
            raise


def install_desktop():
    import BigWorld
    import _x9win
    import ResMgr
    # SRC: client/.../soundvolumemgr.py and OSE res_mgr_script.cpp::isFile
    ResMgr.fileExist = ResMgr.isFile
    ResMgr.purgeAll = _x9win.purgeAll
    BigWorld.loadingStep = _x9win.step
    import x9_callbacks
    import time
    clock = x9_callbacks.ClientClock()
    native_callback = BigWorld.callback
    before = [BigWorld.time(), time.clock()]

    def frame():
        # OSE defers newly queued zero-delay timers to the next frame.
        now = BigWorld.time(),time.clock()
        game = max(0.,now[0]-before[0])
        real = max(0.,now[1]-before[1])
        before[:] = now
        native_callback(0.,frame)
        clock.advance(game,real)
        n = clock.getCurFrameNum()
        if n == 1:
            print 'X9: first callback frame'
        if 'C_ui' in sys.modules:
            try:
                sys.modules['C_ui'].flush()
            except Exception:
                if n in (1, 2, 5):
                    _save_progress(clock, failure=True)
                raise
        if n == 3 and _preview_requested:
            _inspect_login()
        if n == 30 and os.getenv('WF_X9_SCENE'):
            import x9_scene_probe
            x9_scene_probe.start(_report_scene)
        if n == 120 and os.getenv('WF_X9_OFFLINE'):
            import x9_offline_probe
            x9_offline_probe.start()
        if n in (1, 2, 3, 5, 10, 30) or n % 60 == 0:
            _save_progress(clock)

    for method in ('callback','cancelCallback','nonPauseTime','getFrameDeltaTime',
                   'getCurFrameNum','getGameTimeInfo','setDebugTickCallback',
                   'setCallbackProfileWrapperFunc'):
        setattr(BigWorld,method,getattr(clock,method))
    BigWorld._client_clock = clock
    native_callback(0.,frame)
    # SRC: frameui.py and guimanager.py treat desktop as the UI client
    # surface. primaryDisplaySize is the physical display for first run.
    BigWorld.desktopWidth = lambda: _x9win.state()[0]
    BigWorld.desktopHeight = lambda: _x9win.state()[1]
    BigWorld.getScreenSize = _x9win.desktop
    from x9_grid import EntityBox, EntityGrid
    BigWorld.EntityBox = EntityBox
    BigWorld.EntityGrid = EntityGrid
    from x9_fog import fow
    BigWorld.fow = fow
    import x9_replay
    BigWorld._x9_replay = x9_replay.install(BigWorld)
    import x9_platform
    x9_platform.install()
    import x9_win_callbacks
    x9_win_callbacks.install()
    for adapter in ('x9_render_settings','x9_worldgui'):
        if os.path.exists('../../../res/scripts/common/'+adapter+'.py'):
            __import__(adapter).install()
    if os.path.exists('../../../res/scripts/common/x9_camera.py'):
        import x9_camera
        x9_camera.install()


def diagnose():
    """Opt-in dependency report. Never mark modules that raised as usable."""
    import json
    import traceback
    import BigWorld
    import ResMgr
    entities = ResMgr.openSection('scripts/entities.xml').keys()
    targets = [name for name in entities if name.lower() in loader.files]
    targets.extend(['guis.font','guis.xnui','tw2'])
    summary = {'targets':targets, 'passed':[], 'failed':{}, 'loaded':[]}
    try:
        nav = ResMgr.openSection('universes/eg/zd_gangtyztest/zd_gangtyztest.nav')
        body = nav.asBinary
        summary['nav'] = [len(body), body[:4]]
        import Navigation
        if hasattr(Navigation,'verify_practice_space'):
            summary['navigation'] = str(Navigation.verify_practice_space())
    except Exception as exc:
        summary['nav'] = str(exc)
    for name in targets:
        try:
            mod = __import__(name,globals(),locals(),['__name__'])
            if name in entities and not issubclass(getattr(mod,name), BigWorld.Entity):
                raise TypeError(name + ' is not a BigWorld.Entity')
            summary['passed'].append(name)
        except Exception as exc:
            summary['failed'][name] = {'error':type(exc).__name__+': '+str(exc),
                'stack':[list(frame[:3]) for frame in traceback.extract_tb(sys.exc_info()[2])
                         if not frame[0].endswith('BWAutoImport.py')]}
        summary['loaded'] = sorted(set(loader.loaded))
        with file('x9-imports.json','wb') as sink:
            json.dump(summary, sink, sort_keys=True)
    print 'X9: native import diagnostic',len(summary['passed']), '/',len(targets)
    if os.path.exists('../../../res/scripts/common/x9_inventory.py'):
        import x9_inventory
        x9_inventory.write_inventory(os.path.abspath('../../../../logs/api-inventory.json'))


_preview_requested = False


def _report_scene(row):
    import json
    import _x9draw
    if row['phase']=='stopped':
        return
    with file('x9-scene.json','wb') as sink:
        json.dump(row,sink,sort_keys=True)
    if row['phase'] in ('sampled','timeout'):
        _x9draw.inspect_world(True)
    if row['phase']=='sampled':
        import x9_scene_view
        x9_scene_view.start(row)


def preview_layout():
    # Called by FinaleApp before init(). Only inspect an existing panel
    # once the original personality has entered its own event loop.
    global _preview_requested
    _preview_requested = True


def _save_progress(clock, failure=False):
    import json
    import _x9draw
    import _x9win
    from logic import FsmGame
    from guis import guiManager
    panel = guiManager.instance().get_ui('logon', False)
    state = FsmGame.state()
    info = dict(frame=clock.getCurFrameNum(), time=clock.time(), hwnd=_x9win.client_hwnd(),
                elapsed=clock.nonPauseTime(), submitted=_x9draw.stats(),
                viewport=_x9draw.viewport(), logon_state=state==FsmGame.ST_LOGON,
                state=state, panel=type(panel).__name__ if panel is not None else None,
                visible=bool(panel and panel.visible), loaded=len(loader.loaded),
                flush_failed=failure)
    manager=guiManager.instance()
    info['created']=len(manager.elements)
    info['visible_panels']=sorted(str(key) for key, item in manager.elements.items()
                                  if item is not None and getattr(item,'visible',False))
    # Alternate slots so a forced stop during a write cannot erase evidence.
    with file('x9-frame-%d.json' % ((info['frame']//60)%2), 'wb') as sink:
        json.dump(info, sink, sort_keys=True)


def _inspect_login():
    import json
    import traceback
    with file('x9-imports.json','rb') as stream:
        summary=json.load(stream)
    if 'guis.xnui' in summary['passed'] and os.getenv('WF_X9_LAYOUT'):
        try:
            import C_ui
            from guis import guiManager
            layout = guiManager.instance().get_ui('logon',False)
            if layout is None:
                raise RuntimeError('No login panel created by tw2')
            # Exercise both original X9 arities against native Ashes, even
            # on unattended desktops where the mouse never moves.
            import GUI
            GUI.handleMouseEvent(0, 0, 0)
            GUI.handleKeyEvent(False, 0, 0)
            summary['native_input'] = True
            layout.on_btn_back_click(None)
            summary['layout'] = {'commands': C_ui.flush(), 'attributes':len(vars(layout)),
                                 'visible':bool(layout.visible), 'origin':'tw2'}
            if os.getenv('WF_X9_LAYOUT_BMP'):
                import _x9draw
                summary['layout']['draw'] = _x9draw.preview()
        except Exception as exc:
            summary['layout'] = {'error': type(exc).__name__+': '+str(exc),
                'stack':[list(frame[:3]) for frame in traceback.extract_tb(sys.exc_info()[2])]}
        with file('x9-imports.json','wb') as sink:
            json.dump(summary, sink, sort_keys=True)
    if os.path.exists('../../../res/scripts/common/x9_inventory.py'):
        import x9_inventory
        x9_inventory.write_inventory(os.path.abspath('../../../../logs/api-inventory.json'))


def install():
    global loader
    offline()
    loader = SourceLoader()
    # This isolated local build has no network update provider.
    loader.files['helper.clienthotfixhelper'] = '../../../res/scripts/common/x9_offline_updates.py'
    loader.files['helper.obshelper'] = '../../../res/scripts/common/x9_offline_capture.py'
    loader.files['guis.logon.loginclient'] = '../../../res/scripts/common/x9_local_login.py'
    sys.meta_path.insert(0, loader)
    print "X9: indexed", len(loader.files), "script modules"
    if os.path.exists('../../../res/scripts/common/bridge/__init__.py'):
        import bridge
        bridge.install()
        print "X9: bridge installed"

try:
    install()
except:
    import traceback
    traceback.print_exc()
    raise

