"""Offline window callback tests. Do not import a game or an SDK module."""
import io
from contextlib import redirect_stdout
from pathlib import Path
import sys
from textwrap import dedent
from types import SimpleNamespace as Namespace
import unittest
from unittest.mock import Mock, patch

if __package__:
    from .scripts import x9_win_callbacks as windows
else:
    from scripts import x9_win_callbacks as windows

PORT = Path(__file__).resolve().parents[1]
CLIENT = PORT / 'build/recovered/ENTITIES_PY/client'
sys.path.insert(0, str(PORT.parent))
try:
    from port.engine.callbacks import ClientClock
finally:
    sys.path.pop(0)


def original(filename, name, scope, imports=None):
    """Compile only a selected def with local dependencies and no OS access."""
    lines = (CLIENT / filename).read_text(encoding='utf8').splitlines()
    first = next(n for n, line in enumerate(lines)
                 if line.strip().startswith('def ' + name + '('))
    indent = len(lines[first]) - len(lines[first].lstrip())
    end = next((n for n in range(first + 1, len(lines))
                if lines[n].strip() and len(lines[n]) - len(lines[n].lstrip()) <= indent),
               len(lines))
    source = '\n' * first + dedent('\n'.join(lines[first:end])) + '\n'
    scope['__builtins__'] = {'super': super, '__import__': lambda module, *a: (imports or {})[module]}
    exec(compile(source, filename, 'exec'), scope)
    return scope[name]


class WindowCallbacks(unittest.TestCase):
    def setUp(self):
        self.clock = ClientClock()
        self.bw = Namespace(callback=self.clock.callback,
                            getPhysicsMemoryInfo=lambda: (4100, 8192))
        self.calls = []

        def record(name):
            def call(*args):
                self.calls.append((name,) + args)
                return False
            return call

        self.win = Namespace(center=record('center'), border=record('border'),
                             lock_resize=record('lock'), mouse_motion=record('motion'),
                             cursor=Mock(return_value=(-12, 467)))
        local = patch.dict(sys.modules, {'BigWorld': self.bw, '_x9win': self.win})
        local.start()
        self.addCleanup(local.stop)
        self.addCleanup(windows.uninstall)
        self.addCleanup(self.clock.clear)
        errors = patch.object(sys, 'excepthook')
        self.errors = errors.start()
        self.addCleanup(errors.stop)

    def tearDown(self):
        self.errors.assert_not_called()

    def test_passthrough_and_no_cursor_warp(self):
        windows.install()
        self.assertIs(self.bw.centerGameWnd(), False)
        self.assertIs(self.bw.enableWindowBorder(0), False)
        self.assertIs(self.bw.lockGameWndResize(1), False)
        self.assertIs(self.bw.sendMouseMovementToScript(True), False)
        self.assertEqual(self.calls, [('center',), ('border', False), ('lock', True), ('motion', True)])
        self.assertEqual(self.bw.getCursorPos(), (-12, 467))
        self.win.cursor.assert_called_once_with()
        self.win.center = Mock(side_effect=OSError('Win32 failure'))
        with self.assertRaisesRegex(OSError, 'Win32 failure'):
            self.bw.centerGameWnd()

    def test_missing_native_api_is_explicit(self):
        del self.win.center, self.win.cursor, self.win.mouse_motion
        windows.install()
        log = io.StringIO()
        with redirect_stdout(log):
            self.assertFalse(self.bw.centerGameWnd())
            self.assertFalse(self.bw.centerGameWnd())
            self.assertFalse(self.bw.sendMouseMovementToScript(False))
            with self.assertRaises(NotImplementedError):
                self.bw.getCursorPos()
        self.assertEqual(log.getvalue().count('_x9win.center'), 1)
        self.assertIn('_x9win.mouse_motion', log.getvalue())

    def test_original_apis_and_later_replacements_survive(self):
        self.bw.PhysicsMemoryTotal = lambda: 32768
        windows.install()
        first = self.bw.centerGameWnd
        windows.install()
        self.assertIs(first, self.bw.centerGameWnd)
        self.bw.getCursorPos = lambda: (0, 0)
        windows.uninstall()
        self.assertFalse(hasattr(self.bw, 'centerGameWnd'))
        self.assertEqual(self.bw.PhysicsMemoryTotal(), 32768)
        self.assertEqual(self.bw.getCursorPos(), (0, 0))

    def test_physical_memory_units_and_invalid_snapshot(self):
        windows.install()
        self.assertEqual(self.bw.PhysicsMemoryTotal(), 8192)
        self.bw.getPhysicsMemoryInfo = lambda: (4100, 0)
        with self.assertRaises(ValueError):
            self.bw.PhysicsMemoryTotal()

    def test_large_memory_check_uses_original_os_and_debug_marker(self):
        windows.install()
        self.bw.isPublishedVersion = lambda: False
        self.bw.isWindows64Bit = lambda: True
        marker = Mock(return_value=False)
        check = original('helper/clientutils.py', 'is_large_memory',
                         dict(BigWorld=self.bw, ResMgr=Namespace(fileExist=marker)))
        self.assertTrue(check())
        marker.assert_called_once_with('../game/test_small_memory')
        marker.return_value = True
        self.assertFalse(check())
        marker.return_value = False
        self.bw.isWindows64Bit = lambda: False
        self.assertFalse(check())
        self.bw.isWindows64Bit = lambda: True
        self.bw.getPhysicsMemoryInfo = lambda: (1024, 3072)
        self.assertFalse(check())

    def test_actual_login_defers_border_one_extra_frame(self):
        windows.install()

        class Settings(dict):
            save = Mock()

        config = Settings({'conf/screen/windowed': 1})
        app = Namespace(Obj=config, get_setting=lambda name: Namespace(value=1))
        app.launch_LowMemoryHint = original(
            'system/appsetting.py', 'launch_LowMemoryHint', dict(BigWorld=self.bw, Obj=config))
        frame = Namespace(_is_border=True)
        border = original('guis/frameui.py', 'enable_window_border', dict(BigWorld=self.bw),
                          {'system': Namespace(AppSetting=app)})
        frame.enable_window_border = lambda enabled: border(frame, enabled)
        monitor = Mock()
        imports = {
            'guis': Namespace(guiManager=Namespace(get_ui=lambda name: {'frame_ui': frame}[name])),
            'helper': Namespace(ClientUtils=Namespace()),
            'system.WFMonitorManager': Namespace(WFMonitorManager=monitor),
            'guis.city.team': Namespace(RaceteamManager=Namespace(instance=lambda: {})),
        }

        class Base:
            def enter(self, old, new):
                self.fsm = Namespace()

        class Login(Base):
            logonClient = Namespace(init_config=Mock())
            read_usersetting = Mock()

        enter = original('guis/logon/logonmanager.py', 'enter',
                         dict(BigWorld=self.bw, ST_START=1, LogonManager=Login,
                              BackgroundMusic=Namespace(start=Mock()), AppSetting=app), imports)
        login = Login()
        enter(login, None, 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.clock.advance(0.015), 1)
        self.assertEqual(self.calls, [('center',)])
        self.assertEqual(config['conf/personal/lowmemoryhint'], 0)
        config.save.assert_called_once_with()
        monitor.assert_called_once_with()
        self.assertEqual(self.clock.advance(0.015), 1)
        self.assertEqual(self.calls, [('center',), ('border', False), ('lock', True)])
        self.assertEqual(self.clock.advance(0.015), 0)

    def test_low_memory_hint_inclusive_threshold(self):
        windows.install()
        self.bw.getPhysicsMemoryInfo = lambda: (512, 2048)
        settings = {name: Mock() for name in ('LowMemorySetting', 'RoleTextureSetting',
                                              'EffectTextureSetting', 'SceneTextureSetting',
                                              'CustomSetting')}
        show = Mock()
        hint = original('system/appsetting.py', 'launch_LowMemoryHint',
                        dict(BigWorld=self.bw, Obj={}, get_setting=settings.__getitem__,
                             SysBox=Namespace(single_btn=show)))
        hint()
        show.assert_called_once()
        self.assertEqual(settings['LowMemorySetting'].value, 1)
        for setting in settings.values():
            setting.save.assert_called_once_with()
            setting.apply.assert_called_once_with()

    def test_tw2_start_schedules_one_delayed_request_without_an_sdk(self):
        windows.install()
        request = Mock(return_value=False)
        panel = Namespace(unisdk_login=request)
        gui = Namespace(get_ui=lambda name: {'logon': panel}[name])
        start = original('tw2.py', 'start',
                         dict(BigWorld=self.bw, C_ui=Namespace(asyncLoadEnable=Mock()),
                              CacheBDB=Namespace(release_delay_data=Mock()),
                              LogiPresets=Namespace(startInitialEffect=Mock())),
                         {'guis': Namespace(guiManager=gui)})
        start()
        self.assertEqual(self.clock.advance(0.5), 0)
        request.assert_not_called()
        self.assertEqual(self.clock.advance(0.5), 1)
        request.assert_called_once_with()
        self.assertEqual(self.clock.advance(1), 0)

    def test_tw2_login_tick_reschedules_once_without_any_sockets(self):
        windows.install()
        loop = Mock()
        tick = original('tw2.py', 'loginSocketTick',
                        dict(BigWorld=self.bw, asyncore=Namespace(loop=loop)))
        tick()
        loop.assert_called_once_with(0, True, None, 1)
        self.assertEqual(self.clock.advance(0.1), 0)
        self.assertEqual(self.clock.advance(0.11), 1)
        self.assertEqual(self.clock.advance(1.0), 1)
        self.assertEqual(loop.call_count, 3)

    def test_original_window_message_handlers(self):
        windows.install()
        fsm = Namespace(active=Mock(), nc_ml_down=Mock())
        activate = original('tw2.py', 'onAppActivate', dict(FsmGame=fsm, capshack=False))
        nc = original('tw2.py', 'onNcAction', dict(FsmGame=fsm))
        activate(False)
        fsm.active.assert_called_once_with(False)
        nc(1)
        fsm.nc_ml_down.assert_not_called()
        nc(0)
        fsm.nc_ml_down.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
