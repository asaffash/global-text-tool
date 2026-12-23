"""Convert UTF-8 text supplied by a macOS Automator Quick Action."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.flip_cli import flip_text


def main() -> None:
    selected_text = sys.stdin.buffer.read().decode("utf-8")
    sys.stdout.buffer.write(flip_text(selected_text).encode("utf-8"))


if __name__ == "__main__":
    main()
