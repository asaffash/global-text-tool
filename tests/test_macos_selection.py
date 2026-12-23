import subprocess
import sys
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "macos" / "convert_selection.py"


class MacSelectionTests(unittest.TestCase):
    def test_preserves_selection_boundaries(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], input="tbh".encode("utf-8"),
            capture_output=True, check=True,
        )
        self.assertEqual(result.stdout.decode("utf-8"), "אני")

    def test_preserves_newlines(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], input=b"tbh\n", capture_output=True,
            check=True,
        )
        self.assertEqual(result.stdout.decode("utf-8"), "אני\n")


if __name__ == "__main__":
    unittest.main()
