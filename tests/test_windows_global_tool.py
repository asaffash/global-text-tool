import ctypes
import unittest
from unittest.mock import Mock, patch

import main


class FakeClipboard:
    def __init__(self, initial_text="original clipboard"):
        self.text = initial_text
        self.seq = 1
        self.history = []

    def copy(self, value):
        self.text = value
        self.seq += 1
        self.history.append(("copy", value))

    def paste(self):
        self.history.append(("paste", self.text))
        return self.text

    def get_sequence(self):
        return self.seq

    def simulate_external_copy(self, value):
        self.text = value
        self.seq += 1


class FakeUser32:
    def __init__(self, scan_map=None, send_return=None):
        self.scan_map = scan_map or {
            main.VK_CONTROL: 0x1D,
            main.VK_C: 0x2E,
            main.VK_V: 0x2F,
        }
        self.send_return = send_return
        self.calls = []
        self.pressed_keys = set()

    def MapVirtualKeyW(self, vk, map_type):
        self.assert_map_type = map_type
        return self.scan_map.get(vk, 0)

    def SendInput(self, count, inputs, cb_size):
        batch = []
        for idx in range(count):
            ki = inputs[idx]._input.ki
            batch.append((ki.wVk, ki.wScan, ki.dwFlags, cb_size))
        self.calls.append(batch)
        return count if self.send_return is None else self.send_return

    def GetAsyncKeyState(self, vk):
        return -0x8000 if vk in self.pressed_keys else 0


class WinInputStructTests(unittest.TestCase):
    def test_input_struct_size_matches_win32_abi(self):
        input_cls, _, _ = main._build_win_input_types()
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(input_cls), expected)

    def test_send_ctrl_c_and_v_use_physical_virtual_keycodes(self):
        user32 = FakeUser32()
        input_cls, _, _ = main._build_win_input_types()
        expected_size = ctypes.sizeof(input_cls)

        with patch("main.time.sleep"):
            main._send_win_ctrl_shortcut(main.VK_C, user32=user32)
            main._send_win_ctrl_shortcut(main.VK_V, user32=user32)

        self.assertEqual(
            user32.calls,
            [
                [
                    (main.VK_CONTROL, 0x1D, 0, expected_size),
                    (main.VK_C, 0x2E, 0, expected_size),
                ],
                [
                    (main.VK_C, 0x2E, main.KEYEVENTF_KEYUP, expected_size),
                    (main.VK_CONTROL, 0x1D, main.KEYEVENTF_KEYUP, expected_size),
                ],
                [
                    (main.VK_CONTROL, 0x1D, 0, expected_size),
                    (main.VK_V, 0x2F, 0, expected_size),
                ],
                [
                    (main.VK_V, 0x2F, main.KEYEVENTF_KEYUP, expected_size),
                    (main.VK_CONTROL, 0x1D, main.KEYEVENTF_KEYUP, expected_size),
                ],
            ],
        )

    def test_send_input_short_count_logs_warning(self):
        user32 = FakeUser32(send_return=0)
        with patch("main.time.sleep"), patch("main.logging.warning") as warn:
            main._send_win_ctrl_shortcut(main.VK_V, user32=user32)
        warn.assert_called_once()

    def test_modifier_release_detection(self):
        user32 = FakeUser32()
        self.assertFalse(main._win_are_modifiers_pressed(user32=user32))
        for vk in (main.VK_CONTROL, main.VK_MENU, main.VK_SHIFT):
            user32.pressed_keys = {vk}
            self.assertTrue(main._win_are_modifiers_pressed(user32=user32))

    def test_wait_for_modifiers_returns_immediately_when_released(self):
        checks = []

        def is_pressed():
            checks.append(True)
            return False

        with patch("main.time.sleep") as sleep:
            main._wait_for_win_modifiers_release(timeout=0.3, is_pressed=is_pressed)

        self.assertEqual(len(checks), 1)
        sleep.assert_not_called()


class WindowsGlobalTextToolTests(unittest.TestCase):
    def test_flips_hebrew_and_english_without_clearing_clipboard(self):
        clip = FakeClipboard(initial_text="keep me")
        sent = []
        waited = []

        def send_shortcut(vk):
            sent.append(vk)
            if vk == main.VK_C:
                clip.simulate_external_copy("tbh")
            elif vk == main.VK_V:
                self.assertEqual(clip.text, "אני")

        tool = main.GlobalTextTool(
            send_shortcut=send_shortcut,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: waited.append(True),
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        with patch("main.time.sleep"):
            tool.run_flip()

        self.assertEqual(waited, [True])
        self.assertEqual(sent, [main.VK_C, main.VK_V])
        self.assertEqual(clip.text, "keep me")
        self.assertEqual(
            [item for item in clip.history if item[0] == "copy"],
            [("copy", "אני"), ("copy", "keep me")],
        )

    def test_no_selection_leaves_clipboard_untouched(self):
        clip = FakeClipboard(initial_text="keep me")
        sent = []

        tool = main.GlobalTextTool(
            send_shortcut=sent.append,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: None,
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.05,
            paste_settle=0.0,
        )
        tool.run_flip()

        self.assertEqual(sent, [main.VK_C])
        self.assertEqual(clip.text, "keep me")
        self.assertEqual([item for item in clip.history if item[0] == "copy"], [])

    def test_retries_copy_and_handles_transient_empty_clipboard(self):
        clip = FakeClipboard(initial_text="orig")
        sent = []
        paste_calls = 0

        def send_shortcut(vk):
            sent.append(vk)
            if vk == main.VK_C and len(sent) == 2:
                # App emptied clipboard and bumped sequence, then filled it on next read.
                clip.simulate_external_copy("")

        def paste():
            nonlocal paste_calls
            paste_calls += 1
            if paste_calls == 2:
                return ""
            if paste_calls == 3:
                clip.text = "tbh"
            return clip.text

        tool = main.GlobalTextTool(
            send_shortcut=send_shortcut,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: None,
            copy_text=clip.copy,
            paste_text=paste,
            copy_timeout=0.25,
            paste_settle=0.0,
        )
        with patch.object(main, "RETRY_COPY_AFTER_SECONDS", 0.0):
            tool.run_flip()

        self.assertEqual(sent, [main.VK_C, main.VK_C, main.VK_V])
        self.assertEqual(clip.text, "orig")

    def test_unchanged_text_skips_paste_and_restores_clipboard(self):
        clip = FakeClipboard(initial_text="orig")
        sent = []

        def send_shortcut(vk):
            sent.append(vk)
            if vk == main.VK_C:
                clip.simulate_external_copy("12345")

        tool = main.GlobalTextTool(
            send_shortcut=send_shortcut,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: None,
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        tool.run_flip()

        self.assertEqual(sent, [main.VK_C])
        self.assertEqual(clip.text, "orig")

    def test_same_text_as_clipboard_still_detected_via_sequence_number(self):
        clip = FakeClipboard(initial_text="tbh")
        sent = []

        def send_shortcut(vk):
            sent.append(vk)
            if vk == main.VK_C:
                clip.simulate_external_copy("tbh")
            elif vk == main.VK_V:
                self.assertEqual(clip.text, "אני")

        tool = main.GlobalTextTool(
            send_shortcut=send_shortcut,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: None,
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        with patch("main.time.sleep"):
            tool.run_flip()

        self.assertEqual(sent, [main.VK_C, main.VK_V])
        self.assertEqual(clip.text, "tbh")

    def test_windows_main_starts_flip_thread_immediately(self):
        fake_keyboard = Mock()
        fake_keyboard.wait.side_effect = KeyboardInterrupt()
        fake_thread = Mock()

        def capture_hotkey(hotkey, callback):
            self.assertEqual(hotkey, "ctrl+alt+r")
            callback()

        fake_keyboard.add_hotkey.side_effect = capture_hotkey

        with patch.object(main.sys, "platform", "win32"), patch.object(
            main, "HOTKEY", "ctrl+alt+r"
        ), patch.object(
            main.sys, "argv", ["main.py"]
        ), patch.dict("sys.modules", {"keyboard": fake_keyboard}), patch(
            "main.threading.Thread", return_value=fake_thread
        ) as thread_cls, patch(
            "main.threading.Timer"
        ) as timer_cls:
            main.main()

        timer_cls.assert_not_called()
        thread_cls.assert_called_once()
        fake_thread.start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
