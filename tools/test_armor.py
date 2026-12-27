"""Local material routing and verified probe import, with synthetic inputs only."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from port.desktop.scene.packed import texture_property
from tools import armor
from tools.portrait import EFFECT, bind_materials, read_visual, fields
from tools.test_portrait import model


class ArmorTests(unittest.TestCase):
    def test_metal_groups_and_skin(self):
        for part in (armor.ARMOR, armor.BODY, "face", "hair"):
            n, d, f = (part + s for s in ("_n.dds", "_d.dds", "_f.dds"))
            raw = model(texture_property("normalMap", n), texture_property("diffuseMap", d))
            for hdr in (False, True):
                with self.subTest(part=part, hdr=hdr):
                    result, count = bind_materials(raw, {n: f}, hdr=hdr)
                    self.assertEqual(count, 1)
                    mat = read_visual(result)
                    for key in ("renderSet", "geometry", "primitiveGroup", "material"):
                        mat, = fields(mat, key)
                    metal = part in (armor.ARMOR, armor.BODY)
                    self.assertEqual(fields(mat, "fx"), [(armor.ARMOR_FX if metal else EFFECT).encode()])
                    slots = {p["own"]: fields(p, "Texture") for p in fields(mat, "property")}
                    self.assertEqual(slots[b"specularMap"], [f.encode()])
                    self.assertEqual(slots[b"diffuseMap"], [d.encode()])
                    self.assertEqual(slots[b"normalMap"], [n.encode()])
                    self.assertEqual(slots.get(b"armorEnvironment"), [armor.PROBE.encode()] if metal and hdr else None)

    def test_crossed_masks_rejected(self):
        n = armor.ARMOR + "_n.dds"
        raw = model(texture_property("normalMap", n), texture_property("diffuseMap", armor.ARMOR + "_d.dds"))
        with self.assertRaisesRegex(ValueError, "Inconsistent armor"):
            bind_materials(raw, {n: armor.BODY + "_f.dds"}, hdr=True)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project = self.root / "standalone"
        self.work = self.root / "scratch"
        self.source = self.root / "original"
        self.loose = self.source / "client/res" / armor.PROBE
        self.loose.parent.mkdir(parents=True)
        self.cache = self.root / ".WildFire.Setup/portrait" / armor.PROBE
        self.data = b"DDS mock"
        mocks = patch.multiple(armor, ROOT=self.root, PROBE_SIZE=len(self.data),
                               PROBE_SHA256=hashlib.sha256(self.data).hexdigest())
        mocks.start()
        self.addCleanup(mocks.stop)

    def test_import_then_reuse_without_bag(self):
        self.loose.write_bytes(self.data)
        self.assertEqual(armor.environment(self.project, self.work, self.source), self.data)
        self.assertEqual(self.loose.read_bytes(), self.data)
        self.assertEqual(self.cache.read_bytes(), self.data)
        with patch.object(armor, "from_bag", side_effect=AssertionError):
            self.assertEqual(armor.environment(self.project, self.work), self.data)
        self.assertFalse(self.project.exists())

    def test_edited_cache_is_not_replaced(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_bytes(b"modified")
        self.loose.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, "cubemap"):
            armor.environment(self.project, self.work, self.source)
        self.assertEqual(self.cache.read_bytes(), b"modified")

    def test_bad_probe_fails_before_cache(self):
        self.loose.write_bytes(b"bad data")
        with self.assertRaisesRegex(ValueError, "cubemap"):
            armor.environment(self.project, self.work, self.source)
        self.assertFalse(self.cache.exists())

    def test_no_original_and_explicit_root(self):
        with patch.dict(armor.os.environ, {"WF_PROJECT_ROOT": ""}):
            self.assertIsNone(armor.environment(self.project, self.work))
        with self.assertRaisesRegex(ValueError, "objects.bag"):
            armor.environment(self.project, self.work, self.source)
