"""Offline checks against the user's original shader metadata and OSE assets.

Run python -B -m unittest port.desktop.lighting.test_lighting -v with
WF_PROJECT_ROOT set to the full project. No game process or network needed.
"""
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase, mock, skipUnless
from zipfile import ZipFile

from . import HERE, SOURCES, STOCK, _groups, apply_lighting
from ..resource_audit import Assets
from ..scene.materials import build_overlay


class Locations(TestCase):
    def test_ose_root_is_never_edited(self):
        with self.assertRaisesRegex(ValueError, "isolated"):
            apply_lighting(HERE, HERE)


@skipUnless(os.getenv("WF_PROJECT_ROOT"), "set WF_PROJECT_ROOT to the full original project")
class BakedOverlay(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = Path(os.environ["WF_PROJECT_ROOT"])
        cls.ose = HERE.parents[1] / "build/desktop/game/res"
        cls.assets = Assets(cls.original)

    def test_fxm_sampler_contract(self):
        # SRC: viewer-webgpu/native_materials.py reads unencrypted metadata.
        from native_materials import shader_contract
        for path in SOURCES:
            with self.subTest(path=path):
                meta = shader_contract(path)
                self.assertTrue(meta["verified"])
                params = meta["parameters"]
                self.assertTrue(params["diffuseSampler"]["sRGB"])
                self.assertTrue(params["specularSampler"]["sRGB"])
                bake = params["bakeSampler"]
                self.assertEqual((bake["tex"], bake["sRGB"], bake["address"], bake["filter"]),
                                 ("bakeMap", False, 3, 2))

    def test_real_overlay_and_rollback(self):
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            dest = Path(folder)
            info = build_overlay(self.original, dest, ose_res=self.ose)
            before = {p: p.read_bytes() for p in (dest / "x9scene/practice").glob("*.visual")}
            manifest = dest / "x9scene/materials.json"
            raw = manifest.read_bytes()
            self.assertEqual(len(before), 225)
            result = apply_lighting(dest, self.ose)
            self.assertEqual(result["visuals"], 188)
            self.assertEqual(result["bindings"], {"normal": 191, "flat": 35})
            self.assertEqual(result["changed_visuals"], result["visuals"])
            for name in result["effects"].values():
                path = dest / name
                for infix in (0, 1):
                    with ZipFile(path.with_suffix(".%d.fxo" % infix)) as section:
                        effect = section.read("effect")
                        self.assertIn(b"diffuseMap2", effect)
                        self.assertEqual(b"x9Bake" in effect, infix == 1)
            packed = self.assets.packed
            for variant in info["variants"]:
                visual = (dest / variant["target"]).with_suffix(".visual")
                expected = packed.read(before[visual])
                changed = packed.read(visual.read_bytes())
                groups = list(_groups(changed, packed))
                old = list(_groups(expected, packed))
                for mat, original, binding in zip(groups, old, variant["bindings"]):
                    if binding["effect"] in SOURCES and variant["atlas_used"]:
                        name = result["effects"][STOCK[binding["target"]]]
                        self.assertEqual(packed.text(mat, "fx"), name)
                        self.assertEqual(packed.children(original, "property"),
                                         packed.children(mat, "property"))
                    else:
                        self.assertEqual(original, mat)
            with mock.patch("subprocess.run", side_effect=AssertionError("unnecessary recompile")):
                self.assertEqual(apply_lighting(dest, self.ose)["changed_visuals"], 0)
                self.assertEqual(apply_lighting(dest, self.ose, enabled=False)["changed_visuals"], 188)
            self.assertEqual(raw, manifest.read_bytes())
            self.assertTrue(all(p.read_bytes() == b for p, b in before.items()))
            # If the manifest and the color/atlas bindings disagree, do not
            # switch any of the other groups in an otherwise valid overlay.
            mismatched = json.loads(raw)
            rows = (b for v in mismatched["variants"] for b in v["bindings"] if b["effect"] in SOURCES)
            next(rows)["textures"]["diffuseMap2"] = "stale.dds"
            manifest.write_text(json.dumps(mismatched), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "bindings changed"):
                apply_lighting(dest, self.ose)
            self.assertTrue(all(p.read_bytes() == b for p, b in before.items()))
