"""
"OBS Replay Buffer" tab: edits OBS's own replay buffer settings
(length, max size, save shortcut) in the active OBS profile.
"""

import os
import tkinter as tk
from tkinter import ttk, messagebox

import common
import obs_profile as op

CTRL, SHIFT, ALT = 0x4, 0x1, 0x20000  # Tk event.state bits on Windows


def build_obs_tab(parent, flash, add_scene, open_obs):
    """Fill `parent` (a notebook page) with the OBS replay buffer editor"""
    parent.grid_columnconfigure(1, weight=1)
    state = {"loaded": None, "bindings": []}

    info_label = tk.Label(parent, text="", fg="gray")
    info_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(6, 8))

    def labelled(row, text, widget, extra=None):
        tk.Label(parent, text=text).grid(row=row, column=0, sticky="w", pady=2)
        cell = tk.Frame(parent)
        cell.grid(row=row, column=1, sticky="ew", pady=2, padx=(5, 0))
        cell.grid_columnconfigure(0, weight=1)
        w = widget(cell)
        w.grid(row=0, column=0, sticky="ew")
        if extra:
            extra(cell).grid(row=0, column=1, padx=(5, 0))
        return w

    seconds_var = tk.StringVar()
    size_var = tk.StringVar()
    shortcut_var = tk.StringVar()

    labelled(1, "Replay length (seconds):",
             lambda c: ttk.Spinbox(c, from_=1, to=op.MAX_REPLAY_SECONDS, increment=5, textvariable=seconds_var))
    labelled(2, "Max replay size (MB):",
             lambda c: ttk.Spinbox(c, from_=1, to=1_000_000, increment=64, textvariable=size_var))
    shortcut_entry = labelled(
        3, "Save replay shortcut:",
        lambda c: tk.Entry(c, textvariable=shortcut_var, state="readonly", readonlybackground="white"),
        lambda c: tk.Button(c, text="Clear", width=8, command=lambda: clear_shortcut()))

    tk.Label(parent, fg="gray", justify="left", text=(
        "Click the shortcut box and press the keys you want.\n"
        "Length and size can be changed while OBS is open. Changing the shortcut needs OBS closed.\n"
        f"Add Replay Scene creates '{op.REPLAY_SCENE}': records your fullscreen game, or your screen when none is open.")
    ).grid(row=4, column=1, sticky="w", padx=(5, 0), pady=(4, 0))

    buttons = tk.Frame(parent)
    buttons.grid(row=5, column=0, columnspan=2, pady=(12, 0))
    tk.Button(buttons, text="Open OBS", width=12, command=open_obs).pack(side=tk.LEFT, padx=5)
    tk.Button(buttons, text="Reload from OBS", width=15, command=lambda: load(announce=True)).pack(side=tk.LEFT, padx=5)
    save_btn = tk.Button(buttons, text="Save to OBS", width=15, command=lambda: save())
    save_btn.pack(side=tk.LEFT, padx=5)
    tk.Button(buttons, text="Add Replay Scene", width=15, command=add_scene).pack(side=tk.LEFT, padx=5)

    # ---- shortcut capture ----
    def show_bindings():
        b = state["bindings"]
        text = op.describe_binding(b[0]) if b else "(none)"
        if len(b) > 1:
            text += f"  (+{len(b) - 1} more, replaced if you change it)"
        shortcut_var.set(text)

    def on_key(event):
        key = op.obs_key_from_vk(event.keycode)
        if key:
            binding = {flag: True for flag, bit in (("control", CTRL), ("alt", ALT), ("shift", SHIFT))
                       if event.state & bit}
            binding["key"] = key
            state["bindings"] = [binding]
            show_bindings()
        return "break"

    def clear_shortcut():
        state["bindings"] = []
        show_bindings()

    shortcut_entry.bind("<KeyPress>", on_key)

    # ---- load / save ----
    def load(announce=False):
        path = op.current_profile_ini()
        if not path:
            info_label.config(text="Could not find your OBS profile. Is OBS installed and has it been opened once?", fg="red")
            save_btn.config(state="disabled")
            return
        try:
            s = op.read_replay_settings(path)
        except OSError as e:
            info_label.config(text=f"Could not read OBS settings: {e}", fg="red")
            save_btn.config(state="disabled")
            return
        state["loaded"] = dict(s, path=path)
        state["bindings"] = list(s["bindings"])
        seconds_var.set(str(s["seconds"]))
        size_var.set(str(s["size_mb"]))
        show_bindings()
        mode = "Advanced" if s["section"] == "AdvOut" else "Simple"
        profile = os.path.basename(os.path.dirname(path))
        note = "" if s["enabled"] else "   ·   replay buffer is OFF (Auto-Setup can turn it on)"
        info_label.config(text=f"OBS profile: {profile}   ·   {mode} output mode{note}",
                          fg="gray" if s["enabled"] else "red")
        save_btn.config(state="normal")
        if announce:
            flash("✓ Loaded from OBS")

    def parse_int(var, label, low, high):
        try:
            value = int(var.get().strip())
        except ValueError:
            value = None
        if value is None or not low <= value <= high:
            messagebox.showerror("OBS Replay Buffer", f"{label} must be a whole number from {low} to {high}.")
            return None
        return value

    def save():
        loaded = state["loaded"]
        seconds = parse_int(seconds_var, "Replay length", 1, op.MAX_REPLAY_SECONDS)
        size_mb = seconds is not None and parse_int(size_var, "Max replay size", 1, 1_000_000)
        if seconds is None or not size_mb:
            return
        values_changed = (seconds, size_mb) != (loaded["seconds"], loaded["size_mb"])
        shortcut_changed = state["bindings"] != loaded["bindings"]
        if not (values_changed or shortcut_changed):
            flash("Nothing changed")
            return

        if shortcut_changed:
            while common.is_obs_running():
                if not messagebox.askretrycancel(
                        "OBS Replay Buffer",
                        "OBS only reads its shortcuts when it starts, so it has to be closed to change one.\n\n"
                        "Close OBS, then press Retry. Cancel saves the other changes without the shortcut."):
                    shortcut_changed = False
                    break

        if not common.is_obs_running():
            try:
                op.write_replay_settings(loaded["path"], seconds, size_mb,
                                         state["bindings"] if shortcut_changed else None)
            except OSError as e:
                messagebox.showerror("OBS Replay Buffer", f"Could not save OBS settings: {e}")
                return
            load()
            flash("✓ Saved to OBS")
            return

        # OBS is open: change length/size through WebSocket
        if not values_changed:
            show_bindings()
            flash("Shortcut not changed (OBS was open)", "red", 3000)
            return
        restart = False
        if op.is_replay_buffer_active():
            restart = messagebox.askyesno(
                "Apply now?",
                "OBS uses the new length and size the next time the replay buffer starts.\n\n"
                "Restart the replay buffer now? This clears the footage currently in the buffer.\n\n"
                "(No = keep the current buffer; the change applies next time.)")
        try:
            op.apply_replay_settings_live(loaded["section"], seconds, size_mb, restart)
        except (ConnectionError, RuntimeError, OSError) as e:
            messagebox.showerror(
                "OBS Replay Buffer",
                f"Could not change the settings in OBS ({e}).\n\n"
                "Close OBS and press Save again, or use Auto-Setup to turn on OBS's WebSocket server.")
            return
        loaded.update(seconds=seconds, size_mb=size_mb)
        if state["bindings"] != loaded["bindings"]:
            state["bindings"] = list(loaded["bindings"])
            show_bindings()
            flash("✓ Length/size saved (shortcut not changed: OBS was open)", ms=4000)
        else:
            flash("✓ Saved to OBS" + (" and replay buffer restarted" if restart else ""), ms=3000)

    load()
    return load
