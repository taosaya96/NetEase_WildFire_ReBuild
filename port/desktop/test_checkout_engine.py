"""Offline tests using a small local Git repository. Never starts the client."""
from pathlib import Path
import unittest
import uuid

if __package__:
    from . import checkout_engine as engine
else:
    import checkout_engine as engine


class Checkout(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / "build"
        self.root = base / (".bw-stage-test-" + uuid.uuid4().hex)
        self.source, self.dest = self.root / "source", self.root / "new"
        repo = self.source / "sample"
        repo.mkdir(parents=True)
        self.addCleanup(engine.remove_staging, self.root, base)
        self.git = lambda *args: engine.git(repo, *args)
        self.git("init", "-q")
        self.git("remote", "add", "origin", "https://example.invalid/fixture.git")
        self.git("config", "core.longpaths", "true")
        self.long = "engine/" + "long-path/" * 22 + "client.cpp"
        for name in ["LICENSE", self.long, "engine/demo.wav", "other-game/example.cpp"]:
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "fixture", "--no-gpg-sign")
        self.git("sparse-checkout", "set", "engine")
        self.project = engine.Project("sample", "https://example.invalid/fixture.git",
                                      self.git("rev-parse", "HEAD").decode().strip(),
                                      ("engine",), ("LICENSE",))

    def test_offline_sparse_long_paths_and_repeat(self):
        engine.prepare(self.dest, local=self.source, projects=(self.project,))
        repo = self.dest / "sample"
        self.assertGreater(len(str(repo / self.long)), 260)
        self.assertEqual((repo / self.long).read_bytes(), self.long.encode())
        self.assertFalse((repo / "engine/demo.wav").exists())
        self.assertFalse((repo / "other-game").exists())
        self.assertFalse((repo / ".git/objects/info/alternates").exists())
        original_index = (repo / ".git/index").stat().st_mtime_ns
        engine.prepare(self.dest, check=True, projects=(self.project,))
        self.assertEqual(original_index, (repo / ".git/index").stat().st_mtime_ns)

    def test_changed_file_is_preserved(self):
        changed = self.source / "sample/LICENSE"
        changed.write_bytes(b"local edit")
        with self.assertRaisesRegex(RuntimeError, "local changes"):
            engine.prepare(self.source, projects=(self.project,))
        self.assertEqual(changed.read_bytes(), b"local edit")

    def test_missing_directory_in_check_mode_is_not_created(self):
        with self.assertRaises(FileNotFoundError):
            engine.prepare(self.dest, check=True, projects=(self.project,))
        self.assertFalse(self.dest.exists())

    def test_unexpected_origin_and_partial_tree_are_rejected(self):
        self.git("sparse-checkout", "set", "other-game")
        with self.assertRaisesRegex(RuntimeError, "missing"):
            engine.verify(self.source / "sample", self.project)
        self.git("remote", "set-url", "origin", "https://example.invalid/unrelated.git")
        with self.assertRaisesRegex(RuntimeError, "expected"):
            engine.verify(self.source / "sample", self.project)


if __name__ == "__main__":
    unittest.main()
