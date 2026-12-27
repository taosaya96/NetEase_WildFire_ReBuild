"""Check OSE type-3 animation data against the local original HKX."""
from io import BytesIO
import math
import os
from pathlib import Path
import struct
import tempfile
import unittest

from ..resource_audit import Assets
from ..scene.audit import _vector, compose, transform
from ..scene.mesh import bin_sections, decode_mesh
from .animation import _encode, _sample
from .overlay import _skeleton, build_actor_overlay


def _read_animation(data):
    # SRC: lib/moo/animation.cpp:566 and interpolated_animation_channel.cpp:678.
    stream = BytesIO(data)

    def unpack(fmt):
        return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))

    def string():
        return stream.read(unpack("<I")[0]).decode("utf8")

    last, = unpack("<f")
    name, inner = string(), string()
    channels = {}
    for _ in range(unpack("<I")[0]):
        if unpack("<I") != (3,):
            raise ValueError("Unexpected OSE animation channel type")
        key = string()
        if key in channels:
            raise ValueError("Repeated animation channel")
        sequences = []
        for fmt in ("<4f", "<4f", "<5f"):
            seq = [unpack(fmt) for _ in range(unpack("<I")[0])]
            if not seq or any(row[0] != frame for frame, row in enumerate(seq)):
                raise ValueError("Invalid channel timeline")
            sequences.append(seq)
        if unpack("<III") != (0, 0, 0):
            raise ValueError("Unexpected precalculated interpolation indices")
        channels[key] = [scale[1:] + pos[1:] + rot[1:]
                         for scale, pos, rot in zip(*sequences, strict=True)]
    if stream.read():
        raise ValueError("Unexpected bytes following animation")
    return last, name, inner, channels


def _matrix(values):
    # D3DXMatrixRotationQuaternion with row vectors, then row-wise scale.
    sx, sy, sz, tx, ty, tz, x, y, z, w = values
    return (sx*(1-2*y*y-2*z*z), sx*2*(x*y+z*w), sx*2*(x*z-y*w),
            sy*2*(x*y-z*w), sy*(1-2*x*x-2*z*z), sy*2*(y*z+x*w),
            sz*2*(x*z+y*w), sz*2*(y*z-x*w), sz*(1-2*x*x-2*y*y), tx, ty, tz)


def _skin(p, doc, pieces, curves, frame):
    world = {}

    def visit(node, parent=None):
        key = p.text(node, "identifier")
        keys = curves.get(key)
        local = _matrix(keys[frame if len(keys) > 1 else 0]) if keys else _vector(p, node, "transform", 12)
        world[key] = compose(local, world[parent]) if parent else local
        for child in p.children(node, "node"):
            visit(child, key)

    visit(p.children(doc, "node")[0])
    for draw in p.children(doc, "renderSet"):
        palette = [world[value.decode("ascii")] for value in p.children(draw, "node")]
        geo, = p.children(draw, "geometry")
        mesh = decode_mesh(pieces[p.text(geo, "vertices")], pieces[p.text(geo, "primitive")])
        for i in range(mesh.vertex_count):
            a, b, c, first, second = struct.unpack_from("<5B", mesh.vertices, i*37+24)
            weights = first, second, 255 - first - second
            points = [transform(palette[row//3], mesh.position(i)) for row in (a, b, c)]
            yield tuple(sum(w*x for w, x in zip(weights, axis)) / 255 for axis in zip(*points))


class ChannelTest(unittest.TestCase):
    def test_reject_uncovered_bones(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            _encode("not-a-clip", {"channels": [{"name": "Bip01"}]}, {"Bip01 Pelvis"})


@unittest.skipUnless(os.getenv("WF_PROJECT_ROOT"), "set WF_PROJECT_ROOT for original archive tests")
class OriginalIdleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["WF_PROJECT_ROOT"])
        cls.assets = Assets(cls.root)
        cls.p = cls.assets.packed
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        cls.addClassCleanup(temp.cleanup)
        cls.out = Path(temp.name)
        cls.report = build_actor_overlay(cls.root, cls.out, idle=True)
        cls.idle = cls.report["idle"]
        cls.doc = cls.p.read((cls.out / cls.report["model"]).with_suffix(".visual").read_bytes())
        cls.stream = (cls.out / cls.idle["target"]).read_bytes()

    def test_model_action_and_native_timing(self):
        model = self.p.read((self.out / self.report["model"]).read_bytes())
        action, = self.p.children(model, "action")
        animation, = self.p.children(model, "animation")
        self.assertEqual(self.p.text(action, "name"), "IDLE_default")
        self.assertEqual(self.p.text(action, "animation"), self.p.text(animation, "name"))
        self.assertEqual(self.p.text(animation, "nodes") + ".animation", self.idle["target"])
        self.assertEqual(self.p.children(action, "filler"), [b"\x01"])
        self.assertEqual(struct.unpack("<f", self.p.children(animation, "frameRate")[0]), (30.,))
        self.assertEqual(self.idle["frames"], 61)
        self.assertEqual(self.idle["duration"], 2.)
        self.assertEqual(self.idle["drivers"], 97)

    def test_read_back_every_animated_sample(self):
        last, name, inner, curves = _read_animation(self.stream)
        self.assertEqual((last, name, inner), (60., "IDLE_default", "IDLE_default"))
        self.assertEqual(list(curves)[:2], ["Scene Root", "Bip01"])
        self.assertEqual(len(curves), 100)
        parents, _ = _skeleton(self.p, self.doc)
        original = _sample(self.root, self.assets, "0003", name, parents)
        self.assertEqual(original["sourceTracks"], 131)
        for channel in original["channels"]:
            actual = curves[channel["name"]]
            self.assertEqual(len(actual), 61 if "track" in channel else 1)
            for row, expected in zip(actual, channel["keys"], strict=True):
                self.assertEqual(row, struct.unpack("<10f", struct.pack("<10f", *expected)))

    def test_skin_at_start_middle_and_end(self):
        curves = _read_animation(self.stream)[3]
        data = (self.out / self.report["model"]).with_suffix(".primitives").read_bytes()
        sections = bin_sections(data)
        start, middle, end = [list(_skin(self.p, self.doc, sections, curves, frame)) for frame in (0, 30, 60)]
        self.assertGreater(len(start), 10000)
        for points in (start, middle, end):
            for x, y, z in points:
                self.assertTrue(abs(x) < 1.5 and -.3 < y < 2.3 and abs(z) < 1.5, (x, y, z))
        self.assertGreater(max(map(math.dist, start, middle)), 0.01)
        self.assertLess(max(map(math.dist, start, end)), 0.01)
