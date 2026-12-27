"""Pure tests for the optional character view. Never starts a game process."""
from pathlib import Path
import unittest

from port.desktop.scene.packed import encode, texture_property
from tools.portrait import STOCK, EFFECT, bind_materials, camera_script, launcher, read_visual


def section(children):
    return {"type": 1, "own": b"", "children": children}


def model(*properties):
    node = section([("fx", 1, STOCK), *properties])
    for key in ("material", "primitiveGroup", "geometry", "renderSet"):
        node = section([(key, 0, node)])
    return encode(node)


class PortraitTests(unittest.TestCase):
    def setUp(self):
        self.normal = texture_property("normalMap", "face_n.dds")
        self.mask = texture_property("specularMap", "face_f.dds")
        self.masks = {"face_n.dds": "face_f.dds"}

    def test_binds_only_actor_mask_and_effect(self):
        original = model(self.normal)
        value, count = bind_materials(original, self.masks)
        self.assertEqual(count, 1)
        self.assertIn(EFFECT.encode(), value)
        self.assertNotIn(STOCK, value)
        self.assertIn(b"face_f.dds", value)
        self.assertIn(b"face_n.dds", value)
        self.assertEqual(encode(read_visual(value)), value)
        self.assertEqual(original, model(self.normal))

    def test_reject_truncation(self):
        original = model(self.normal)
        for end in (0, 5, 18, len(original) - 1):
            with self.assertRaises(ValueError):
                read_visual(original[:end])

    def test_reject_duplicate_mask(self):
        with self.assertRaisesRegex(ValueError, "already bound"):
            bind_materials(model(self.normal, self.mask), self.masks)

    def test_reject_unknown_material(self):
        with self.assertRaisesRegex(ValueError, "Unknown normal"):
            bind_materials(model(self.normal), {"other.dds": "other_f.dds"})

    def test_preserve_camera_and_reject_unusable_prefix(self):
        text = (Path(__file__).resolve().parents[1] /
                "port/desktop/scripts/x9_scene_view.py").read_text("utf8")
        updated = camera_script(text, "wfportrait123")
        compile(updated, "x9_scene_view.py", "exec")
        self.assertIn("keys.KEY_P", updated)
        self.assertIn("keys.KEY_R", updated)
        self.assertIn("status['restored']", updated)
        self.assertIn("bw.screenShot('png','wfportrait123')", updated)
        self.assertNotIn("wfportrait123", text)
        with self.assertRaises(ValueError):
            camera_script(text, "../outside")

    def test_launcher_preserves_guard_and_report(self):
        text = (Path(__file__).resolve().parents[1] /
                "port/desktop/project/Start.ps1").read_text("utf-8-sig")
        updated = launcher(text)
        self.assertIn("Get-Process wf ", updated)
        self.assertIn("Get-Process bwclient_h ", updated)
        self.assertIn("$report = 'portrait'", updated)
        self.assertIn("$env:PORTRAIT_LAYER + ';' + $res", updated)


if __name__ == "__main__":
    unittest.main()
