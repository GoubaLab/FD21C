"""Offline checks for target-bound stage baseline selection."""
import sys
import tempfile
import unittest
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(WEB_DIR))

import server  # noqa: E402


class StageBaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_out = server.FUZZ_OUT
        server.FUZZ_OUT = Path(self.tmp.name)
        self.pdir = server.FUZZ_OUT / "p1"
        self.pdir.mkdir()
        self.project = {"id": "p1", "base": "cdc"}

    def tearDown(self):
        server.FUZZ_OUT = self.old_out
        self.tmp.cleanup()

    def write_baseline(self, meta=None):
        (self.pdir / "baseline.jsonl").write_text('{"event":"usb.setup"}\n')
        if meta is not None:
            import json
            (self.pdir / "baseline.meta.json").write_text(json.dumps(meta))

    def test_missing_baseline_is_rejected_no_foreign_fallback(self):
        self.assertIsNone(server.pick_stage_baseline(self.project, "cdc"))

    def test_matching_meta_is_accepted(self):
        self.write_baseline({"project": "p1", "base": "cdc"})
        self.assertEqual(server.pick_stage_baseline(self.project, "cdc"), self.pdir / "baseline.jsonl")

    def test_wrong_base_or_project_meta_is_rejected(self):
        self.write_baseline({"project": "p1", "base": "hid"})
        with self.assertRaises(server.BadRequest):
            server.pick_stage_baseline(self.project, "cdc")

    def test_wrong_project_meta_is_rejected(self):
        self.write_baseline({"project": "other", "base": "cdc"})
        with self.assertRaises(server.BadRequest):
            server.pick_stage_baseline(self.project, "cdc")

    def test_legacy_baseline_without_meta_still_works(self):
        self.write_baseline()
        self.assertEqual(server.pick_stage_baseline(self.project, "cdc"), self.pdir / "baseline.jsonl")

    def test_custom_stages_take_priority(self):
        self.write_baseline({"project": "p1", "base": "cdc"})
        (self.pdir / "stages.json").write_text("[]")
        self.assertEqual(server.pick_stage_baseline(self.project, "cdc"), self.pdir / "stages.json")


if __name__ == "__main__":
    unittest.main()
