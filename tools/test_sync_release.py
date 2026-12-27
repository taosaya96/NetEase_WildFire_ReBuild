"""Release checks use a disposable checkout without changing the working tree."""
import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from tools import sync_release as release


class ReleaseNotes(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((release.ROOT / "docs/releases.json").read_bytes())
        self.latest = self.data["releases"][0]

    def test_version_format_and_order(self):
        for value in ("1.0", "v2.0.0", "1.01.0", "1.0.0-rc1"):
            with self.subTest(value), self.assertRaises(ValueError):
                release.validate(dict(self.data, releases=[dict(self.latest, version=value)]))
        new = dict(self.latest, version="1.10.0")
        old = dict(self.latest, version="1.9.1")
        release.validate(dict(self.data, releases=[new, old]))
        for rows in ([old, new], [new, new], [dict(new, date="2000-01-01"), old]):
            with self.assertRaises(ValueError):
                release.validate(dict(self.data, releases=rows))

    def test_bad_input(self):
        for key, value in (("date", "2026-02-29"), ("changes", []),
                           ("summary", {"zh": "ok", "en": ""})):
            with self.assertRaises(ValueError):
                release.validate(dict(self.data, releases=[dict(self.latest, **{key: value})]))
        self.latest["changes"][0]["commit"] = "not-a-commit"
        with self.assertRaises(ValueError):
            release.validate(self.data)

    def test_unreleased_and_link_targets(self):
        change = deepcopy(self.latest["changes"][0])
        change.update(site=True, commit="0" * 40)
        self.data["unreleased"] = [change]
        for language, page in (("zh", "changelog.html"), ("en", "changelog.en.html")):
            for web in (False, True):
                _, md, file, html, _, strip = release.render(self.data, language, web)
                self.assertEqual(file, page)
                self.assertIn(f'href="{"docs/" if web else ""}{page}"', strip)
                self.assertIn('id="unreleased"', html)
                self.assertIn(release.BOARD + "/commit/" + change["commit"], md)
                self.assertIn(release.BOARD + "/commit/" + change["commit"], html)
                self.assertIn("v" + self.latest["version"], strip)

    def test_check_only_and_regeneration(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs/releases.json").write_text(json.dumps(self.data), "utf8")
            text = f"before\n{release.BEGIN}\n{release.END}\nafter\n"
            for name in ("README.md", "README.en.md", "docs/index.html", "docs/en.html"):
                (root / name).write_text(text, "utf8")
            with patch.object(release, "ROOT", root):
                with self.assertRaises(ValueError):
                    release.sync()
                self.assertFalse((root / "VERSION").exists())
                release.sync(write=True)
                release.sync()
                readme = root / "README.md"
                self.assertTrue(readme.read_text("utf8").startswith("before\n"))
                self.assertTrue(readme.read_text("utf8").endswith("\nafter\n"))
                (root / "VERSION").write_text("stale\n", "utf8")
                with self.assertRaisesRegex(ValueError, "VERSION"):
                    release.sync()
                self.assertEqual((root / "VERSION").read_text("utf8"), "stale\n")
                readme.write_text("no release markers\n", "utf8")
                with self.assertRaisesRegex(ValueError, "release block"):
                    release.sync(write=True)
                self.assertEqual(readme.read_text("utf8"), "no release markers\n")
                self.assertEqual((root / "VERSION").read_text("utf8"), "stale\n")
