"""Check isolated OSE resource overlays without launching an engine."""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest

from ..resource_audit import Assets
from .materials import build_overlay, choose_effect
from .mesh import bin_sections, declaration
from .particles import adapt_particles


class BindingTest(unittest.TestCase):
    def test_bindings_require_real_texture_slots(self):
        source = "shaders/std_effects/x9/lightonly_normalmap_bake_gi_pbr.fx"
        fmt = declaration("xyznuv2tb")
        with self.assertRaisesRegex(ValueError, "diffuseMap"):
            choose_effect(source, fmt, {"normalMap"}, "atlas.dds")
        slots = {"diffuseMap", "normalMap", "materialMap"}
        target, used, dual = choose_effect(source, fmt, slots, "atlas.dds")
        self.assertEqual(target, "shaders/std_effects/lightonly_dual.fx")
        self.assertEqual(used, {"diffuseMap"})
        self.assertTrue(dual)
        target, used, dual = choose_effect(source, fmt, slots, None)
        self.assertEqual(target, "shaders/std_effects/normalmap.fx")
        self.assertFalse(dual)
        self.assertNotIn("specularMap", used)

    def test_never_write_into_source_or_runtime(self):
        root = Path(__file__).resolve().parents[3]
        with self.assertRaisesRegex(ValueError, "separate"):
            build_overlay(root, root / "client/res/test_overlay")
        with self.assertRaisesRegex(ValueError, "separate"):
            build_overlay(root, root / "port/build/desktop/game/res/test_overlay")
        with self.assertRaisesRegex(ValueError, "separate"):
            build_overlay(root, root / "port/build/isolated/desktop/game/res/test_overlay")


@unittest.skipUnless(os.getenv("WF_PROJECT_ROOT"), "set WF_PROJECT_ROOT for original archive tests")
class OriginalMaterialsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["WF_PROJECT_ROOT"])
        cls.assets = Assets(cls.root)

    def test_particle_missing_all_textures_is_not_loadable(self):
        path = "particle/smoke/gangtyz_jz10_01_6390.xml"

        class EffectOnly:
            packed = self.assets.packed

            def get(_, resource):
                if resource == path:
                    return self.assets.get(path)
                raise KeyError(resource)

        tree, entry = adapt_particles(EffectOnly(), path)
        self.assertIsNone(entry["target"])
        self.assertFalse(entry["accepted"])
        self.assertTrue(any(layer["reason"] == "missing particle texture" for layer in entry["skipped"]))
        self.assertFalse(any(kind == 0 and self.assets.packed.children(section, "serialiseVersionData")
                             for _, kind, section in tree["children"]))

    def test_complete_overlay_and_lightmaps(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            out = Path(directory)
            report = build_overlay(self.root, out)
            self.assertEqual(report["counts"]["chunks"], 16)
            self.assertEqual(report["counts"]["instances"], 380)
            self.assertEqual(report["counts"]["variants"], 225)
            self.assertEqual(report["counts"]["with_atlas"], 213)
            self.assertEqual(report["counts"]["unbound_atlas"], 1)
            self.assertEqual(report["counts"]["particle_instances"], 14)
            self.assertEqual(report["counts"]["omitted_particles"], 8)
            self.assertEqual(report["counts"]["particle_layers"], 24)
            self.assertEqual(report["counts"]["omitted_particle_layers"], 5)
            self.assertFalse(report["runtime_verified"])
            self.assertFalse(report["all_source_textures_resolved"])
            self.assertEqual(report["original_shaders"]["top_level_effect"], 0)
            self.assertEqual(len(report["missing_textures"]), 2)
            self.assertEqual(json.loads((out / "x9scene/materials.json").read_bytes())["counts"],
                             report["counts"])
            self._follow(out, report)
            with self.assertRaisesRegex(ValueError, "empty"):
                build_overlay(self.root, out)

    def _follow(self, out, report):
        p = self.assets.packed
        variants = {v["target"]: v for v in report["variants"]}
        effects = report["particles"]
        self.assertEqual(len(effects), 6)
        self.assertEqual([key for key, value in effects.items() if value["target"] is None],
                         ["particle/light/light_008_0777.xml"])
        self.assertEqual(report["missing_particle_textures"], [])
        skipped = [layer for e in effects.values() for layer in e["skipped"]]
        self.assertCountEqual([layer["system"] for layer in skipped if layer["reason"] == "no OSE renderer"],
                              ["mo", "qudong_1"])
        self.assertCountEqual([(layer["system"], layer["mode"]) for layer in skipped
                               if layer["reason"] == "unsupported Sprite MaterialFX"],
                              [("light", 9), ("glow_nq", 10), ("shuxian1_suiji2_nq", 10)])
        for path, entry in effects.items():
            original = p.read(self.assets.get(path))
            expected = [v["system"] for v in entry["accepted"]]
            self.assertEqual(set(expected) | {v["system"] for v in entry["skipped"]},
                             {name for name, kind, child in original["children"]
                              if kind == 0 and p.children(child, "serialiseVersionData")})
            if entry["target"] is None:
                self.assertFalse(expected)
                continue
            actual = p.read((out / entry["target"]).read_bytes())
            for k in ("option", "extendInfo"):
                self.assertEqual(p.children(actual, k), p.children(original, k))
            for layer in entry["skipped"]:
                self.assertFalse(p.children(actual, layer["system"]))
            for layer in entry["accepted"]:
                system, = p.children(actual, layer["system"])
                source, = p.children(original, layer["system"])
                self.assertEqual(p.children(source, "Actions"), p.children(system, "Actions"))
                renderer, = p.children(system, "Renderer")
                (kind, _, settings), = renderer["children"]
                self.assertIn(kind, ("SpriteParticleRenderer", "TrailParticleRenderer"))
                self.assertIn(int(p.text(settings, "materialFX_")), range(8))
                self.assertIn(p.text(settings, "textureName_"), report["texture_paths"])
                self.assertTrue(self.assets.get(p.text(settings, "textureName_")).startswith(b"DDS "))
        seen = set()
        for key in report["chunks"]:
            doc = p.read((out / (key + ".chunk")).read_bytes())
            original = p.read(self.assets.get(key + ".chunk"))
            other = lambda tree: [c for c in tree["children"] if c[0] not in ("model", "particles")]
            self.assertEqual(other(original), other(doc))
            expected = [(effects[p.text(n, "resource")]["target"], p.children(n, "transform"))
                        for n in p.children(original, "particles")]
            self.assertEqual([(p.text(n, "resource"), p.children(n, "transform"))
                              for n in p.children(doc, "particles")], [e for e in expected if e[0]])
            models, source = p.children(doc, "model"), p.children(original, "model")
            for entry, initial in zip(models, source, strict=True):
                target = p.text(entry, "resource")
                variant = variants[target]
                self.assertEqual(p.text(initial, "resource"), variant["source"])
                self.assertEqual(p.children(initial, "transform"), p.children(entry, "transform"))
                self.assertEqual(p.text(initial, "lightmapPath"), variant["atlas_path"])
                seen.add(target)
        self.assertEqual(seen, set(variants))
        for target, row in variants.items():
            model = p.read((out / target).read_bytes())
            visual = p.text(model, "nodefullVisual") or p.text(model, "nodelessVisual")
            doc = p.read((out / (visual + ".visual")).read_bytes())
            stream = bin_sections((out / (visual + ".primitives")).read_bytes())
            old = bin_sections(self.assets.get(row["original_visual"] + ".primitives"))
            render, = p.children(doc, "renderSet")
            geo, = p.children(render, "geometry")
            vn = p.text(geo, "vertices")
            for key in old.keys() - {vn}:
                self.assertEqual(old[key], stream[key])
            self.assertEqual(len(p.children(geo, "primitiveGroup")), row["groups"])
            for section, binding in zip(p.children(geo, "primitiveGroup"), row["bindings"], strict=True):
                mat, = p.children(section, "material")
                self.assertEqual(p.text(mat, "fx"), binding["target"])
                paths = {p.value(a): p.text(a, "Texture") for a in p.children(mat, "property")
                         if p.text(a, "Texture")}
                self.assertEqual(paths, binding["textures"])
                self.assertTrue(all(t in report["texture_paths"] for t in paths.values()))
            if row["atlas_used"]:
                fmt = declaration(row["layout"])
                uv1 = dict(fmt.attributes)["TEXCOORD1"]
                sx, sy, bx, by = row["uv"]
                expected = bytearray(old[vn])
                for pos in range(68 + uv1, len(expected), fmt.stride):
                    u, v = struct.unpack_from("<ff", expected, pos)
                    struct.pack_into("<ff", expected, pos, u * sx + bx, v * sy + by)
                self.assertEqual(expected, stream[vn])
            else:
                self.assertEqual(old[vn], stream[vn])

    def test_preview_copies_only_bound_original_textures(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            out = Path(directory)
            report = build_overlay(self.root, out, include_helpers=False, copy_textures=True)
            self.assertEqual(report["counts"]["instances"], 215)
            self.assertEqual(report["counts"]["omitted_helpers"], 165)
            for path in report["texture_paths"]:
                self.assertEqual((out / path).read_bytes(), self.assets.get(path))
            self.assertTrue(all(not (out / path).exists() for path in report["missing_textures"]))


if __name__ == "__main__":
    unittest.main()
