"""Guard shell entrypoints against accidental CRLF (setup.sh \r regressions)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class ShellLineEndingsTest(unittest.TestCase):
    def test_shell_entrypoints_are_lf_only(self):
        scripts = sorted([*ROOT.glob("*.sh"), *ROOT.glob("*.command")])
        self.assertGreaterEqual(len(scripts), 5)
        for path in scripts:
            with self.subTest(script=path.name):
                self.assertNotIn(b"\r", path.read_bytes(), f"{path.name} contains CR; must be LF")

    def test_gitattributes_pins_shell_to_lf(self):
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("*.sh text eol=lf", attrs)
        self.assertIn("*.command text eol=lf", attrs)


if __name__ == "__main__":
    unittest.main()
