"""Offline actor round trips using the original local release."""
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest

from ..resource_audit import Assets
from ..scene.audit import IDENTITY, _model
from ..scene.mesh import FORMATS, bin_sections, decode_mesh
from .overlay import _join_primitives, _skeleton, build_actor_overlay


class ContainerTest(unittest.TestCase):
    def test_preserves_section_boundaries_and_rejects_duplicate_names(self):
        def section(key, content):
            def padded(value):
                return value + bytes(-len(value) % 4)

            record = struct.pack("<I16xI", len(content), len(key)) + padded(key)
            return b"eN\xa1B" + padded(content) + record + struct.pack("<I", len(record))

        a, b = section(b"a", b"abc"), section(b"bbbb", b"1234")
        self.assertEqual(bin_sections(_join_primitives([a, b])), {"a": b"abc", "bbbb": b"1234"})
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            _join_primitives([a, a])

    def test_rejects_client_and_runtime_paths_before_reading_assets(self):
        root = Path(__file__).resolve().parents[3]
        for out in ("client/res/test", "port/build/desktop/game/res/test",
                    "port/build/isolated/desktop/game/res/test", ".tmp/bw-assets/game/res/test"):
            with self.assertRaisesRegex(ValueError, "separate"):
                build_actor_overlay(root, root / out, root / ".tmp/bw-assets/game/res")
        with self.assertRaisesRegex(ValueError, "empty"):
            build_actor_overlay(root, root)


@unittest.skipUnless(os.getenv("WF_PROJECT_ROOT"), "set WF_PROJECT_ROOT for original archive tests")
class OriginalPracticeHeroTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["WF_PROJECT_ROOT"])
        cls.assets = Assets(root)
        cls.p = cls.assets.packed
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        cls.addClassCleanup(directory.cleanup)
        cls.out = Path(directory.name)
        cls.report = build_actor_overlay(root, cls.out)

    def _visual(self, path):
        model = self.p.read((self.out / path).read_bytes())
        ref = self.p.text(model, "nodefullVisual")
        self.assertEqual(ref + ".model", path)
        return self.p.read((self.out / (ref + ".visual")).read_bytes())

    def test_practice_fashion_and_complete_skeleton(self):
        p, report = self.p, self.report
        self.assertEqual(report["hero_id"], 3)
        self.assertEqual(report["name"], "苏洛")
        self.assertEqual(report["practice"]["low_btname"], "1v1_simple_03AI")
        self.assertEqual(report["counts"], dict(nodes=284, parts=4, textures=15,
                                                vertices=10967, triangles=11917))
        self.assertFalse(report["runtime_verified"])
        self.assertIn("0003_face_002", report["parts"]["face"]["source"])
        self.assertEqual(report["model"], "x9actors/0003/body.model")
        self.assertEqual(json.loads((self.out / "x9actors/actor.json").read_bytes()),
                         json.loads(json.dumps(report)))
        original = p.read(self.assets.get("char/hero/0003/base.visual"))
        assembled = self._visual(report["model"])
        self.assertEqual(p.children(assembled, "node"), p.children(original, "node"))
        self.assertEqual(p.children(assembled, "boundingBox"), p.children(original, "boundingBox"))
        _, matrices = _skeleton(p, assembled)
        self.assertGreater(matrices["LF_head_face"][11], matrices["LF_head_back"][11])
        self.assertAlmostEqual(report["maximum"][1] - report["minimum"][1], 1.834845, places=5)

    def test_all_original_meshes_and_palettes(self):
        p, report = self.p, self.report
        doc = self._visual(report["model"])
        _, matrices = _skeleton(p, doc)
        merged = bin_sections((self.out / "x9actors/0003/body.primitives").read_bytes())
        self.assertEqual(report["palette_limit"], 17)
        self.assertEqual(len(merged), 64)
        renders = iter(p.children(doc, "renderSet"))

        def corners(render, sections):
            nodes = p.children(render, "node")
            geo, = p.children(render, "geometry")
            mesh = decode_mesh(sections[p.text(geo, "vertices")], sections[p.text(geo, "primitive")])
            mesh.check_palette(len(nodes))
            for idx in mesh.indices:
                vertex = mesh.vertices[idx*37:(idx+1)*37]
                yield vertex[:24], tuple(nodes[row//3] for row in vertex[24:27]), vertex[27:]

        count = 0
        for info in report["parts"].values():
            source = info["source"][:-6]
            original = p.read(self.assets.get(source + ".visual"))
            initial, = p.children(original, "renderSet")
            expected = corners(initial, bin_sections(self.assets.get(source + ".primitives")))
            for palette_count in info["render_palettes"]:
                render = next(renders)
                self.assertEqual(palette_count, len(p.children(render, "node")))
                self.assertLessEqual(palette_count, 17)
                for node in p.children(render, "node"):
                    # Original face expression bones retain a small rest offset.
                    world = matrices[node.decode("ascii")]
                    self.assertLess(max(abs(a - b) for a, b in zip(world, IDENTITY)), 0.008)
                for actual in corners(render, merged):
                    self.assertEqual(actual, next(expected))
                    count += 1
            self.assertIsNone(next(expected, None))
        self.assertIsNone(next(renders, None))
        self.assertEqual(count, report["counts"]["triangles"] * 3)

        def get(path):
            file = self.out / path
            if not file.is_file():
                raise KeyError(path)
            return file.read_bytes()

        refs = SimpleNamespace(textures={}, effects={})
        geometries = _model(SimpleNamespace(packed=p, get=get), refs, report["model"], {}, FORMATS)
        self.assertEqual(len(geometries), 32)
        self.assertEqual(max(len(geo.nodes) for geo in geometries), 17)
        self.assertTrue(all(geo.mesh.layout.skinned for geo in geometries))
        self.assertEqual(len(refs.textures), 8)
        self.assertTrue(all(refs.textures.values()))

    def test_weapons_preserve_hardpoints_and_collision(self):
        for name, hp in (("sword", "HP_hand_right"), ("sheath", "HP_hand_left")):
            attachment = self.report["weapons"][name]
            original = attachment["source"][:-6]
            source = self.p.read(self.assets.get(original + ".visual"))
            model = self._visual(attachment["model"])
            self.assertEqual(self.p.children(model, "node"), self.p.children(source, "node"))
            self.assertIn(hp, _skeleton(self.p, model)[0])
            self.assertIn(hp, self.report["attachments"])
            self.assertTrue((self.out / attachment["model"]).with_suffix(".primitives").read_bytes()
                            == self.assets.get(original + ".primitives"))

    def test_effect_and_texture_bindings(self):
        for path in self.report["textures"].values():
            data = (self.out / path).read_bytes()
            self.assertTrue(data.startswith(b"DDS ") and data == self.assets.get(path), path)
        for name in ("body", "sword", "sheath"):
            doc = self._visual("x9actors/0003/" + name + ".model")
            fx = "normalmap_skinned.fx" if name == "body" else "normalmap.fx"
            for render in self.p.children(doc, "renderSet"):
                geo, = self.p.children(render, "geometry")
                group, = self.p.children(geo, "primitiveGroup")
                mat, = self.p.children(group, "material")
                self.assertEqual(self.p.text(mat, "fx"), "shaders/std_effects/" + fx)
                props = {self.p.value(prop): self.p.text(prop, "Texture")
                         for prop in self.p.children(mat, "property") if self.p.text(prop, "Texture")}
                self.assertEqual(set(props), {"diffuseMap", "normalMap"})
                self.assertTrue(all(path in self.report["textures"].values() for path in props.values()))


if __name__ == "__main__":
    unittest.main()
