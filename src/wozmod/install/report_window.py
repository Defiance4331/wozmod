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
    ttk.Label(frame, text="Report a problem", style="Title.TLabel").pack(anchor="w")
    options = ttk.Frame(frame)
    options.pack(fill="x", pady=10)
    sessions = [key for key in reports.SESSIONS if reports.read(game, key)]
    labels = dict(reports.SESSIONS)
    sessions.append("inputs")
    labels["inputs"] = "Current setup checks"
    ttk.Label(options, text="Report for").pack(side="left", padx=(0, 8))
    choice = ttk.Combobox(options, state="readonly", width=28, values=[labels[k] for k in sessions])
    choice.current(0)
    choice.pack(side="left")
    hardware, gameplay = tk.BooleanVar(window, True), tk.BooleanVar(window, True)
    filters = ttk.Frame(options)
    filters.pack(side="left", padx=(16, 0))
    ttk.Label(filters, text="Include").pack(side="left")
    style = ttk.Style(window)
    preview = ScrolledText(frame, width=86, height=22, wrap="word", padx=14, pady=10,
                           font="TkDefaultFont", relief="solid", borderwidth=1, spacing1=2)
    preview.tag_configure("title", font=style.lookup("Heading.TLabel", "font"),
                          foreground=style.lookup("Heading.TLabel", "foreground"), spacing3=6)
    preview.tag_configure("heading", font=style.lookup("Label.TLabel", "font"), spacing3=4)
    preview.tag_configure("data", font="TkFixedFont", lmargin2=16)
    preview.pack(fill="both", expand=True)
    text = ""

    def refresh(*_) -> None:
        nonlocal text
        key = sessions[choice.current()]
        text = validation if key == "inputs" else reports.read(game, key, hardware=hardware.get(), gameplay=gameplay.get())
        for control in filters.winfo_children():
            control.configure(state="disabled" if key in ("inputs", "setup") else "normal")
        preview.configure(state="normal")
        preview.delete("1.0", "end")
        content = text or "Report unavailable. Reopen this window to refresh the list."
        summary, heading, details = content.partition(f"\n{reports.DETAILS}\n")
        preview.insert("end", summary)
        preview.tag_add("title", "1.0", "1.end")
        if heading:
            preview.insert("end", heading, "heading")
            preview.insert("end", details, "data")
        preview.yview_moveto(0)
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
        ttk.Checkbutton(filters, text=label, variable=variable, command=refresh).pack(side="left", padx=8)
    choice.bind("<<ComboboxSelected>>", refresh)
    ttk.Label(frame, text="Only the text above is saved. Nothing is uploaded.", style="Quiet.TLabel").pack(
        side="left", pady=(12, 0))
    save_button = ttk.Button(frame, text="Save report…", style="Accent.TButton", command=save)
    save_button.pack(side="right", pady=(12, 0))
    ttk.Button(frame, text="Close", command=window.destroy).pack(side="right", padx=8, pady=(12, 0))
    refresh()
