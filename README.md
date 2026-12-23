# Global Text Tool (Windows & macOS)

A small background utility that applies the existing Hebrew/English keyboard-layout
flip function to selected text in the active application.

## macOS global background tool

Run `python3 main.py` to listen globally for `Ctrl+F` across apps (browser, Finder,
editors, etc.) using native macOS Quartz/Accessibility APIs (`macos/global_tool.py`).

### Setup

```sh
python3 -m pip install -r requirements.txt
python3 main.py
```

Grant Accessibility permission the first time macOS prompts you:
**System Settings → Privacy & Security → Accessibility** → enable the app running
the script (for example Terminal, iTerm, VS Code, or PyCharm), then re-run
`python3 main.py`. Press `Ctrl+C` in the terminal to exit.

Notes:
- Copy/paste uses physical macOS keycodes (`Cmd+C` / `Cmd+V`), so it works even
  when the Hebrew keyboard layout is active.
- The global hotkey (`ctrl+f` by default) is intercepted so it does not also move
  the cursor forward in text fields. To change it (e.g., to `ctrl+alt+r`), edit
  `HOTKEY` in `main.py`.

## Terminal conversion (macOS, Windows, Linux)

Convert text directly with Python 3.9 or newer.

```sh
python3 text_cli.py "tbh"
```

This prints `אני`. Run `python3 text_cli.py` without an argument to enter text
interactively, or pipe text into the command. On Windows, use `py` in place of
`python3` if needed. This mode uses only the Python standard library.

## Standalone macOS text window (optional)

Run `python3 main.py --window` (or `python3 text_window.py`) to open the local
text conversion window without granting Accessibility permissions. Paste or type
text, then press `Ctrl+F` inside the window or click **Convert**. Use **Copy text**
to copy the result. The window requires Python with Tk support.

## Convert selected text with Automator (optional)

For apps that support macOS Services, create an Automator Quick Action:

1. Open Automator and create a **Quick Action**.
2. Set it to receive **text** in **any application** and enable **Output replaces selected text**.
3. Add **Run Shell Script**, with input passed to **stdin**.
4. Enter the command below, replacing both paths with absolute paths on your Mac.

   ```sh
   "/absolute/path/to/python3" "/absolute/path/to/text-manipulation/macos/convert_selection.py"
   ```

5. Save it as **Flip Text**. Select text in a supported editor and run **Flip Text** from the app's Services menu.

You can assign a shortcut to the service in System Settings under Keyboard Shortcuts → Services. Some editors do not expose selected text to Services, so availability varies by app.

## Windows background tool

### Shortcut

1. Select text in an application.
2. Press `Ctrl+Alt+R`.
3. The tool captures the selection, transforms it, and replaces the selection.
4. The previous **text** clipboard content is restored afterwards.

### Setup

Use Python 3.9 or newer (the original project uses modern type annotations).

```powershell
py -m pip install -r requirements.txt
py main.py
```

Keep the console window open while using the tool. Press `Ctrl+C` in the console
to stop it.

## Notes and limitations

- It uses the clipboard internally because many desktop applications do not expose
  selected text through a common cross-application API.
- It restores the previous text clipboard content, but not non-text clipboard
  formats such as images, files, or rich formatting.
- Some applications block synthetic keyboard input, and elevated applications may
  require this tool to be run with matching permissions.
- Avoid using it in password fields or other sensitive input areas.
- Default shortcuts: `Ctrl+Alt+R` on Windows and `Ctrl+F` on macOS (run
  `python3 main.py --window` on macOS for the standalone window).

## Project structure

```text
global_text_tool/
├── main.py
├── actions/
│   ├── __init__.py
│   └── flip_action.py
├── core/
│   ├── __init__.py
│   └── flip_cli.py
├── requirements.txt
└── README.md
```
