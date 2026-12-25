"""Offline guard for the bilingual Kitty-style fuzz report (scripts/fuzz_report.py).

Ensures every Chinese string has an English counterpart and that an English
report carries no stray CJK, so the web console's EN mode never falls back to
Chinese. Pure in-process, no hardware or subprocess.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts")]

import fuzz_report  # noqa: E402


def has_cjk(text):
    return any("一" <= ch <= "鿿" for ch in text)


class ReportI18nTest(unittest.TestCase):
    def test_string_tables_have_matching_keys(self):
        self.assertEqual(set(fuzz_report.STR["zh"]), set(fuzz_report.STR["en"]),
                         "STR zh/en key sets differ")
        self.assertEqual(set(fuzz_report.SIGNATURES["zh"]), set(fuzz_report.SIGNATURES["en"]),
                         "SIGNATURES zh/en key sets differ")
        self.assertEqual(set(fuzz_report.MODE_LABELS["zh"]), set(fuzz_report.MODE_LABELS["en"]),
                         "MODE_LABELS zh/en key sets differ")

    def test_english_strings_are_not_chinese(self):
        for key, val in fuzz_report.STR["en"].items():
            self.assertFalse(has_cjk(val), f"English STR[{key!r}] still contains CJK: {val!r}")
        for key, val in fuzz_report.SIGNATURES["en"].items():
            self.assertFalse(has_cjk(val), f"English SIGNATURES[{key!r}] still contains CJK")

    def test_english_report_has_no_cjk_and_chinese_does(self):
        run = {"run": "t", "project": "p", "port": "COM9", "mode": "stage",
               "base": "hid", "seed": 1, "started_utc": "2026-01-01T00:00:00Z", "stages": None}
        crash = [{"case": 1, "mutation": "m", "signature": "reset-loop",
                  "detected_utc": "x", "last_event": "usb.reset", "last_event_utc": "y",
                  "host_alive": False, "trace": "case-99.jsonl", "replay": "r"}]
        summary = [{"case": 1, "mutation": "m", "configured": False, "target": "hid",
                    "field": "f", "setups": 1, "set_configuration": 0, "resets": 5,
                    "stalls": 0, "config_latency_ms": None, "host_alive": False, "wedge": "reset-loop"}]
        out = ROOT / "fuzz-results"
        en_struct = fuzz_report.build_structured_report(out, run, summary, crash, "en")
        en_md = fuzz_report.build_markdown(en_struct, summary, crash, out, "en")
        self.assertFalse(has_cjk(en_md), "English report must not contain CJK")
        self.assertIn("Verdict: FAIL", en_md)

        zh_struct = fuzz_report.build_structured_report(out, run, summary, crash, "zh")
        zh_md = fuzz_report.build_markdown(zh_struct, summary, crash, out, "zh")
        self.assertTrue(has_cjk(zh_md), "Chinese report must contain CJK")

    def test_run_error_is_preserved_in_the_report(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "run_error.json").write_text(json.dumps({
                "schema": "fd21c-run-error-v1", "kind": "run_aborted",
                "phase": "preflight", "reason": "preflight failed"}), encoding="utf-8")
            run = {"run": "t", "project": "p", "port": "COM9", "mode": "stage",
                   "base": "hid", "seed": 1, "started_utc": "2026-01-01T00:00:00Z", "stages": None}
            en = fuzz_report.build_structured_report(out, run, [], [], "en")
            en_md = fuzz_report.build_markdown(en, [], [], out, "en")
            self.assertEqual(en["run_error"]["phase"], "preflight")
            self.assertIn("Abort reason", en_md)
            self.assertIn("preflight failed", en_md)
            zh = fuzz_report.build_structured_report(out, run, [], [], "zh")
            zh_md = fuzz_report.build_markdown(zh, [], [], out, "zh")
            self.assertIn("中止原因", zh_md)
            self.assertIn("preflight failed", zh_md)


if __name__ == "__main__":
    unittest.main()
