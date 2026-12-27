"""Exercise inventory validation using only synthetic files."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.check_exports import audit, local_file


class ExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.original, self.export = root / "original", root / "export"
        self.original.mkdir()
        (self.original / "test.bag").write_bytes(b"sample")
        self.manifest = self.export / "unpack-manifests/test.json"
        self.manifest.parent.mkdir(parents=True)
        rows = []
        for key, name, status, out, data in [
            ("00000000", None, "decoded-payload; resource path unavailable",
             "__bag_unresolved__/test/00000000.bin", b""),
            ("00000001", "test/example", "verified-decoded-payload", "test/example", b"hello"),
            ("00000002", "test/damaged", "raw-record-preserved; decode failed",
             "__bag_unresolved__/test/00000002.record", b"raw"),
        ]:
            file = self.export / "res" / out
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
            rows.append(dict(key=key, resource=name, status=status, output=out,
                             decoded_size=len(data), sha256=hashlib.sha256(data).hexdigest()))
        self.spec = dict(schema=1, package="test", records=rows, entries=3, bag_index_entries=3,
                         all_records_restored=True, named_entries=1, path_mapped_entries=2,
                         raw_record_entries=1, unresolved_entries=2, decoded_bytes=8,
                         source_bag="unused", source_bag_sha256=hashlib.sha256(b"sample").hexdigest())

    def run_audit(self):
        self.manifest.write_text(json.dumps(self.spec), encoding="utf-8")
        return audit(self.original, self.export)

    def test_keep_path_identity_separate_from_content(self):
        result = self.run_audit()
        self.assertEqual(result["files"], 3)
        self.assertEqual(result["mapped"], 2)
        for name in ("archives", "anonymous", "named", "raw", "unmapped", "empty_zero_key"):
            self.assertEqual(result[name], 1)

    def test_reject_changed_export_even_when_size_matches(self):
        (self.export / "res/test/example").write_bytes(b"world")
        with self.assertRaisesRegex(ValueError, "Digest mismatch"):
            self.run_audit()

    def test_reject_wrong_archive(self):
        (self.original / "test.bag").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "Digest mismatch"):
            self.run_audit()

    def test_reject_missing_manifest(self):
        (self.original / "other.bag").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "no matching manifest"):
            self.run_audit()

    def test_reject_duplicate_keys(self):
        self.spec["records"][1]["key"] = "00000000"
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            self.run_audit()

    def test_reject_unsafe_paths(self):
        for path in ("..", "../other", "X:/other", "/other", r"\\server\file", "file:stream", "dir/.. /other"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                local_file(self.original, path)


if __name__ == "__main__":
    unittest.main()
