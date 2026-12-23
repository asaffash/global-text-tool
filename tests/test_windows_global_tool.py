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
    def __init__(self, scan_map=None, send_return=None, register_result=1):
        self.scan_map = (
            scan_map
            if scan_map is not None
            else {
                main.VK_CONTROL: 0x1D,
                main.VK_C: 0x2E,
                main.VK_V: 0x2F,
                main.VK_INSERT: 0x52,
            }
        )
        self.send_return = send_return
        self.register_result = register_result
        self.calls = []
        self.pressed_keys = set()
        self.registered = []
        self.unregistered = []
        self.messages = []
        self.wait_calls = 0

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

    def RegisterHotKey(self, hwnd, hotkey_id, modifiers, vk):
        self.registered.append((hwnd, hotkey_id, modifiers, vk))
        return self.register_result

    def UnregisterHotKey(self, hwnd, hotkey_id):
        self.unregistered.append((hwnd, hotkey_id))
        return 1

    def MsgWaitForMultipleObjects(self, count, handles, wait_all, timeout_ms, wake_mask):
        self.wait_calls += 1
        if self.wait_calls > 1:
            raise KeyboardInterrupt()
        return 0

    def PeekMessageW(self, msg_ptr, hwnd, msg_min, msg_max, remove_flag):
        if not self.messages:
            return 0
        message, wparam = self.messages.pop(0)
        msg_cls = main._build_win_msg_type()
        target = ctypes.cast(msg_ptr, ctypes.POINTER(msg_cls)).contents
        target.message = message
        target.wParam = wparam
        return 1


class ParseWinHotkeyTests(unittest.TestCase):
    def test_ctrl_alt_r_and_aliases(self):
        expected = (main.MOD_CONTROL | main.MOD_ALT, main.VK_R)
        self.assertEqual(main.parse_win_hotkey("ctrl+alt+r"), expected)
        self.assertEqual(main.parse_win_hotkey("Control + Option + R"), expected)

    def test_digits_and_function_keys(self):
        self.assertEqual(main.parse_win_hotkey("ctrl+1"), (main.MOD_CONTROL, ord("1")))
        self.assertEqual(
            main.parse_win_hotkey("ctrl+shift+f12"),
            (main.MOD_CONTROL | main.MOD_SHIFT, 0x7B),
        )

    def test_invalid_hotkeys_raise(self):
        for bad in ("", "ctrl+", "ctrl+a+b", "ctrl+unknownkey", "ctrl+f25"):
            with self.assertRaises(ValueError):
                main.parse_win_hotkey(bad)


class WinInputStructTests(unittest.TestCase):
    def test_input_struct_size_matches_win32_abi(self):
        input_cls, _, _ = main._build_win_input_types()
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(input_cls), expected)

    def test_msg_struct_size_matches_win32_abi(self):
        msg_cls = main._build_win_msg_type()
        expected = 48 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(msg_cls), expected)

    def test_send_ctrl_c_v_and_insert_use_physical_virtual_keycodes(self):
        user32 = FakeUser32()
        input_cls, _, _ = main._build_win_input_types()
        expected_size = ctypes.sizeof(input_cls)

        with patch("main.time.sleep"):
            main._send_win_ctrl_shortcut(main.VK_C, user32=user32)
            main._send_win_ctrl_shortcut(main.VK_V, user32=user32)
            main._send_win_ctrl_shortcut(main.VK_INSERT, user32=user32)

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
                [
                    (main.VK_CONTROL, 0x1D, 0, expected_size),
                    (main.VK_INSERT, 0x52, main.KEYEVENTF_EXTENDEDKEY, expected_size),
                ],
                [
                    (
                        main.VK_INSERT,
                        0x52,
                        main.KEYEVENTF_EXTENDEDKEY | main.KEYEVENTF_KEYUP,
                        expected_size,
                    ),
                    (main.VK_CONTROL, 0x1D, main.KEYEVENTF_KEYUP, expected_size),
                ],
            ],
        )

    def test_scan_code_falls_back_when_map_virtual_key_returns_zero(self):
        user32 = FakeUser32(scan_map={})
        self.assertEqual(main._get_scan_code(user32, main.VK_CONTROL), 0x1D)
        self.assertEqual(main._get_scan_code(user32, main.VK_C), 0x2E)
        self.assertEqual(main._get_scan_code(user32, main.VK_V), 0x2F)
        self.assertEqual(main._get_scan_code(user32, main.VK_INSERT), 0x52)

    def test_send_input_short_count_logs_warning(self):
        user32 = FakeUser32(send_return=0)
        with patch("main.time.sleep"), patch("main.logging.warning") as warn:
            main._send_win_ctrl_shortcut(main.VK_V, user32=user32)
        warn.assert_called_once()

    def test_modifier_release_detection_tracks_left_and_right_keys(self):
        user32 = FakeUser32()
        self.assertEqual(main._win_pressed_modifiers(user32=user32), [])
        self.assertFalse(main._win_are_modifiers_pressed(user32=user32))
        user32.pressed_keys = {main.VK_LCONTROL, main.VK_RMENU, main.VK_LSHIFT}
        self.assertEqual(
            main._win_pressed_modifiers(user32=user32),
            ["LCTRL", "RALT", "LSHIFT"],
        )
        self.assertTrue(main._win_are_modifiers_pressed(user32=user32))

    def test_wait_for_modifiers_returns_immediately_when_released(self):
        checks = []

        def get_pressed():
            checks.append(True)
            return []

        with patch("main.time.sleep") as sleep:
            stuck = main._wait_for_win_modifiers_release(
                timeout=0.3, get_pressed=get_pressed
            )

        self.assertEqual(stuck, [])
        self.assertEqual(len(checks), 1)
        sleep.assert_not_called()

    def test_wait_for_modifiers_warns_and_returns_stuck_keys_on_timeout(self):
        with patch("main.logging.warning") as warn:
            stuck = main._wait_for_win_modifiers_release(
                timeout=0.01, get_pressed=lambda: ["RALT"]
            )
        self.assertEqual(stuck, ["RALT"])
        warn.assert_called_once()


class WindowsHotkeyListenerTests(unittest.TestCase):
    def test_registers_layout_independent_hotkey_and_dispatches_wm_hotkey(self):
        user32 = FakeUser32()
        user32.messages = [(main.WM_HOTKEY, main.WIN_HOTKEY_ID)]
        fake_app = Mock()
        fake_thread = Mock()

        with patch("main.threading.Thread", return_value=fake_thread) as thread_cls:
            code = main.run_win_global_listener(
                "ctrl+alt+r", user32=user32, app=fake_app
            )

        self.assertEqual(code, 0)
        self.assertEqual(
            user32.registered,
            [
                (
                    None,
                    main.WIN_HOTKEY_ID,
                    main.MOD_CONTROL | main.MOD_ALT | main.MOD_NOREPEAT,
                    main.VK_R,
                )
            ],
        )
        self.assertEqual(user32.unregistered, [(None, main.WIN_HOTKEY_ID)])
        thread_cls.assert_called_once_with(target=fake_app.run_flip, daemon=True)
        fake_thread.start.assert_called_once()

    def test_register_hotkey_failure_returns_nonzero(self):
        user32 = FakeUser32(register_result=0)
        with patch("main.logging.error") as err:
            code = main.run_win_global_listener("ctrl+alt+r", user32=user32, app=Mock())
        self.assertEqual(code, 1)
        err.assert_called_once()
        self.assertEqual(user32.unregistered, [])

    def test_windows_main_uses_native_listener(self):
        with patch.object(main.sys, "platform", "win32"), patch.object(
            main, "HOTKEY", "ctrl+alt+r"
        ), patch.object(main.sys, "argv", ["main.py"]), patch.object(
            main, "run_win_global_listener", return_value=0
        ) as listener:
            main.main()
        listener.assert_called_once_with("ctrl+alt+r")

    def test_windows_main_exits_nonzero_when_listener_fails(self):
        with patch.object(main.sys, "platform", "win32"), patch.object(
            main, "HOTKEY", "ctrl+alt+r"
        ), patch.object(main.sys, "argv", ["main.py"]), patch.object(
            main, "run_win_global_listener", return_value=1
        ):
            with self.assertRaises(SystemExit) as ctx:
                main.main()
        self.assertEqual(ctx.exception.code, 1)


class WindowsGlobalTextToolTests(unittest.TestCase):
    def test_flips_hebrew_and_english_without_clearing_clipboard(self):
        clip = FakeClipboard(initial_text="keep me")
        sent = []
        waited = []

        def send_shortcut(vk):
            sent.append(vk)
            if vk == main.VK_C:
                clip.simulate_external_copy("אני")
            elif vk == main.VK_V:
                self.assertEqual(clip.text, "tbh")

        tool = main.GlobalTextTool(
            send_shortcut=send_shortcut,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: (waited.append(True), [])[1],
            get_foreground_layout=lambda: "0x040D040D",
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
            [("copy", "tbh"), ("copy", "keep me")],
        )

    def test_no_selection_leaves_clipboard_untouched_and_logs_diagnostics(self):
        clip = FakeClipboard(initial_text="keep me")
        sent = []

        tool = main.GlobalTextTool(
            send_shortcut=sent.append,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: ["RALT"],
            get_foreground_layout=lambda: "0x040D040D",
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.05,
            paste_settle=0.0,
        )
        with patch("main.logging.info") as log_info:
            tool.run_flip()

        self.assertEqual(sent, [main.VK_C])
        self.assertEqual(clip.text, "keep me")
        self.assertEqual([item for item in clip.history if item[0] == "copy"], [])
        self.assertTrue(
            any("0x040D040D" in str(call) and "RALT" in str(call) for call in log_info.call_args_list)
        )

    def test_falls_back_to_ctrl_insert_when_ctrl_c_does_not_capture(self):
        clip = FakeClipboard(initial_text="orig")
        sent = []

        def send_shortcut(vk):
            sent.append(vk)
            if vk == main.VK_INSERT:
                clip.simulate_external_copy("אני")

        tool = main.GlobalTextTool(
            send_shortcut=send_shortcut,
            get_clipboard_sequence=clip.get_sequence,
            wait_for_modifiers=lambda: [],
            get_foreground_layout=lambda: "0x040D040D",
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        with patch.object(main, "RETRY_COPY_AFTER_SECONDS", 0.0), patch.object(
            main, "FALLBACK_INSERT_COPY_AFTER_SECONDS", 0.0
        ):
            tool.run_flip()

        self.assertEqual(sent, [main.VK_C, main.VK_C, main.VK_INSERT, main.VK_V])
        self.assertEqual(clip.text, "orig")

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
            wait_for_modifiers=lambda: [],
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
            wait_for_modifiers=lambda: [],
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
            wait_for_modifiers=lambda: [],
            copy_text=clip.copy,
            paste_text=clip.paste,
            copy_timeout=0.2,
            paste_settle=0.0,
        )
        with patch("main.time.sleep"):
            tool.run_flip()

        self.assertEqual(sent, [main.VK_C, main.VK_V])
        self.assertEqual(clip.text, "tbh")


if __name__ == "__main__":
    unittest.main()
