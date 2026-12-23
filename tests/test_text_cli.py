import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TextCliTests(unittest.TestCase):
    def test_argument(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "text_cli.py"), "tbh"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        self.assertEqual(result.stdout.strip(), "אני")

    def test_standard_input(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "text_cli.py")], input="tbh\n",
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        self.assertEqual(result.stdout, "אני\n")


if __name__ == "__main__":
    unittest.main()
