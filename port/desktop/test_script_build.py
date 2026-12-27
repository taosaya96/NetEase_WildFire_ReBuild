"""Exercise code generation on disposable Python 2 sources, never run them."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from .build_paths import BASE
from .script_build import build_scripts, HEADER


class ScriptBuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "test.zip"
        self.source = self.root / "ENTITIES_PY/client/test.py"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"print 'hello'\nraise RuntimeError('must never execute')\n")
        row = {"path": "client/test.py", "sha256": hashlib.sha256(self.source.read_bytes()).hexdigest()}
        (self.root / "manifest.json").write_text(json.dumps({"files": [row], "total": 1}))

    def build(self):
        return build_scripts(self.root, BASE / "compiler", self.output)

    def test_edit_and_rebuild(self):
        first = self.build()
        self.assertEqual(first["edited_or_added"], 0)
        self.assertEqual(first, self.build())
        with zipfile.ZipFile(self.output) as z:
            data = z.read("client/test.pyc")
            self.assertTrue(data.startswith(HEADER + b"c"))
            self.assertIn(b"client/test.py", data)
        self.source.write_bytes(b"print 'changed'\n")
        second = self.build()
        self.assertEqual(second["edited_or_added"], 1)
        self.assertNotEqual(first["archive_sha256"], second["archive_sha256"])

    def test_keep_last_good_archive(self):
        self.build()
        before = self.output.read_bytes()
        self.source.write_bytes(b"if :\n")
        with self.assertRaises(subprocess.CalledProcessError):
            self.build()
        self.assertEqual(before, self.output.read_bytes())
        self.source.write_bytes(b"x=1\0")
        with self.assertRaises(ValueError):
            self.build()
        self.source.unlink()
        with self.assertRaises(ValueError):
            self.build()
        self.assertEqual(before, self.output.read_bytes())
