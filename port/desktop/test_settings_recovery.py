"""Check the settings function in isolation, without importing the game."""
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call

if __package__:
    from .settings_recovery import PATH, recover_settings
else:
    from settings_recovery import PATH, recover_settings


# SRC: client/system/appsetting.py:276-296, original uncompyle6 output.
BEFORE = b"""def get_setting_file_value(setting):
    if setting._key == 'solution':
        width = Obj.get('conf/screen/width', -1)
        height = Obj.get('conf/screen/height', -1)
        wideScreen = Obj.get('conf/screen/wideScreen', -1)
        if (width, height, wideScreen) not in screen_map:
            value = 1
        else:
            value = screen_resolution_map.index(screen_map[(width, height, wideScreen)])
    elif setting._key in (keys.SET_ROLETEXTURE, keys.SET_SCENETEXTURE, keys.SET_EFFECTLEVEL):
        value = Obj.get(setting._key, -1.0)
        if setting._key is keys.SET_EFFECTLEVEL:
            new_value = _role_texture_value_load(value)
        else:
            new_value = _scene_texture_value_load(value)
        if new_value is None:
            return setting.value
        return new_value
    value = Obj.get(setting._key, -1.0)
    value = setting.validate(value)
    return value
"""


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.data = {"conf/screen/width": 1920, "conf/screen/height": 1080,
                     "conf/screen/wideScreen": 1, "other": 9}

        def get(key, default):
            if key == "solution":
                raise ValueError(key)
            return self.data.get(key, default)

        self.obj = SimpleNamespace(get=Mock(side_effect=get))
        self.setting = SimpleNamespace(_key="solution", value=7, validate=Mock(return_value=12))
        self.keys = SimpleNamespace(SET_ROLETEXTURE=object(), SET_SCENETEXTURE=object(),
                                    SET_EFFECTLEVEL=object())
        self.namespace = dict(Obj=self.obj, keys=self.keys, screen_map={(1920, 1080, 1): "full"},
                              screen_resolution_map=["low", "middle", "full"],
                              _role_texture_value_load=Mock(return_value=6),
                              _scene_texture_value_load=Mock(return_value=None))

    def read(self, body=None):
        exec(recover_settings(PATH, BEFORE) if body is None else body, self.namespace)
        return self.namespace["get_setting_file_value"](self.setting)

    def test_known_resolution_avoids_generic_get(self):
        with self.assertRaisesRegex(ValueError, "solution"):
            self.read(BEFORE)
        self.obj.get.reset_mock()
        self.assertEqual(self.read(), 2)
        self.assertEqual(self.obj.get.call_args_list,
                         [call("conf/screen/" + name, -1) for name in ("width", "height", "wideScreen")])
        self.setting.validate.assert_not_called()

    def test_unknown_resolution_uses_original_index_one(self):
        self.data.clear()
        self.assertEqual(self.read(), 1)
        self.setting.validate.assert_not_called()

    def test_texture_loaders_preserve_fallback_and_identity(self):
        self.setting._key = self.keys.SET_EFFECTLEVEL
        self.assertEqual(self.read(), 6)
        self.namespace["_role_texture_value_load"].assert_called_once_with(-1.0)
        for key in (self.keys.SET_ROLETEXTURE, self.keys.SET_SCENETEXTURE):
            self.setting._key = key
            self.assertEqual(self.read(), self.setting.value)
        self.assertEqual(self.namespace["_scene_texture_value_load"].call_count, 2)
        self.setting.validate.assert_not_called()

    def test_other_settings_still_validated(self):
        self.setting._key = "other"
        self.assertEqual(self.read(), 12)
        self.obj.get.assert_called_once_with("other", -1.0)
        self.setting.validate.assert_called_once_with(9)

    def test_scope_crlf_and_repeat(self):
        source = b"prefix = 1\n" + BEFORE + b"\ntrailer = 2\n"
        self.assertIs(recover_settings("other.py", source), source)
        row = {}
        fixed = recover_settings(PATH, source, row=row)
        self.assertTrue(fixed.startswith(b"prefix = 1\n"))
        self.assertTrue(fixed.endswith(b"\ntrailer = 2\n"))
        self.assertEqual(fixed, recover_settings(PATH, fixed, row=row))
        self.assertEqual(len(row["changes"]), 1)
        self.assertFalse(row["settings_branch"]["object_verified"])
        self.assertEqual(recover_settings(PATH, source.replace(b"\n", b"\r\n")),
                         fixed.replace(b"\n", b"\r\n"))

    def test_reject_other_revisions(self):
        for data in (BEFORE + BEFORE, BEFORE.replace(b"value = 1", b"value = 2"), b""):
            with self.assertRaises(ValueError):
                recover_settings(PATH, data)
        callback = Mock()
        with self.assertRaisesRegex(ValueError, "revision"):
            recover_settings(PATH, BEFORE, Mock(read_bytes=lambda: b"wrong .o"), {}, callback)
        callback.assert_not_called()

    @unittest.skipUnless(os.getenv("WF_PROJECT_ROOT"), "set WF_PROJECT_ROOT for the release object test")
    def test_original_object(self):
        from port.recover_scripts import read_constants
        from port.desktop.resource_audit import Assets
        root = Path(os.environ["WF_PROJECT_ROOT"])
        data = (root / "research/ENTITIES_PY" / PATH).read_bytes()
        obj = (root / "research/UNPACK3/entities" / PATH).with_suffix(".o")
        row = {}
        result = recover_settings(PATH, data, obj, row, read_constants)
        self.assertEqual(Assets(root).get("entities/" + row["object"]), obj.read_bytes())
        self.assertTrue(row["settings_branch"]["object_verified"])
        self.assertEqual(result, data.replace(BEFORE, recover_settings(PATH, BEFORE), 1))


if __name__ == "__main__":
    unittest.main()
