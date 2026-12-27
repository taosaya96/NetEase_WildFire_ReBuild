"""Read-only tests against the supplied practice BAG, without starting a client."""
import argparse
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

from ..resource_audit import Assets, xml
from ..scene import PRACTICE
from ..scene.mesh import bin_sections
from . import inspect_practice, parse_terrain, practice_settings
from .__main__ import defaults, RES


class PracticeTerrain(unittest.TestCase):
    root = Path(os.environ.get("WF_PROJECT_ROOT") or Path(__file__).resolve().parents[3])
    res = RES

    @classmethod
    def setUpClass(cls):
        cls.assets = Assets(cls.root)
        cls.ose = defaults(cls.res)
        cls.source = cls.assets.get(PRACTICE + '/space.settings')
        cls.block = bin_sections(cls.assets.get(PRACTICE + '/00000000o.cdata'))['terrain']

    def test_all_real_blocks(self):
        original, info = inspect_practice(self.assets)
        self.assertEqual(original, self.source)
        self.assertEqual(info['chunks'], 16)
        self.assertEqual(info['model_placements'], 380)
        self.assertEqual(info['revisions'], {'0x101': 7, '0x10000': 9})
        self.assertEqual(info['textures'], {'': 36, 'system/maps/notfound.dds': 28})
        self.assertEqual(info['height_samples'], 44944)
        self.assertEqual(info['nonzero_heights'], 0)
        self.assertEqual(info['hole_count'], 0)
        self.assertEqual(info['chunk_terrain_tags'], 0)

    def test_sample_and_layer_bounds(self):
        block = parse_terrain(self.block)
        self.assertEqual(len(self.block), 34167)
        self.assertEqual(block.cells, (50, 50))
        self.assertEqual(block.summary()['size_m'], [100.0, 100.0])
        self.assertEqual((block.pole(0, 0), block.pole(50, 50)), (0., 0.))
        self.assertFalse(block.is_hole(49, 49))
        self.assertEqual(struct.pack('<2809f', *block.heights), self.block[768:12004])
        self.assertEqual(block.blends, self.block[12004:23240])
        self.assertEqual(block.shadows, self.block[23240:28858])
        self.assertEqual(block.holes, self.block[28858:31358])
        self.assertEqual(block.detail, self.block[31358:])
        for x, z in ((-1, 0), (0, -1), (51, 0), (0, 51)):
            with self.assertRaises(IndexError):
                block.pole(x, z)
        with self.assertRaises(IndexError):
            block.is_hole(50, 0)

    def test_reject_truncation_and_unrecognised_format(self):
        for raw in (self.block[:100], self.block[:-1], self.block + b'\0'):
            with self.assertRaises(ValueError):
                parse_terrain(raw)
        for offset, value in ((0, 200), (4, 0xffffffff), (8, 0), (12, 0x7f800000),
                              (16, 0), (20, 0), (28, 0), (768, 0x7fc00000), (28858, 2)):
            with self.subTest(offset=offset):
                # Corrupt one field in memory. The BAG and the parsed section stay untouched.
                copy = bytearray(self.block)
                struct.pack_into('<I', copy, offset, value)
                with self.assertRaises(ValueError):
                    parse_terrain(bytes(copy))

    def test_only_add_the_ose_renderer_version(self):
        overlay = practice_settings(self.assets, self.ose)
        self.assertIsNone(xml(self.source).find('terrain'))
        self.assertEqual(xml(overlay).findtext('terrain/version'), '200')
        self.assertEqual(overlay.replace(b'\t<terrain><version>200</version></terrain>\r\n', b''),
                         self.source)
        self.assertEqual(self.assets.get(PRACTICE + '/space.settings'), self.source)

    def test_existing_settings_are_never_overridden(self):
        overlay = practice_settings(self.assets, self.ose)
        with patch.object(self.assets, 'get', return_value=overlay):
            with self.assertRaisesRegex(ValueError, 'original X9'):
                practice_settings(self.assets, self.ose)

    def test_reject_an_active_terrain_reference(self):
        linked = {'children': [('terrain', 0, {})]}
        with patch.object(self.assets.packed, 'read', return_value=linked):
            with self.assertRaisesRegex(ValueError, 'Active terrain'):
                practice_settings(self.assets, self.ose)

    def test_reject_an_unchecked_include(self):
        linked = {'children': [('include', 0, {})]}
        with patch.object(self.assets.packed, 'read', return_value=linked):
            with self.assertRaisesRegex(ValueError, 'include'):
                practice_settings(self.assets, self.ose)

    def test_model_collision_sources(self):
        _, report = inspect_practice(self.assets, scan_models=True)
        sources = report['collision_sources']
        self.assertEqual(sources['placements'], {'bsp': 12, 'bsp2': 366, 'none': 2})
        self.assertEqual(sources['unique_models'], {'bsp': 1, 'bsp2': 45, 'none': 2})
        self.assertEqual(sources['binary_headers'], {'legacy': 46})
        self.assertEqual(len(sources['no_bsp_source']), 2)

    def test_invalid_engine_defaults(self):
        with self.assertRaisesRegex(ValueError, 'Terrain2 defaults'):
            practice_settings(self.assets, b'<terrain><version>100</version></terrain>')
        with self.assertRaises(ValueError):
            practice_settings(self.assets, b'<terrain><version>200</version></terrain>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument('--root', type=Path, default=PracticeTerrain.root)
    parser.add_argument('--res', type=Path, default=PracticeTerrain.res)
    options, remaining = parser.parse_known_args()
    PracticeTerrain.root = options.root
    PracticeTerrain.res = options.res
    unittest.main(argv=[sys.argv[0]] + remaining)
