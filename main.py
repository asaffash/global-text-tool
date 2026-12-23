"""Global text manipulation launcher for Windows and macOS."""

import logging
import sys
import threading
import time
from typing import Callable, Optional

from actions.flip_action import flip_selected_text


HOTKEY = "ctrl+f" if sys.platform == "darwin" else "ctrl+alt+r"

COPY_TIMEOUT_SECONDS = 0.6
MODIFIER_RELEASE_TIMEOUT_SECONDS = 0.3
RETRY_COPY_AFTER_SECONDS = 0.12
PRE_PASTE_DELAY_SECONDS = 0.01
PASTE_SETTLE_SECONDS = 0.15
KEY_PRESS_HOLD_SECONDS = 0.005
POLL_INTERVAL_SECONDS = 0.005

# Win32 virtual keycodes and SendInput constants (layout-independent physical keys).
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_C = 0x43
VK_V = 0x56

_USER32 = None


logging.basicConfig(
    filename="global_text_tool.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def _get_user32():
    global _USER32
    if _USER32 is not None:
        return _USER32

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetClipboardSequenceNumber.argtypes = []
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    _USER32 = user32
    return user32


def _build_win_input_types():
    """Define Win32 INPUT/KEYBDINPUT structs compatible with 32-bit and 64-bit Windows."""
    import ctypes

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_int32),
            ("dy", ctypes.c_int32),
            ("mouseData", ctypes.c_uint32),
            ("dwFlags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_uint16),
            ("wScan", ctypes.c_uint16),
            ("dwFlags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", ctypes.c_uint32),
            ("wParamL", ctypes.c_uint16),
            ("wParamH", ctypes.c_uint16),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_uint32),
            ("_input", _INPUT_UNION),
        ]

    return INPUT, KEYBDINPUT, _INPUT_UNION


def _make_key_input(input_cls, keybd_cls, union_cls, vk: int, scan: int, flags: int):
    ki = keybd_cls(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return input_cls(type=INPUT_KEYBOARD, _input=union_cls(ki=ki))


def _send_win_ctrl_shortcut(vk_code: int, user32=None) -> None:
    """Send Ctrl+<vk_code> via Win32 SendInput using physical virtual keycodes."""
    import ctypes

    if user32 is None:
        user32 = _get_user32()

    input_cls, keybd_cls, union_cls = _build_win_input_types()
    ctrl_scan = user32.MapVirtualKeyW(VK_CONTROL, MAPVK_VK_TO_VSC)
    key_scan = user32.MapVirtualKeyW(vk_code, MAPVK_VK_TO_VSC)

    down_events = (input_cls * 2)(
        _make_key_input(input_cls, keybd_cls, union_cls, VK_CONTROL, ctrl_scan, 0),
        _make_key_input(input_cls, keybd_cls, union_cls, vk_code, key_scan, 0),
    )
    up_events = (input_cls * 2)(
        _make_key_input(
            input_cls, keybd_cls, union_cls, vk_code, key_scan, KEYEVENTF_KEYUP
        ),
        _make_key_input(
            input_cls, keybd_cls, union_cls, VK_CONTROL, ctrl_scan, KEYEVENTF_KEYUP
        ),
    )

    sent_down = user32.SendInput(
        len(down_events), down_events, ctypes.sizeof(input_cls)
    )
    time.sleep(KEY_PRESS_HOLD_SECONDS)
    sent_up = user32.SendInput(len(up_events), up_events, ctypes.sizeof(input_cls))

    if sent_down != len(down_events) or sent_up != len(up_events):
        logging.warning(
            "SendInput sent fewer events than expected (vk=0x%X, down=%s/%s, up=%s/%s).",
            vk_code,
            sent_down,
            len(down_events),
            sent_up,
            len(up_events),
        )


def _win_are_modifiers_pressed(user32=None) -> bool:
    if user32 is None:
        user32 = _get_user32()
    return any(
        bool(user32.GetAsyncKeyState(vk) & 0x8000)
        for vk in (VK_CONTROL, VK_MENU, VK_SHIFT)
    )


def _wait_for_win_modifiers_release(
    timeout: float = MODIFIER_RELEASE_TIMEOUT_SECONDS,
    is_pressed: Callable[[], bool] = _win_are_modifiers_pressed,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_pressed():
            return
        time.sleep(POLL_INTERVAL_SECONDS)


def _win_clipboard_sequence() -> int:
    return int(_get_user32().GetClipboardSequenceNumber())


def _send_fallback_shortcut(vk_code: int) -> None:
    import keyboard

    if vk_code == VK_C:
        keyboard.press_and_release("ctrl+insert")
    elif vk_code == VK_V:
        keyboard.press_and_release("shift+insert")


class GlobalTextTool:

    def __init__(
        self,
        send_shortcut: Optional[Callable[[int], None]] = None,
        get_clipboard_sequence: Optional[Callable[[], int]] = None,
        wait_for_modifiers: Optional[Callable[[], None]] = None,
        copy_text: Optional[Callable[[str], None]] = None,
        paste_text: Optional[Callable[[], str]] = None,
        copy_timeout: float = COPY_TIMEOUT_SECONDS,
        paste_settle: float = PASTE_SETTLE_SECONDS,
    ):
        self._busy = threading.Lock()
        is_windows = sys.platform == "win32"

        if send_shortcut is None:
            send_shortcut = (
                _send_win_ctrl_shortcut if is_windows else _send_fallback_shortcut
            )
        if get_clipboard_sequence is None and is_windows:
            get_clipboard_sequence = _win_clipboard_sequence
        if wait_for_modifiers is None:
            wait_for_modifiers = (
                _wait_for_win_modifiers_release if is_windows else (lambda: None)
            )

        self._send_shortcut = send_shortcut
        self._get_clipboard_sequence = get_clipboard_sequence
        self._wait_for_modifiers = wait_for_modifiers
        self._copy_text = copy_text
        self._paste_text = paste_text
        self._copy_timeout = copy_timeout
        self._paste_settle = paste_settle

    def _get_clipboard_io(self) -> tuple[Callable[[str], None], Callable[[], str]]:
        if self._copy_text is not None and self._paste_text is not None:
            return self._copy_text, self._paste_text
        import pyperclip

        return (
            self._copy_text if self._copy_text is not None else pyperclip.copy,
            self._paste_text if self._paste_text is not None else pyperclip.paste,
        )

    def run_flip(self):
        if not self._busy.acquire(blocking=False):
            print("ACTION ALREADY RUNNING")
            return

        copy_text, paste_text = self._get_clipboard_io()
        original_clipboard = None
        clipboard_modified = False
        started_at = time.monotonic()

        try:
            print("\nHOTKEY DETECTED")

            # Wait until Ctrl/Alt/Shift from the hotkey are released.
            self._wait_for_modifiers()

            # Save current clipboard content.
            original_clipboard = paste_text()

            if self._get_clipboard_sequence is not None:
                before_seq = self._get_clipboard_sequence()
            else:
                before_seq = None
                # Fallback when clipboard sequence numbers are unavailable.
                copy_text("")
                clipboard_modified = True
                time.sleep(PRE_PASTE_DELAY_SECONDS)

            # Send layout-independent physical Ctrl+C.
            self._send_shortcut(VK_C)
            print("COPY COMMAND SENT")

            # Wait until clipboard receives the selected text.
            deadline = time.monotonic() + self._copy_timeout
            retry_at = time.monotonic() + RETRY_COPY_AFTER_SECONDS
            retried_copy = False
            selected_text = ""

            while time.monotonic() < deadline:
                if before_seq is not None:
                    if self._get_clipboard_sequence() != before_seq:
                        clipboard_modified = True
                        candidate = paste_text()
                        if candidate:
                            selected_text = candidate
                            break
                else:
                    candidate = paste_text()
                    if candidate:
                        selected_text = candidate
                        break

                if not retried_copy and time.monotonic() >= retry_at:
                    retried_copy = True
                    self._wait_for_modifiers()
                    self._send_shortcut(VK_C)
                    deadline = time.monotonic() + self._copy_timeout

                time.sleep(POLL_INTERVAL_SECONDS)

            print(f"CLIPBOARD AFTER COPY: {selected_text!r}")

            if not selected_text:
                print("NO SELECTION CAPTURED")
                logging.info("No selected text was captured.")
                return

            print(f"CAPTURED TEXT: {selected_text!r}")

            # Apply text manipulation.
            transformed_text = flip_selected_text(selected_text)

            print(f"TRANSFORMED TEXT: {transformed_text!r}")

            if transformed_text == selected_text:
                print("TEXT WAS NOT CHANGED")
                return

            # Put transformed text into clipboard.
            copy_text(transformed_text)
            clipboard_modified = True

            time.sleep(PRE_PASTE_DELAY_SECONDS)

            # Replace selected text using layout-independent physical Ctrl+V.
            self._send_shortcut(VK_V)
            elapsed_ms = int((time.monotonic() - started_at) * 1000)

            time.sleep(self._paste_settle)

            print(f"TEXT REPLACED SUCCESSFULLY ({elapsed_ms} ms)")

            logging.info("Selection transformed successfully.")

        except Exception:

            logging.exception("Text transformation failed.")

            print("ERROR - Check global_text_tool.log")

        finally:

            # Restore original clipboard content only if we changed it.
            if clipboard_modified and original_clipboard is not None:

                try:
                    copy_text(original_clipboard)

                except Exception:
                    logging.exception(
                        "Could not restore clipboard."
                    )

            self._busy.release()


def main():
    if "--window" in sys.argv[1:]:
        from text_window import main as open_text_window

        open_text_window()
        return

    if sys.platform == "darwin":
        from macos.global_tool import run_global_listener

        exit_code = run_global_listener(HOTKEY)
        if exit_code:
            raise SystemExit(exit_code)
        return

    import keyboard

    app = GlobalTextTool()

    print("Global Text Tool is running.")
    print(f"Select text and press {HOTKEY}.")
    print("Press Ctrl+C in this console to exit.")

    def on_hotkey():

        print("HOTKEY CALLBACK DETECTED")

        threading.Thread(target=app.run_flip, daemon=True).start()

    keyboard.add_hotkey(
        HOTKEY,
        on_hotkey
    )

    try:
        keyboard.wait()

    except KeyboardInterrupt:
        print("\nStopping Global Text Tool.")


if __name__ == "__main__":
    main()
