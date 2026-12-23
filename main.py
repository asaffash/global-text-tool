"""Global text manipulation launcher for Windows and macOS."""

import logging
import sys
import threading
import time
from typing import Callable, Optional

from actions.flip_action import flip_selected_text


HOTKEY = "ctrl+f" if sys.platform == "darwin" else "ctrl+alt+r"

COPY_TIMEOUT_SECONDS = 0.6
MODIFIER_RELEASE_TIMEOUT_SECONDS = 0.5
RETRY_COPY_AFTER_SECONDS = 0.12
FALLBACK_INSERT_COPY_AFTER_SECONDS = 0.28
PRE_PASTE_DELAY_SECONDS = 0.01
PASTE_SETTLE_SECONDS = 0.15
KEY_PRESS_HOLD_SECONDS = 0.005
POLL_INTERVAL_SECONDS = 0.005
MESSAGE_WAIT_TIMEOUT_MS = 200

# Win32 virtual keycodes and SendInput/RegisterHotKey constants (layout-independent).
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
QS_ALLINPUT = 0x04FF
WIN_HOTKEY_ID = 1

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_INSERT = 0x2D
VK_C = 0x43
VK_R = 0x52
VK_V = 0x56
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

_MODIFIER_VKS = (
    ("LCTRL", VK_LCONTROL),
    ("RCTRL", VK_RCONTROL),
    ("LALT", VK_LMENU),
    ("RALT", VK_RMENU),
    ("LSHIFT", VK_LSHIFT),
    ("RSHIFT", VK_RSHIFT),
)

_EXTENDED_KEYS = frozenset({VK_INSERT})
_DEFAULT_SCAN_CODES = {
    VK_CONTROL: 0x1D,
    VK_C: 0x2E,
    VK_V: 0x2F,
    VK_INSERT: 0x52,
}

_WIN_MODIFIER_MAP = {
    "alt": MOD_ALT,
    "opt": MOD_ALT,
    "option": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "super": MOD_WIN,
    "cmd": MOD_WIN,
    "command": MOD_WIN,
}

_USER32 = None


logging.basicConfig(
    filename="global_text_tool.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def parse_win_hotkey(hotkey: str) -> tuple[int, int]:
    """Parse a hotkey string like 'ctrl+alt+r' into (win32_modifiers, vk_code)."""
    parts = [part.strip().lower() for part in hotkey.split("+") if part.strip()]
    if not parts:
        raise ValueError(f"Invalid hotkey: {hotkey!r}")

    modifiers = 0
    key: Optional[str] = None

    for part in parts:
        if part in _WIN_MODIFIER_MAP:
            modifiers |= _WIN_MODIFIER_MAP[part]
        elif key is None:
            key = part
        else:
            raise ValueError(
                f"Hotkey must contain a single non-modifier key: {hotkey!r}"
            )

    if key is None:
        raise ValueError(f"Hotkey is missing a non-modifier key: {hotkey!r}")

    if len(key) == 1 and "a" <= key <= "z":
        return modifiers, ord(key.upper())
    if len(key) == 1 and "0" <= key <= "9":
        return modifiers, ord(key)
    if key.startswith("f") and key[1:].isdigit():
        fn_num = int(key[1:])
        if 1 <= fn_num <= 24:
            return modifiers, 0x70 + fn_num - 1

    raise ValueError(f"Unsupported key in hotkey: {hotkey!r}")


def _get_user32():
    global _USER32
    if _USER32 is not None:
        return _USER32

    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SendInput.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = ctypes.c_uint32
    user32.MapVirtualKeyW.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    user32.MapVirtualKeyW.restype = ctypes.c_uint32
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetClipboardSequenceNumber.argtypes = []
    user32.GetClipboardSequenceNumber.restype = ctypes.c_uint32
    user32.RegisterHotKey.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    user32.RegisterHotKey.restype = ctypes.c_int
    user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.UnregisterHotKey.restype = ctypes.c_int
    user32.PeekMessageW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    user32.PeekMessageW.restype = ctypes.c_int
    user32.MsgWaitForMultipleObjects.argtypes = [
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    user32.MsgWaitForMultipleObjects.restype = ctypes.c_uint32
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = ctypes.c_uint32
    user32.GetKeyboardLayout.argtypes = [ctypes.c_uint32]
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    _USER32 = user32
    return user32


def _build_win_msg_type():
    """Define Win32 MSG struct compatible with 32-bit and 64-bit Windows."""
    import ctypes

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p),
            ("message", ctypes.c_uint32),
            ("wParam", ctypes.c_size_t),
            ("lParam", ctypes.c_ssize_t),
            ("time", ctypes.c_uint32),
            ("pt_x", ctypes.c_int32),
            ("pt_y", ctypes.c_int32),
        ]

    return MSG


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


def _get_scan_code(user32, vk_code: int) -> int:
    scan = user32.MapVirtualKeyW(vk_code, MAPVK_VK_TO_VSC)
    if scan:
        return scan
    return _DEFAULT_SCAN_CODES.get(vk_code, 0)


def _send_win_ctrl_shortcut(vk_code: int, user32=None) -> None:
    """Send Ctrl+<vk_code> via Win32 SendInput using physical virtual keycodes."""
    import ctypes

    if user32 is None:
        user32 = _get_user32()

    input_cls, keybd_cls, union_cls = _build_win_input_types()
    ctrl_scan = _get_scan_code(user32, VK_CONTROL)
    key_scan = _get_scan_code(user32, vk_code)
    ext_flag = KEYEVENTF_EXTENDEDKEY if vk_code in _EXTENDED_KEYS else 0

    down_events = (input_cls * 2)(
        _make_key_input(input_cls, keybd_cls, union_cls, VK_CONTROL, ctrl_scan, 0),
        _make_key_input(input_cls, keybd_cls, union_cls, vk_code, key_scan, ext_flag),
    )
    up_events = (input_cls * 2)(
        _make_key_input(
            input_cls,
            keybd_cls,
            union_cls,
            vk_code,
            key_scan,
            ext_flag | KEYEVENTF_KEYUP,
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
        last_error = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else 0
        logging.warning(
            "SendInput sent fewer events than expected "
            "(vk=0x%X, down=%s/%s, up=%s/%s, last_error=%s).",
            vk_code,
            sent_down,
            len(down_events),
            sent_up,
            len(up_events),
            last_error,
        )


def _win_pressed_modifiers(user32=None) -> list[str]:
    if user32 is None:
        user32 = _get_user32()
    return [
        name
        for name, vk in _MODIFIER_VKS
        if bool(user32.GetAsyncKeyState(vk) & 0x8000)
    ]


def _win_are_modifiers_pressed(user32=None) -> bool:
    return bool(_win_pressed_modifiers(user32=user32))


def _wait_for_win_modifiers_release(
    timeout: float = MODIFIER_RELEASE_TIMEOUT_SECONDS,
    get_pressed: Optional[Callable[[], list[str]]] = None,
) -> list[str]:
    """Wait until hotkey modifiers are released; return any still pressed on timeout."""
    if get_pressed is None:
        get_pressed = _win_pressed_modifiers

    deadline = time.monotonic() + timeout
    pressed = get_pressed()
    while pressed and time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_SECONDS)
        pressed = get_pressed()

    if pressed:
        logging.warning(
            "Modifiers still pressed after %.2fs wait: %s",
            timeout,
            pressed,
        )
    return pressed


def _win_clipboard_sequence() -> int:
    return int(_get_user32().GetClipboardSequenceNumber())


def _get_win_foreground_layout(user32=None) -> Optional[str]:
    """Return foreground window's keyboard layout HKL as hex string, or None."""
    try:
        if user32 is None:
            user32 = _get_user32()
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        tid = user32.GetWindowThreadProcessId(hwnd, None)
        if not tid:
            return None
        hkl = user32.GetKeyboardLayout(tid)
        if not hkl:
            return None
        return f"0x{int(hkl):08X}"
    except Exception:
        return None


def _send_fallback_shortcut(vk_code: int) -> None:
    import keyboard

    if vk_code in (VK_C, VK_INSERT):
        keyboard.press_and_release("ctrl+insert")
    elif vk_code == VK_V:
        keyboard.press_and_release("shift+insert")


class GlobalTextTool:

    def __init__(
        self,
        send_shortcut: Optional[Callable[[int], None]] = None,
        get_clipboard_sequence: Optional[Callable[[], int]] = None,
        wait_for_modifiers: Optional[Callable[[], object]] = None,
        get_foreground_layout: Optional[Callable[[], Optional[str]]] = None,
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
                _wait_for_win_modifiers_release if is_windows else (lambda: [])
            )
        if get_foreground_layout is None:
            get_foreground_layout = (
                _get_win_foreground_layout if is_windows else (lambda: None)
            )

        self._send_shortcut = send_shortcut
        self._get_clipboard_sequence = get_clipboard_sequence
        self._wait_for_modifiers = wait_for_modifiers
        self._get_foreground_layout = get_foreground_layout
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
        layout = self._get_foreground_layout()
        before_seq = None
        last_seq = None

        try:
            print("\nHOTKEY DETECTED")

            # Wait until Ctrl/Alt/Shift from the hotkey are released.
            stuck_modifiers = self._wait_for_modifiers()
            if stuck_modifiers:
                print(f"WARNING - MODIFIERS STILL PRESSED: {stuck_modifiers}")

            # Save current clipboard content.
            original_clipboard = paste_text()

            if self._get_clipboard_sequence is not None:
                before_seq = self._get_clipboard_sequence()
                last_seq = before_seq
            else:
                # Fallback when clipboard sequence numbers are unavailable.
                copy_text("")
                clipboard_modified = True
                time.sleep(PRE_PASTE_DELAY_SECONDS)

            # Send layout-independent physical Ctrl+C.
            self._send_shortcut(VK_C)
            print("COPY COMMAND SENT")

            # Wait until clipboard receives the selected text.
            poll_started = time.monotonic()
            deadline = poll_started + self._copy_timeout
            retry_at = poll_started + RETRY_COPY_AFTER_SECONDS
            fallback_at = poll_started + FALLBACK_INSERT_COPY_AFTER_SECONDS
            retried_copy = False
            retried_insert = False
            selected_text = ""

            while time.monotonic() < deadline:
                if before_seq is not None:
                    last_seq = self._get_clipboard_sequence()
                    if last_seq != before_seq:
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

                now = time.monotonic()
                if not retried_copy and now >= retry_at:
                    retried_copy = True
                    retry_stuck = self._wait_for_modifiers()
                    if retry_stuck:
                        stuck_modifiers = retry_stuck
                    self._send_shortcut(VK_C)
                    logging.info(
                        "Retried Ctrl+C (layout=%s, stuck_modifiers=%s).",
                        layout,
                        retry_stuck or [],
                    )
                elif not retried_insert and now >= fallback_at:
                    retried_insert = True
                    self._send_shortcut(VK_INSERT)
                    logging.info(
                        "Retried copy with Ctrl+Insert (layout=%s).",
                        layout,
                    )

                time.sleep(POLL_INTERVAL_SECONDS)

            print(f"CLIPBOARD AFTER COPY: {selected_text!r}")

            if not selected_text:
                elapsed_ms = int((time.monotonic() - started_at) * 1000)
                print(
                    f"NO SELECTION CAPTURED "
                    f"(layout={layout}, seq={before_seq}->{last_seq}, "
                    f"stuck={stuck_modifiers or []}, {elapsed_ms} ms)"
                )
                logging.info(
                    "No selected text was captured "
                    "(layout=%s, seq=%s->%s, stuck_modifiers=%s, "
                    "retried_copy=%s, retried_insert=%s, elapsed_ms=%d).",
                    layout,
                    before_seq,
                    last_seq,
                    stuck_modifiers or [],
                    retried_copy,
                    retried_insert,
                    elapsed_ms,
                )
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

            logging.info(
                "Selection transformed successfully (layout=%s, elapsed_ms=%d).",
                layout,
                elapsed_ms,
            )

        except Exception:

            logging.exception(
                "Text transformation failed (layout=%s, seq=%s->%s).",
                layout,
                before_seq,
                last_seq,
            )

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


def run_win_global_listener(
    hotkey: str = "ctrl+alt+r",
    user32=None,
    app: Optional[GlobalTextTool] = None,
) -> int:
    """Register a layout-independent Win32 hotkey and dispatch run_flip on WM_HOTKEY."""
    import ctypes

    modifiers, vk_code = parse_win_hotkey(hotkey)
    if user32 is None:
        user32 = _get_user32()
    if app is None:
        app = GlobalTextTool()

    if not user32.RegisterHotKey(None, WIN_HOTKEY_ID, modifiers | MOD_NOREPEAT, vk_code):
        last_error = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else 0
        msg = (
            f"Could not register global hotkey '{hotkey}' "
            f"(vk=0x{vk_code:02X}, mods=0x{modifiers:X}, error={last_error}). "
            "Another application may already be using this shortcut."
        )
        logging.error(msg)
        print(msg)
        return 1

    msg_cls = _build_win_msg_type()
    msg = msg_cls()

    print("Global Text Tool is running (Windows).")
    print(f"Select text and press {hotkey}.")
    print("Press Ctrl+C in this console to exit.")

    try:
        while True:
            user32.MsgWaitForMultipleObjects(
                0, None, False, MESSAGE_WAIT_TIMEOUT_MS, QS_ALLINPUT
            )
            while user32.PeekMessageW(
                ctypes.byref(msg), None, 0, 0, PM_REMOVE
            ):
                if msg.message == WM_HOTKEY and msg.wParam == WIN_HOTKEY_ID:
                    print("HOTKEY CALLBACK DETECTED")
                    threading.Thread(target=app.run_flip, daemon=True).start()
    except KeyboardInterrupt:
        print("\nStopping Global Text Tool.")
    finally:
        user32.UnregisterHotKey(None, WIN_HOTKEY_ID)

    return 0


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

    if sys.platform == "win32":
        exit_code = run_win_global_listener(HOTKEY)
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
