"""A local text conversion window for macOS."""

import tkinter as tk
from tkinter import ttk

from core.flip_cli import flip_text


def main() -> None:
    root = tk.Tk()
    root.title("Text Manipulation")
    root.geometry("560x360")

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Paste or type text to convert").pack(anchor="w")
    editor = tk.Text(frame, wrap="word", undo=True)
    editor.pack(fill="both", expand=True, pady=8)
    editor.focus_set()

    def convert(event=None):
        original = editor.get("1.0", "end-1c")
        converted = flip_text(original)
        if converted != original:
            editor.delete("1.0", "end")
            editor.insert("1.0", converted)
        return "break"

    def copy_text():
        root.clipboard_clear()
        root.clipboard_append(editor.get("1.0", "end-1c"))

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="Convert (Ctrl+F)", command=convert).pack(side="left")
    ttk.Button(buttons, text="Copy text", command=copy_text).pack(side="left", padx=8)
    root.bind("<Control-f>", convert)
    root.mainloop()


if __name__ == "__main__":
    main()
