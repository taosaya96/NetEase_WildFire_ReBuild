"""Native window staging tests. No client, original paths or display required."""
from pathlib import Path
from types import SimpleNamespace
import stat
import unittest
from unittest.mock import patch
from uuid import uuid4
from xml.etree import ElementTree as ET

if __package__:
    from . import window_profile as profile
else:
    import window_profile as profile


class WindowFrameTests(unittest.TestCase):
    def test_taskbar_and_overlapped_frame(self):
        def get_area(action, param, pointer, flags):
            self.assertEqual((action, param, flags), (0x0030, 0, 0))
            rect = profile.ctypes.cast(pointer, profile.ctypes.POINTER(profile.wintypes.RECT)).contents
            rect.left, rect.top, rect.right, rect.bottom = 48, 12, 1920, 1080
            return True

        def adjust(pointer, style, menu, extra):
            self.assertEqual((style, menu, extra), (0x00CF0000, False, 0))
            rect = profile.ctypes.cast(pointer, profile.ctypes.POINTER(profile.wintypes.RECT)).contents
            rect.left, rect.top, rect.right, rect.bottom = -8, -31, 8, 8
            return True

        user32 = SimpleNamespace(SystemParametersInfoW=get_area, AdjustWindowRectEx=adjust)
        with patch.object(profile.ctypes, 'WinDLL', return_value=user32, create=True):
            self.assertEqual(profile._available_client(), (1856, 1029))


class WindowProfileTests(unittest.TestCase):
    def setUp(self):
        scratch = profile._ROOT / 'port/build/desktop' / ('window-' + uuid4().hex)
        self.bin = scratch / 'bin/client/win32'
        self.res = scratch / 'res'
        self.bin.mkdir(parents=True)
        self.res.mkdir()
        for directory in (scratch, self.res, scratch / 'bin', scratch / 'bin/client', self.bin):
            self.addCleanup(directory.rmdir)
        self.config = self.res / 'engine_config.xml'
        self.prefs = self.bin / 'preferences.xml'
        self.addCleanup(self.config.unlink, missing_ok=True)
        self.addCleanup(self.prefs.unlink, missing_ok=True)
        self.config.write_bytes(b'<tw2.xml><renderer><width>1024</width></renderer></tw2.xml>')
        game = patch.object(profile, '_GAME', scratch)
        game.start()
        self.addCleanup(game.stop)
        available = patch.object(profile, '_available_client', return_value=(2544, 1353))
        self.available = available.start()
        self.addCleanup(available.stop)

    def stage(self):
        return profile.stage_window(self.bin, self.res)

    def test_seed_and_rerun(self):
        original = self.config.read_bytes()
        result = self.stage()
        self.assertEqual(result, dict(action='created', preferences=str(self.prefs),
                                     width=1600, height=900, windowed=True))
        parsed = ET.parse(self.prefs).find('devicePreferences')
        self.assertEqual({child.tag: child.text for child in parsed},
                         dict(windowed='true', windowedWidth='1600', windowedHeight='900'))
        before = self.prefs.read_bytes()
        self.assertEqual(self.stage(), dict(result, action='preserved'))
        self.assertEqual(self.prefs.read_bytes(), before)
        self.assertEqual(self.config.read_bytes(), original)
        self.available.assert_called_once_with()

    def test_fit_after_frame(self):
        for width, height in [(1360, 690), (960, 1040), (1920, 720), (688, 387)]:
            with self.subTest(size=(width, height)):
                self.available.return_value = (width, height)
                result = self.stage()
                w, h = result['width'], result['height']
                self.assertEqual(9 * w, 16 * h)
                self.assertLessEqual(w, width)
                self.assertLessEqual(h, height)
                self.assertTrue(w + 16 > width or h + 9 > height)
                self.prefs.unlink()

    def test_too_small_leaves_no_file(self):
        self.available.return_value = (680, 385)
        with self.assertRaisesRegex(ValueError, '16:9'):
            self.stage()
        self.assertFalse(self.prefs.exists())

    def test_keep_fullscreen_and_unknown_fields(self):
        original = (b'<root>\r\n<!-- user -->\r\n<devicePreferences><windowed>false</windowed>'
                    b'<windowedWidth>1280</windowedWidth><windowedHeight>800</windowedHeight>'
                    b'</devicePreferences><scriptsPreferences>extra</scriptsPreferences></root>')
        self.prefs.write_bytes(original)
        self.assertEqual(self.stage(), dict(action='preserved', windowed=False, width=1280,
                                            height=800, preferences=str(self.prefs)))
        self.assertEqual(original, self.prefs.read_bytes())
        self.available.assert_not_called()

    def test_partial_existing_preferences(self):
        original = b'<root><graphicsPreferences/></root>'
        self.prefs.write_bytes(original)
        self.assertEqual(self.stage(), dict(action='preserved', preferences=str(self.prefs),
                                             width=None, height=None, windowed=None))
        self.assertEqual(original, self.prefs.read_bytes())

    def test_corrupt_preferences_not_replaced(self):
        self.prefs.write_bytes(b'<broken>')
        with self.assertRaises(ET.ParseError):
            self.stage()
        self.assertEqual(b'<broken>', self.prefs.read_bytes())

    def test_explicit_local_exe_profile(self):
        self.config.write_bytes(b'<root><preferences> local.xml '
                                b'<pathBase>EXE_PATH</pathBase></preferences></root>')
        local = self.bin / 'local.xml'
        self.addCleanup(local.unlink, missing_ok=True)
        self.assertEqual(Path(self.stage()['preferences']), local)
        self.assertTrue(local.is_file())
        self.assertFalse(self.prefs.exists())

    def test_reject_shared_profiles(self):
        for value in ('../original.xml', r'..\original.xml', r'C:\unsafe.xml',
                      'file:stream.xml', 'paths.xml', 'NUL.xml', 'a.xml</preferences><preferences>b.xml',
                      'a.xml<pathBase>APP_DATA</pathBase>', 'a.xml<pathBase>CWD</pathBase>',
                      'a.xml<pathBase>RES_TREE</pathBase>'):
            with self.subTest(value=value):
                self.config.write_text('<root><preferences>' + value + '</preferences></root>',
                                       encoding='utf8')
                with self.assertRaises(ValueError):
                    self.stage()
                self.assertFalse(self.prefs.exists())
                self.available.assert_not_called()

    def test_only_generated_game_directory(self):
        for args in ((self.bin.parent, self.res), (self.bin, self.res.parent)):
            with self.assertRaises(ValueError):
                profile.stage_window(*args)
        self.assertFalse(self.prefs.exists())
        self.available.assert_not_called()

    def test_reparse_points_and_hard_links(self):
        real = Path.lstat
        for target, attrs, links in ((self.bin.parent, stat.FILE_ATTRIBUTE_REPARSE_POINT, 1),
                                     (self.prefs, 0, 2), (self.config, 0, 2)):
            def metadata(path):
                if path == target:
                    return SimpleNamespace(st_file_attributes=attrs, st_mode=stat.S_IFREG,
                                           st_nlink=links)
                return real(path)

            with self.subTest(target=target), patch.object(Path, 'lstat', metadata):
                with self.assertRaises(ValueError):
                    self.stage()
        self.available.assert_not_called()

    def test_concurrent_user_write_is_preserved(self):
        def user_write():
            self.prefs.write_bytes(b'<root><scriptsPreferences>user</scriptsPreferences></root>')
            return 1920, 1080

        self.available.side_effect = user_write
        self.assertEqual(self.stage()['action'], 'preserved')
        self.assertEqual(ET.parse(self.prefs).findtext('scriptsPreferences'), 'user')

    def test_missing_config_stops_before_creating_preferences(self):
        self.config.unlink()
        with self.assertRaises(FileNotFoundError):
            self.stage()
        self.assertFalse(self.prefs.exists())


if __name__ == '__main__':
    unittest.main()
