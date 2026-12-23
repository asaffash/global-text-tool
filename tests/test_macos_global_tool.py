import unittest
from unittest.mock import patch

from macos import global_tool


class FakePasteboard:
    def __init__(self, initial_text=None):
        self._text = initial_text
        self._count = 0
        self.history = []

    def change_count(self):
        return self._count

    def get_text(self):
        return self._text

    def set_text(self, text):
        self._text = text
        self._count += 1
        self.history.append(("set", text))

    def simulate_external_copy(self, text):
        self._text = text
        self._count += 1


class ParseHotkeyTests(unittest.TestCase):
    def test_ctrl_f(self):
        keycode, mods = global_tool.parse_hotkey("ctrl+f")
        self.assertEqual(keycode, global_tool.KEYCODE_MAP["f"])
        self.assertEqual(mods, global_tool.FLAG_CONTROL)

    def test_ctrl_alt_r_and_aliases(self):
        expected = (
            global_tool.KEYCODE_MAP["r"],
            global_tool.FLAG_CONTROL | global_tool.FLAG_ALTERNATE,
        )
        self.assertEqual(global_tool.parse_hotkey("ctrl+alt+r"), expected)
        self.assertEqual(global_tool.parse_hotkey("Control + Option + R"), expected)

    def test_invalid_hotkeys_raise(self):
        with self.assertRaises(ValueError):
            global_tool.parse_hotkey("")
        with self.assertRaises(ValueError):
            global_tool.parse_hotkey("ctrl+")
        with self.assertRaises(ValueError):
            global_tool.parse_hotkey("ctrl+a+b")
        with self.assertRaises(ValueError):
            global_tool.parse_hotkey("ctrl+unknownkey")


class MacGlobalTextToolTests(unittest.TestCase):
    def test_flips_selected_text_and_restores_clipboard(self):
        board = FakePasteboard(initial_text="original clipboard")
        sent = []

        def send_shortcut(keycode):
            sent.append(keycode)
            if keycode == global_tool.COPY_KEYCODE:
                board.simulate_external_copy("tbh")
            elif keycode == global_tool.PASTE_KEYCODE:
                self.assertEqual(board.get_text(), "אני")

        tool = global_tool.MacGlobalTextTool(
            pasteboard=board,
            send_shortcut=send_shortcut,
            wait_for_modifiers=lambda: None,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        with patch("macos.global_tool.time.sleep"):
            tool.run_flip()

        self.assertEqual(
            sent, [global_tool.COPY_KEYCODE, global_tool.PASTE_KEYCODE]
        )
        self.assertEqual(board.get_text(), "original clipboard")

    def test_no_selection_leaves_clipboard_untouched(self):
        board = FakePasteboard(initial_text="keep me")
        sent = []

        tool = global_tool.MacGlobalTextTool(
            pasteboard=board,
            send_shortcut=sent.append,
            wait_for_modifiers=lambda: None,
            get_modifiers=lambda: 0,
            copy_timeout=0.05,
            paste_settle=0.0,
        )
        tool.run_flip()

        self.assertEqual(sent, [global_tool.COPY_KEYCODE])
        self.assertEqual(board.get_text(), "keep me")
        self.assertEqual(board.history, [])

    def test_retries_copy_after_modifier_release_when_first_copy_ignored(self):
        board = FakePasteboard(initial_text="orig")
        sent = []
        waited = []

        def send_shortcut(keycode):
            sent.append(keycode)
            if keycode == global_tool.COPY_KEYCODE and len(sent) == 2:
                board.simulate_external_copy("tbh")

        tool = global_tool.MacGlobalTextTool(
            pasteboard=board,
            send_shortcut=send_shortcut,
            wait_for_modifiers=lambda: waited.append(True),
            get_modifiers=lambda: global_tool.FLAG_CONTROL,
            copy_timeout=0.25,
            paste_settle=0.0,
        )
        with patch.object(global_tool, "RETRY_COPY_AFTER_SECONDS", 0.0):
            tool.run_flip()

        self.assertEqual(waited, [True])
        self.assertEqual(
            sent,
            [
                global_tool.COPY_KEYCODE,
                global_tool.COPY_KEYCODE,
                global_tool.PASTE_KEYCODE,
            ],
        )
        self.assertEqual(board.get_text(), "orig")

    def test_unchanged_text_skips_paste_and_restores_clipboard(self):
        board = FakePasteboard(initial_text="keep me")
        sent = []

        def send_shortcut(keycode):
            sent.append(keycode)
            if keycode == global_tool.COPY_KEYCODE:
                board.simulate_external_copy("12345")

        tool = global_tool.MacGlobalTextTool(
            pasteboard=board,
            send_shortcut=send_shortcut,
            wait_for_modifiers=lambda: None,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        tool.run_flip()

        self.assertEqual(sent, [global_tool.COPY_KEYCODE])
        self.assertEqual(board.get_text(), "keep me")

    def test_missing_accessibility_permission_returns_nonzero(self):
        with patch.object(
            global_tool, "ensure_accessibility_permission", return_value=False
        ):
            code = global_tool.run_global_listener("ctrl+f")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
