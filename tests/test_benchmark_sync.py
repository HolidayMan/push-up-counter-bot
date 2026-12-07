import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from bot.benchmark_sync import sync


class BenchmarkSyncTest(unittest.TestCase):
    def test_relabel_deduplicate_and_remove(self):
        media = b"synthetic"
        sha = hashlib.sha256(media).hexdigest()
        labels = [dict(sha256=sha, count=3, exercise="pushup")]
        downloads = []

        def fetch(path):
            if path == "manifest":
                return io.BytesIO(json.dumps(labels).encode())
            self.assertEqual(path, "media/" + sha)
            downloads.append(path)
            return io.BytesIO(media)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(sync(root, fetch), 1)
            labels[0]["count"] = 4
            sync(root, fetch)
            sync(root, fetch)
            self.assertEqual(len(downloads), 1)
            (case,) = json.loads((root / "manifest.json").read_text())
            self.assertEqual(case["count"], 4)
            self.assertTrue(case["local_only"])
            self.assertEqual((root / case["path"]).read_bytes(), media)
            labels.clear()
            self.assertEqual(sync(root, fetch), 0)
            self.assertFalse((root / case["path"]).exists())

    def test_failed_or_revoked_download_is_not_published(self):
        media = b"test"
        sha = hashlib.sha256(media).hexdigest()
        label = dict(sha256=sha, count=2, exercise="squat")
        for corrupt in (True, False):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as td:
                snapshots = iter([[label], []])

                def fetch(path):
                    if path == "manifest":
                        return io.BytesIO(json.dumps(next(snapshots)).encode())
                    return io.BytesIO(b"wrong" if corrupt else media)

                root = Path(td)
                with self.assertRaises((ValueError, RuntimeError)):
                    sync(root, fetch)
                self.assertEqual(json.loads((root / "manifest.json").read_text()), [])
                self.assertFalse(list(root.glob("*.mp4")))
