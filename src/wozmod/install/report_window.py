"""Review and explicitly save an individual local incident."""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from wozmod.install import reports


def show(root: tk.Tk, game: Path | None, validation: str) -> None:
    window = tk.Toplevel(root)
    window.title("Report a problem")
    window.transient(root)
    frame = ttk.Frame(window, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Choose the affected run. Review the details before sharing. Nothing is uploaded.").pack(anchor="w")
    options = ttk.Frame(frame)
    options.pack(fill="x", pady=10)
    sessions = [key for key in reports.SESSIONS if reports.read(game, key)]
    labels = dict(reports.SESSIONS)
    sessions.append("inputs")
    labels["inputs"] = "Current setup checks"
    choice = ttk.Combobox(options, state="readonly", width=28, values=[labels[k] for k in sessions])
    choice.current(0)
    choice.pack(side="left")
    hardware, gameplay = tk.BooleanVar(window, True), tk.BooleanVar(window, True)
    preview = ScrolledText(frame, width=86, height=21, wrap="word")
    preview.pack(fill="both", expand=True)
    text = ""

    def refresh(*_) -> None:
        nonlocal text
        key = sessions[choice.current()]
        text = validation if key == "inputs" else reports.read(game, key, hardware=hardware.get(), gameplay=gameplay.get())
        preview.configure(state="normal")
        preview.delete("1.0", "end")
        preview.insert("1.0", text or "Report unavailable. Reopen this window to refresh the list.")
        preview.configure(state="disabled")
        save_button.configure(state="normal" if text else "disabled")

    def save() -> None:
        target = filedialog.asksaveasfilename(parent=window, initialfile="wozmod-report.txt", defaultextension=".txt")
        if target:
            try:
                with Path(target).open("xb") as stream:
                    stream.write(text.encode("ascii"))
            except FileExistsError:
                messagebox.showerror("Choose a new filename", "This file already exists. Pick a new name.", parent=window)
            except OSError as error:
                messagebox.showerror("Could not save report", str(error), parent=window)
            else:
                window.destroy()

    for label, variable in (("Hardware", hardware), ("Gameplay and teams", gameplay)):
        ttk.Checkbutton(options, text=label, variable=variable, command=refresh).pack(side="left", padx=8)
    choice.bind("<<ComboboxSelected>>", refresh)
    save_button = ttk.Button(frame, text="Save report…", command=save)
    save_button.pack(side="right", pady=(12, 0))
    ttk.Button(frame, text="Close", command=window.destroy).pack(side="right", padx=8, pady=(12, 0))
    refresh()
