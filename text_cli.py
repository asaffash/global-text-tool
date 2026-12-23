"""Convert Hebrew/English keyboard-layout text in the terminal."""

import argparse
import sys

from core.flip_cli import flip_text


def main() -> None:
    # Use UTF-8 for redirected text on every platform.
    if not sys.stdin.isatty():
        sys.stdin.reconfigure(encoding="utf-8")
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text", nargs="?", help="Text to convert")
    args = parser.parse_args()

    if args.text is not None:
        text = args.text
    elif sys.stdin.isatty():
        text = input("Text: ")
    else:
        text = sys.stdin.read()

    print(flip_text(text), end="" if text.endswith("\n") else "\n")


if __name__ == "__main__":
    main()
