import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks.exercises import main


class BenchmarkBackendPolicyTest(unittest.TestCase):
    def prepare_manifest(self, root, *cases):
        media = b"synthetic benchmark fixture"
        (root / "clip.mp4").write_bytes(media)
        manifest = root / "manifest.json"
        manifest.write_text(
            json.dumps(
                [
                    dict(
                        id=f"case-{index}",
                        path="clip.mp4",
                        sha256=hashlib.sha256(media).hexdigest(),
                        exercise="pushup",
                        count=3,
                        **case,
                    )
                    for index, case in enumerate(cases)
                ]
            )
        )
        return manifest

    def run_benchmark(self, manifest, backend):
        with (
            patch("sys.argv", ["exercises", str(manifest), "--backend", backend]),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return main()

    @patch("benchmarks.exercises.best_effort_count")
    def test_separately_authorized_manifest_supports_both_backends(self, analyze):
        analyze.return_value = dict(status="counted", exercise="pushup", count=3)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = self.prepare_manifest(root, {})
            for backend in ("offline", "api"):
                with self.subTest(backend=backend):
                    self.assertEqual(self.run_benchmark(manifest, backend), 0)
                    self.assertEqual(
                        analyze.call_args.args[1:], (backend, root / "cache")
                    )

    @patch("benchmarks.exercises.best_effort_count")
    def test_local_only_batch_rejects_api_before_analyzing_any_case(self, analyze):
        with tempfile.TemporaryDirectory() as temporary:
            manifest = self.prepare_manifest(Path(temporary), {}, {"local_only": True})
            with self.assertRaises(SystemExit) as error:
                self.run_benchmark(manifest, "api")
            self.assertEqual(error.exception.code, 2)
            analyze.assert_not_called()

    @patch("benchmarks.exercises.best_effort_count")
    def test_local_only_fixture_supports_offline_without_persistent_cache(
        self, analyze
    ):
        analyze.return_value = dict(status="counted", exercise="pushup", count=3)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = self.prepare_manifest(root, {"local_only": True})
            self.assertEqual(self.run_benchmark(manifest, "offline"), 0)
            clip, backend, cache = analyze.call_args.args
            self.assertEqual(backend, "offline")
            self.assertEqual(cache, clip.parent / "cache")
            self.assertNotEqual(cache, root / "cache")
            self.assertFalse(clip.parent.exists())
