"""Offline tests. WF_PROJECT_ROOT opts in to the original practice archives."""
import json
import math
import os
import struct
import unittest

from .audit import IDENTITY, compose, load_scene, transform
from .mesh import Layout, Mesh, bin_sections, decode_mesh


def _fixture(index_type="list", *, groups=((0, 1, 0, 3),), indices=(0, 1, 2)):
    positions = (0., 0., 0., 1., 0., 0., 0., 0., 1.)
    vb = struct.pack("<64si9f", b"test", 3, *positions)
    ib = struct.pack("<64sii", index_type.encode(), len(indices), len(groups))
    ib += struct.pack("<" + ("H" if index_type == "list" else "I") * len(indices), *indices)
    ib += b"".join(struct.pack("<4i", *g) for g in groups)
    return vb, ib


class MeshTests(unittest.TestCase):
    def setUp(self):
        self.formats = {"test": Layout("test", "testpc", 12, (("POSITION", 0),),
                                       ((struct.Struct("<3f"), 0),))}

    def test_bin_directory_alignment(self):
        entry = struct.pack("<I16xI4s", 3, 3, b"foo")
        raw = b"eN\xa1Babc\0" + entry + struct.pack("<I", len(entry))
        self.assertEqual(bin_sections(raw), {"foo": b"abc"})
        for bad in (raw[1:], raw[:-1], raw[:8] + b"\xff" * 4 + raw[12:],
                    raw[:8] + entry + entry + struct.pack("<I", len(entry) * 2)):
            with self.assertRaises(ValueError):
                bin_sections(bad)

    def test_index_width_and_positions(self):
        for kind in ("list", "list32"):
            mesh = decode_mesh(*_fixture(kind), self.formats)
            self.assertEqual(mesh.index_type, kind)
            self.assertEqual(mesh.vertex_count, 3)
            self.assertEqual(mesh.position(1), (1., 0., 0.))
            self.assertEqual(mesh.indices, (0, 1, 2))
            with self.assertRaises(IndexError):
                mesh.position(-1)

    def test_reject_bad_buffers_and_groups(self):
        v, i = _fixture()
        for vb, ib in ((v[:-1], i), (v, i[:-1]), (v[:-4] + struct.pack("<f", math.nan), i),
                       _fixture(indices=(0, 1, 3)), _fixture(groups=((0, 1, 0, 2),)),
                       _fixture(groups=((0, 1, 0, 3),) * 2), _fixture(groups=((0, 2, 0, 3),))):
            with self.assertRaises(ValueError):
                decode_mesh(vb, ib, self.formats)

    def test_skin_palette_units(self):
        layout = Layout("xyznuviiiwwtb", "xyznuviiiwwtbpc", 37,
                        (("BLENDINDICES", 24), ("BLENDWEIGHT", 27)), ())
        mesh = Mesh(layout, bytes(24) + bytes([0, 3, 3, 200, 55]) + bytes(8),
                    (0, 0, 0), (), "list")
        mesh.check_palette(2)
        with self.assertRaises(ValueError):
            mesh.check_palette(1)

    def test_world_row_order(self):
        chunk = IDENTITY[:9] + (-200., 0., 100.)
        local = (0., 0., 1., 0., 1., 0., -1., 0., 0., 4., 2., 3.)
        point = (2., 7., -1.)
        self.assertEqual(transform(compose(local, chunk), point), (-195., 9., 105.))
        self.assertEqual(transform(compose(chunk, local), point), transform(local, transform(chunk, point)))


@unittest.skipUnless(os.getenv("WF_PROJECT_ROOT"), "set WF_PROJECT_ROOT for the original BAG test")
class PracticeArchiveTest(unittest.TestCase):
    def test_real_geometry(self):
        from ..terrain import parse_terrain
        from ..resource_audit import Assets
        from pathlib import Path
        root = Path(os.environ["WF_PROJECT_ROOT"])
        assets = Assets(root)
        scene = load_scene(root, assets=assets, terrain_parser=parse_terrain)
        summary = scene.summary(True)
        json.dumps(summary, allow_nan=False)
        self.assertEqual(summary["chunks"], 16)
        self.assertEqual(summary["chunk_terrain_tags"], 0)
        self.assertEqual(summary["terrain_inspection"]["samples"], 44944)
        self.assertEqual(summary["terrain_inspection"]["min_height"], 0)
        self.assertEqual(summary["terrain_inspection"]["max_height"], 0)
        self.assertEqual(summary["model_instances"], 380)
        self.assertEqual(summary["model_resources"], 48)
        self.assertEqual(summary["vertex_count"], 45190)
        self.assertEqual(summary["index_count"], 105960)
        self.assertEqual(summary["group_count"], 65)
        self.assertEqual(summary["instance_triangles"], 145071)
        self.assertEqual(summary["static_triangles"], 143375)
        self.assertEqual(summary["resolved_lightmaps"], 41)
        self.assertEqual(len(summary["skinned_models"]), 2)
        self.assertEqual(summary["formats"]["xyznuv2tb"]["stride"], 40)
        self.assertFalse(summary["runtime_verified"])
        self.assertTrue(summary["blockers"])
        for name in scene.resource_paths():
            self.assertTrue(assets.get(name), name)
        for item, mesh, group, material in scene.static_groups():
            point = transform(item.world, mesh.position(mesh.indices[group.start_index]))
            self.assertTrue(all(map(math.isfinite, point)))
            self.assertIn(material.effect, scene.effects)


if __name__ == "__main__":
    unittest.main()
