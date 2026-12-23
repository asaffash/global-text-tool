"""Text manipulation actions."""
from core.flip_cli import flip_text


def flip_selected_text(text: str) -> str:
    """Convert selected text between Hebrew and English keyboard layouts."""
    return flip_text(text)
