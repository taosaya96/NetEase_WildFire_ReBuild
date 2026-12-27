"""Read the real local build artifacts without running any game scripts."""
import json
import struct
import unittest
from zipfile import ZipFile

from .build_paths import BUILD, GAME, ROOT
from .script_build import HEADER


class BuiltClient(unittest.TestCase):
    binary = GAME / "bin/client/win32"

    def test_native_outputs(self):
        for name in ("bwclient_h.exe", "voip_h.dll", "D3DX9_43.dll", "D3DCompiler_43.dll"):
            with self.subTest(name=name), (self.binary / name).open("rb") as stream:
                self.assertEqual(stream.read(2), b"MZ")
                stream.seek(60)
                stream.seek(struct.unpack("<I", stream.read(4))[0])
                self.assertEqual(stream.read(6), b"PE\0\0\x4c\x01")
                stream.seek(18, 1)
                self.assertEqual(stream.read(2), b"\x0b\x01")

    def test_bytecode_and_runtime_sources(self):
        recovered = BUILD / "recovered"
        manifest = json.loads((recovered / "manifest.json").read_text("utf8"))
        source = recovered / "ENTITIES_PY"
        names = {p.relative_to(source).as_posix() for p in source.rglob("*.py")}
        self.assertTrue(names.issuperset(row["path"] for row in manifest["files"]))
        with ZipFile(BUILD / "entities-py27.zip") as archive:
            self.assertEqual(archive.namelist(), sorted(name + "c" for name in names))
            for path in archive.namelist():
                self.assertTrue(archive.read(path).startswith(HEADER + b"c"), path)
        staged = GAME / "res/scripts"
        standard = ROOT / ".tmp/bw-assets/game/res/bigworld/scripts"
        expected = {name for name in names if name.startswith(("client/", "common/"))
                    and not (name.startswith("common/lib/") and (standard / name).is_file())
                    and name not in ("client/__init__.py", "common/__init__.py", "common/lib/__init__.py")}
        modules = {}
        for row in (self.binary / "x9-modules.tsv").read_text("utf8").splitlines():
            key, target = row.split("\t")
            self.assertNotIn(key, modules)
            self.assertTrue(target.startswith("../../../res/scripts/"))
            modules[key] = target.removeprefix("../../../res/scripts/")
        self.assertEqual(set(modules.values()), expected)
        for name in expected:
            if (source / name).read_bytes() != (staged / name).read_bytes():
                self.fail(f"Stale runtime script: {name}")

    def test_index(self):
        names = (BUILD / "bag-paths.txt").read_text("utf8").splitlines()
        self.assertEqual(names, sorted(set(names)))
        self.assertIn("entities/client/tw2.o", names)
        self.assertIn("universes/eg/zd_gangtyztest/space.settings", names)
        self.assertTrue(any(name.startswith("entities/") and not name.isascii() for name in names))
