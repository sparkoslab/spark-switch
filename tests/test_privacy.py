"""The privacy gate on this repo itself: every file, and everything ever committed."""
import subprocess
import sys
import unittest

from .helpers import ROOT


class Gate(unittest.TestCase):
    @unittest.skipUnless((ROOT / ".git").exists(), "this copy has no git history")
    def test_nothing_personal(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts/privacy_gate.py")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("privacy gate: 0 hits", r.stdout)

    def test_the_page_loads_nothing_from_elsewhere(self):
        for p in (ROOT / "spark_switch/web").iterdir():
            text = p.read_text(encoding="utf-8")
            for sign in ("src=\"http", "@import", "url(http", "<link rel=\"stylesheet\" href=\"http", "fetch('http"):
                self.assertNotIn(sign, text, p.name)


if __name__ == "__main__":
    unittest.main()
