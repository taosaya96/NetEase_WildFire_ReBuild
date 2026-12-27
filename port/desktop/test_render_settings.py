"""Exercise the renderer bindings without starting a game or a display."""
import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

if __package__:
    from .scripts import x9_render_settings as render
else:
    from scripts import x9_render_settings as render


class RenderSettingsTests(unittest.TestCase):
    def setUp(self):
        self.bw = ModuleType("BigWorld")
        modules = patch.dict(sys.modules, {"BigWorld": self.bw})
        modules.start()
        self.addCleanup(modules.stop)
        self.addCleanup(render.uninstall)
        self.log = io.StringIO()
        output = redirect_stdout(self.log)
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_original_startup_calls(self):
        path = Path(__file__).resolve().parents[1] / "build/recovered/ENTITIES_PY/client/tw2.py"
        self.assertTrue(path.is_file(), "Run recover_scripts.py first")
        register = set(render.install())
        called = set()
        # Only inspect the AST of direct BigWorld settings from tw2.init.
        # Never import the personality or execute any other script statements.
        lines = path.read_text("utf8").splitlines()
        for row in (186, 187, 190, 204, 206, 209, *range(211, 227), 263):
            expr = ast.parse(lines[row - 1].strip(), mode="eval").body
            self.assertEqual(expr.func.value.id, "BigWorld")
            method = expr.func.attr
            self.assertIn(method, register)
            args = [0 if isinstance(a, ast.Name) and a.id == "filter_info" else ast.literal_eval(a)
                    for a in expr.args]
            self.assertIs(getattr(self.bw, method)(*args), False)
            called.add(method)
        self.assertEqual(len(called), 21)
        self.assertEqual(len(render.status()["unsupported"]), 23)
        self.assertFalse(render.status()["applied"])

    def test_preserves_existing_bindings(self):
        self.bw.enableBloom = existing = lambda value: "native"
        self.assertEqual(render.install(), render.install())
        self.assertIs(self.bw.enableBloom, existing)
        for name in ("canLostFocus", "openApp", "limitBackgroundFPS", "initChatBox",
                     "messageSendInterval", "changeFilterKey", "connect", "someOtherOption"):
            self.assertFalse(hasattr(self.bw, name))
        render.uninstall()
        self.assertFalse(hasattr(self.bw, "renderFeatures"))
        self.assertIs(self.bw.enableBloom, existing)

    def test_vsync_readback(self):
        self.bw.vsync = False
        self.bw.isVideoVSync = lambda: self.bw.vsync
        self.bw.setVideoVSync = lambda v: setattr(self.bw, "vsync", v)
        render.install()
        self.assertTrue(self.bw.enableVSync(True))
        self.bw.setVideoVSync = lambda v: None
        self.assertFalse(self.bw.enableVSync(False))
        self.assertEqual(render.status()["unsupported"], ["enableVSync"])
        self.assertEqual(render.status()["requested"][0]["count"], 2)

    def test_real_watcher_paths(self):
        flags = {"Render/HDR/enable": "False", "Render/HDR/bloom/enabled": "0"}
        self.bw.getWatcher = flags.__getitem__
        self.bw.setWatcher = flags.__setitem__
        render.install()
        self.assertTrue(self.bw.enableBloom(True))
        self.assertTrue(self.bw.renderFeatures("hdr", True))
        self.assertTrue(self.bw.renderFeatures("hdr", False))
        self.assertEqual(flags, {"Render/HDR/enable": "false", "Render/HDR/bloom/enabled": "true"})
        self.bw.setWatcher = lambda path, value: None
        self.assertFalse(self.bw.enableBloom(False))
        self.assertFalse(self.bw.renderFeatures("vsm", True))

    def test_flora_option_uses_supported_label(self):
        self.bw.active = 1
        options = [("OFF", True, False, "Off"), ("HIGH", True, True, "High")]
        self.bw.graphicsSettings = lambda: [
            ("FLORA_QUALITY", self.bw.active, options, "Flora", False, False, False)]
        self.bw.getGraphicsSetting = lambda name: self.bw.active
        self.bw.setGraphicsSetting = lambda name, index: setattr(self.bw, "active", index)
        render.install()
        self.assertTrue(self.bw.floraOption(False, 1))
        self.assertEqual(self.bw.active, 0)
        self.assertFalse(self.bw.floraOption(True, 1))
        options[0] = ("OFF", False, False, "Off")
        self.assertFalse(self.bw.floraOption(False, 1))

    def test_pending_changes_are_preserved(self):
        options = [("HIGH", True, True, "High"), ("OFF", True, False, "Off")]
        self.bw.getGraphicsSetting = lambda name: 0
        self.bw.setGraphicsSetting = lambda *args: self.fail("Pending value was replaced")
        render.install()
        for pending, restart, delayed in ((1, False, False), (0, True, False), (0, False, True)):
            self.bw.graphicsSettings = lambda: [
                ("FLORA_QUALITY", pending, options, "Flora", False, restart, delayed)]
            self.assertFalse(self.bw.floraOption(False, 1))

    def test_unsupported_values_are_retained(self):
        render.install()
        self.assertFalse(self.bw.setParticleManualLodDist(2., 5.))
        self.assertFalse(self.bw.setParticleManualLodDist(3., 6.))
        info = json.loads(json.dumps(render.status()))
        self.assertEqual(info["requested"][0]["values"], [3., 6.])
        self.assertEqual(info["requested"][0]["count"], 2)
        self.assertEqual(self.log.getvalue().count("setParticleManualLodDist"), 1)


if __name__ == "__main__":
    unittest.main()
