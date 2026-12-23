"""Global text manipulation launcher for Windows and macOS."""

import logging
import sys
import threading
import time

from actions.flip_action import flip_selected_text


HOTKEY = "ctrl+f" if sys.platform == "darwin" else "ctrl+alt+r"

COPY_TIMEOUT_SECONDS = 2.0
HOTKEY_DELAY_SECONDS = 0.35
PASTE_SETTLE_SECONDS = 0.3


logging.basicConfig(
    filename="global_text_tool.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


class GlobalTextTool:

    def __init__(self):
        self._busy = threading.Lock()

    def run_flip(self):
        import keyboard
        import pyperclip

        if not self._busy.acquire(blocking=False):
            print("ACTION ALREADY RUNNING")
            return

        original_clipboard = None
        clipboard_saved = False

        try:
            print("\nHOTKEY DETECTED")

            # Save current clipboard content.
            original_clipboard = pyperclip.paste()
            clipboard_saved = True

            # Clear clipboard before copying the selection.
            pyperclip.copy("")
            time.sleep(0.1)

            # Try layout-independent copy shortcut first.
            keyboard.press_and_release("ctrl+insert")

            print("COPY COMMAND SENT")

            # Wait until clipboard receives the selected text.
            deadline = time.monotonic() + COPY_TIMEOUT_SECONDS
            selected_text = ""

            while time.monotonic() < deadline:

                selected_text = pyperclip.paste()

                if selected_text:
                    break

                time.sleep(0.02)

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
            pyperclip.copy(transformed_text)

            time.sleep(0.1)

            # Replace selected text.
            keyboard.press_and_release("ctrl+v")

            time.sleep(PASTE_SETTLE_SECONDS)

            print("TEXT REPLACED SUCCESSFULLY")

            logging.info("Selection transformed successfully.")

        except Exception:

            logging.exception("Text transformation failed.")

            print("ERROR - Check global_text_tool.log")

        finally:

            # Restore original clipboard content.
            if clipboard_saved:

                try:
                    pyperclip.copy(original_clipboard)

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

        # Wait until the shortcut keys are released.
        timer = threading.Timer(
            HOTKEY_DELAY_SECONDS,
            app.run_flip
        )

        timer.start()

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
