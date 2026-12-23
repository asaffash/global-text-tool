"""Native macOS global hotkey listener and selection flipper."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from actions.flip_action import flip_selected_text


COPY_TIMEOUT_SECONDS = 0.6
MODIFIER_RELEASE_TIMEOUT_SECONDS = 0.3
RETRY_COPY_AFTER_SECONDS = 0.12
PASTE_SETTLE_SECONDS = 0.15
PRE_PASTE_DELAY_SECONDS = 0.01
KEY_PRESS_HOLD_SECONDS = 0.005
POLL_INTERVAL_SECONDS = 0.005

# ANSI physical virtual keycodes on macOS (independent of Hebrew/English layout).
KEYCODE_MAP: dict[str, int] = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "=": 24,
    "9": 25,
    "7": 26,
    "-": 27,
    "8": 28,
    "0": 29,
    "]": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "i": 34,
    "p": 35,
    "l": 37,
    "j": 38,
    "'": 39,
    "k": 40,
    ";": 41,
    "\\": 42,
    ",": 43,
    "/": 44,
    "n": 45,
    "m": 46,
    ".": 47,
    "`": 50,
}

COPY_KEYCODE = KEYCODE_MAP["c"]
PASTE_KEYCODE = KEYCODE_MAP["v"]

# Standard Quartz CGEventFlagMask bit values.
FLAG_SHIFT = 0x00020000
FLAG_CONTROL = 0x00040000
FLAG_ALTERNATE = 0x00080000
FLAG_COMMAND = 0x00100000
MODIFIER_MASK = FLAG_SHIFT | FLAG_CONTROL | FLAG_ALTERNATE | FLAG_COMMAND

MODIFIER_MAP: dict[str, int] = {
    "shift": FLAG_SHIFT,
    "ctrl": FLAG_CONTROL,
    "control": FLAG_CONTROL,
    "alt": FLAG_ALTERNATE,
    "opt": FLAG_ALTERNATE,
    "option": FLAG_ALTERNATE,
    "cmd": FLAG_COMMAND,
    "command": FLAG_COMMAND,
    "super": FLAG_COMMAND,
}


def parse_hotkey(hotkey: str) -> tuple[int, int]:
    """Parse a hotkey string like 'ctrl+f' into (keycode, modifier_mask)."""
    parts = [part.strip().lower() for part in hotkey.split("+") if part.strip()]
    if not parts:
        raise ValueError(f"Invalid hotkey: {hotkey!r}")

    modifiers = 0
    key: Optional[str] = None

    for part in parts:
        if part in MODIFIER_MAP:
            modifiers |= MODIFIER_MAP[part]
        elif key is None:
            key = part
        else:
            raise ValueError(
                f"Hotkey must contain a single non-modifier key: {hotkey!r}"
            )

    if key is None or key not in KEYCODE_MAP:
        raise ValueError(f"Unsupported key in hotkey: {hotkey!r}")

    return KEYCODE_MAP[key], modifiers


class MacPasteboard:
    """Thin wrapper over AppKit.NSPasteboard for UTF-8 text operations."""

    def __init__(self) -> None:
        import AppKit

        self._appkit = AppKit
        self._board = AppKit.NSPasteboard.generalPasteboard()

    def change_count(self) -> int:
        return int(self._board.changeCount())

    def get_text(self) -> Optional[str]:
        value = self._board.stringForType_(self._appkit.NSPasteboardTypeString)
        return str(value) if value is not None else None

    def set_text(self, text: str) -> None:
        self._board.clearContents()
        self._board.setString_forType_(text, self._appkit.NSPasteboardTypeString)


def _current_modifiers() -> int:
    import Quartz

    return int(
        Quartz.CGEventSourceFlagsState(
            Quartz.kCGEventSourceStateCombinedSessionState
        )
    )


def _wait_for_modifiers_release(
    timeout: float = MODIFIER_RELEASE_TIMEOUT_SECONDS,
    get_flags: Callable[[], int] = _current_modifiers,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (get_flags() & MODIFIER_MASK) == 0:
            return
        time.sleep(POLL_INTERVAL_SECONDS)


def _send_cmd_shortcut(keycode: int) -> None:
    import Quartz

    # Use a private event source so held user modifiers don't leak into Cmd+C/V.
    source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
    key_down = Quartz.CGEventCreateKeyboardEvent(source, keycode, True)
    key_up = Quartz.CGEventCreateKeyboardEvent(source, keycode, False)
    Quartz.CGEventSetFlags(key_down, FLAG_COMMAND)
    Quartz.CGEventSetFlags(key_up, FLAG_COMMAND)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_down)
    time.sleep(KEY_PRESS_HOLD_SECONDS)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_up)


class MacGlobalTextTool:
    """Runs copy -> flip -> paste in the currently focused macOS application."""

    def __init__(
        self,
        pasteboard: Optional[MacPasteboard] = None,
        send_shortcut: Callable[[int], None] = _send_cmd_shortcut,
        wait_for_modifiers: Callable[[], None] = _wait_for_modifiers_release,
        get_modifiers: Callable[[], int] = _current_modifiers,
        copy_timeout: float = COPY_TIMEOUT_SECONDS,
        paste_settle: float = PASTE_SETTLE_SECONDS,
    ) -> None:
        self._busy = threading.Lock()
        self._pasteboard = pasteboard if pasteboard is not None else MacPasteboard()
        self._send_shortcut = send_shortcut
        self._wait_for_modifiers = wait_for_modifiers
        self._get_modifiers = get_modifiers
        self._copy_timeout = copy_timeout
        self._paste_settle = paste_settle

    def run_flip(self) -> None:
        if not self._busy.acquire(blocking=False):
            print("ACTION ALREADY RUNNING")
            return

        original_text: Optional[str] = None
        clipboard_modified = False
        started_at = time.monotonic()

        try:
            print("\nHOTKEY DETECTED")

            original_text = self._pasteboard.get_text()
            before_count = self._pasteboard.change_count()

            # Trigger Cmd+C immediately using a private event source (no wait for Ctrl release).
            self._send_shortcut(COPY_KEYCODE)
            print("COPY COMMAND SENT")

            deadline = time.monotonic() + self._copy_timeout
            retry_at = time.monotonic() + RETRY_COPY_AFTER_SECONDS
            retried_after_release = False
            selected_text = ""

            while time.monotonic() < deadline:
                if self._pasteboard.change_count() != before_count:
                    clipboard_modified = True
                    candidate = self._pasteboard.get_text()
                    if candidate:
                        selected_text = candidate
                        break
                elif (
                    not retried_after_release
                    and time.monotonic() >= retry_at
                    and (self._get_modifiers() & MODIFIER_MASK) != 0
                ):
                    # Fallback for apps that inspect live hardware modifiers on copy.
                    retried_after_release = True
                    self._wait_for_modifiers()
                    self._send_shortcut(COPY_KEYCODE)
                    deadline = time.monotonic() + self._copy_timeout
                time.sleep(POLL_INTERVAL_SECONDS)

            print(f"CLIPBOARD AFTER COPY: {selected_text!r}")

            if not selected_text:
                print("NO SELECTION CAPTURED")
                logging.info("No selected text was captured.")
                return

            transformed_text = flip_selected_text(selected_text)
            print(f"TRANSFORMED TEXT: {transformed_text!r}")

            if transformed_text == selected_text:
                print("TEXT WAS NOT CHANGED")
                return

            self._pasteboard.set_text(transformed_text)
            clipboard_modified = True
            time.sleep(PRE_PASTE_DELAY_SECONDS)

            self._send_shortcut(PASTE_KEYCODE)
            elapsed_ms = int((time.monotonic() - started_at) * 1000)
            time.sleep(self._paste_settle)

            print(f"TEXT REPLACED SUCCESSFULLY ({elapsed_ms} ms)")
            logging.info("Selection transformed successfully.")

        except Exception:
            logging.exception("Text transformation failed.")
            print("ERROR - Check global_text_tool.log")

        finally:
            if clipboard_modified and original_text is not None:
                try:
                    self._pasteboard.set_text(original_text)
                except Exception:
                    logging.exception("Could not restore clipboard.")
            self._busy.release()


def ensure_accessibility_permission(prompt: bool = True) -> bool:
    """Return True if this process is trusted for macOS Accessibility APIs."""
    import ApplicationServices

    if ApplicationServices.AXIsProcessTrusted():
        return True

    if prompt:
        options = {ApplicationServices.kAXTrustedCheckOptionPrompt: True}
        return bool(ApplicationServices.AXIsProcessTrustedWithOptions(options))

    return False


def _print_accessibility_instructions() -> None:
    print(
        "\nmacOS Accessibility permission is required so this tool can detect "
        "the global hotkey and send Cmd+C / Cmd+V in any app."
    )
    print(
        "1. Open System Settings -> Privacy & Security -> Accessibility."
    )
    print(
        "2. Enable access for the app running this script "
        "(for example: Terminal, iTerm, VS Code, or PyCharm)."
    )
    print("3. Re-run: python3 main.py")
    print("   (Or run 'python3 main.py --window' for the standalone window.)\n")


def run_global_listener(hotkey: str = "ctrl+f") -> int:
    """Listen globally for hotkey on macOS and transform selected text in place."""
    target_keycode, target_modifiers = parse_hotkey(hotkey)

    if not ensure_accessibility_permission(prompt=True):
        _print_accessibility_instructions()
        return 1

    import Quartz

    app = MacGlobalTextTool()
    tap_holder: list[object] = [None]

    def on_event(_proxy, event_type, event, _refcon):
        if event_type in (
            Quartz.kCGEventTapDisabledByTimeout,
            Quartz.kCGEventTapDisabledByUserInput,
        ):
            if tap_holder[0] is not None:
                Quartz.CGEventTapEnable(tap_holder[0], True)
            return event

        if event_type != Quartz.kCGEventKeyDown:
            return event

        keycode = Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGKeyboardEventKeycode
        )
        flags = Quartz.CGEventGetFlags(event) & MODIFIER_MASK

        if keycode == target_keycode and flags == target_modifiers:
            is_repeat = Quartz.CGEventGetIntegerValueField(
                event, Quartz.kCGKeyboardEventAutorepeat
            )
            if not is_repeat:
                print("HOTKEY CALLBACK DETECTED")
                threading.Thread(target=app.run_flip, daemon=True).start()
            # Swallow the hotkey so apps don't act on it (e.g. Ctrl+F moving cursor).
            return None

        return event

    event_mask = Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
    tap = Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap,
        Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionDefault,
        event_mask,
        on_event,
        None,
    )

    if tap is None:
        print(
            "Could not create macOS global keyboard event tap.\n"
            "Verify Accessibility permission (and Input Monitoring if prompted) "
            "in System Settings -> Privacy & Security, then try again."
        )
        return 1

    tap_holder[0] = tap
    run_loop_source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    run_loop = Quartz.CFRunLoopGetCurrent()
    Quartz.CFRunLoopAddSource(run_loop, run_loop_source, Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)

    print("Global Text Tool is running (macOS).")
    print(f"Select text in any app and press {hotkey}.")
    print("Press Ctrl+C in this terminal to exit.")

    try:
        while True:
            Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.25, False)
    except KeyboardInterrupt:
        print("\nStopping Global Text Tool.")
    finally:
        Quartz.CGEventTapEnable(tap, False)

    return 0
