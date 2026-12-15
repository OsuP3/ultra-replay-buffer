"""
Ultra Replay Buffer - Settings GUI
Configure and control the replay buffer service
"""

import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import common
import obs_profile as op
import obs_tab

STARTUP_SHORTCUT = os.path.join(
    os.getenv("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup", "OBS-Ultra-Replay-Buffer.lnk"
)
# Settings whose change means a running service must reload
SERVICE_KEYS = ("savereplaysound", "sound", "popup", "obs_exe_path", "obs_args")
NO_SCENE = "(None)"


# -------------------------------
# Service process control
# -------------------------------
def service_command():
    if common.FROZEN:
        return [os.path.join(common.EXE_DIR, common.SERVICE_EXE_NAME)]
    return [sys.executable, common.SERVICE_SCRIPT]


def is_service_running():
    procs = common.running_processes()
    if common.SERVICE_EXE_NAME.lower() in procs:
        return True
    # Dev mode: service runs under python(w).exe, so match the PID file
    pid = common.read_pid_file()
    return pid is not None and (pid in procs.get("python.exe", []) or pid in procs.get("pythonw.exe", []))


def start_service():
    subprocess.Popen(service_command(), creationflags=common.NO_WINDOW)


def stop_service():
    if common.FROZEN:
        args = ["taskkill", "/F", "/IM", common.SERVICE_EXE_NAME]
    else:
        pid = common.read_pid_file()
        args = ["taskkill", "/F", "/PID", str(pid)] if pid else None
    if args:
        subprocess.run(args, capture_output=True, creationflags=common.NO_WINDOW)
    # A killed service can't run its own cleanup
    for path in (common.PID_FILE, common.LOCK_FILE):
        try:
            os.remove(path)
        except OSError:
            pass


def stop_obs():
    """Force-kill OBS (safe when it runs with --disable-shutdown-check) and wait up to 2s"""
    if not common.is_obs_running():
        return
    args = ["taskkill", "/F", "/T"]
    for name in common.OBS_PROCESS_NAMES:
        args += ["/IM", name]
    subprocess.run(args, capture_output=True, timeout=5, creationflags=common.NO_WINDOW)
    for _ in range(10):
        if not common.is_obs_running():
            return
        time.sleep(0.2)


# -------------------------------
# Startup shortcut
# -------------------------------
def is_startup_enabled():
    return os.path.exists(STARTUP_SHORTCUT)


def set_startup(enabled):
    try:
        if not enabled:
            if os.path.exists(STARTUP_SHORTCUT):
                os.remove(STARTUP_SHORTCUT)
            return
        if common.FROZEN:
            target, arguments = os.path.join(common.EXE_DIR, common.SERVICE_EXE_NAME), ""
        else:
            pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            target = pythonw if os.path.exists(pythonw) else sys.executable
            arguments = f'"{common.SERVICE_SCRIPT}"'

        def ps_quote(s):
            return "'" + s.replace("'", "''") + "'"

        script = (
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + ps_quote(STARTUP_SHORTCUT) + ");"
            "$s.TargetPath = " + ps_quote(target) + ";"
            "$s.Arguments = " + ps_quote(arguments) + ";"
            "$s.WorkingDirectory = " + ps_quote(common.EXE_DIR) + ";"
            "$s.Save()"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", script],
                       capture_output=True, timeout=15, creationflags=common.NO_WINDOW)
    except Exception as e:
        messagebox.showerror("Error", f"Failed to change startup setting: {e}")


# -------------------------------
# OBS scene argument
# -------------------------------
SCENE_ARG = re.compile(r'\s*--scene\s+(?:"([^"]+)"|(\S+))')


def get_scene_from_args(args):
    match = SCENE_ARG.search(args)
    return (match.group(1) or match.group(2)) if match else None


def set_scene_in_args(args, scene):
    args = SCENE_ARG.sub("", args).strip()
    if scene and scene != NO_SCENE:
        args = f'{args} --scene "{scene}"'
    return args


# -------------------------------
# GUI
# -------------------------------
WINDOW_BG = "#d4d4d4"   # behind everything
PAGE_BG = "#ececec"     # tab pages and the selected tab
TAB_IDLE = "#bcbcbc"    # tabs that aren't selected
TAB_HOVER = "#cdcdcd"
BORDER = "#9a9a9a"


def apply_theme(root):
    """Gray window with clearly separated tabs. Must run before any widgets are created."""
    # Plain tk widgets get their colors from the option database: gray outside the tabs, lighter inside
    for cls in ("Frame", "Label", "Checkbutton"):
        root.option_add(f"*{cls}.background", WINDOW_BG)
        root.option_add(f"*TNotebook*{cls}.background", PAGE_BG)
    root.option_add("*Checkbutton.activeBackground", WINDOW_BG)
    root.configure(bg=WINDOW_BG)

    # Windows' native ttk theme ignores tab colors, 'clam' honors them
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TNotebook", background=WINDOW_BG, bordercolor=BORDER, tabmargins=(2, 4, 2, 0))
    tab_padding = (12, 3)
    style.configure("TNotebook.Tab", background=TAB_IDLE, bordercolor=BORDER, padding=tab_padding)
    # clam gives the selected tab its own padding; use the same so both tabs are the same size,
    # and lift the selected one slightly so it reads as "in front"
    style.map("TNotebook.Tab",
              background=[("selected", PAGE_BG), ("active", TAB_HOVER)],
              padding=[("selected", tab_padding)],
              expand=[("selected", (1, 2, 1, 0))])
    # Keep readonly dropdowns white like the text boxes
    style.map("TCombobox",
              fieldbackground=[("readonly", "white")],
              selectbackground=[("readonly", "white")],
              selectforeground=[("readonly", "black")])

def run_gui():
    current = common.read_settings()

    root = tk.Tk()
    root.title("Ultra Replay Buffer")
    apply_theme(root)
    root.grid_rowconfigure(1, weight=1)
    root.grid_columnconfigure(0, weight=1)

    status_after = None

    def flash(text, color="green", ms=2000):
        nonlocal status_after
        save_status_label.config(text=text, fg=color)
        if status_after:
            root.after_cancel(status_after)
        status_after = root.after(ms, lambda: save_status_label.config(text=""))

    def set_entry(entry, value):
        entry.delete(0, tk.END)
        entry.insert(0, value)

    # ---- status / control ----
    def update_status():
        running = is_service_running()
        status_label.config(text="● Running" if running else "● Stopped", fg="green" if running else "red")
        toggle_btn.config(text="Stop" if running else "Start", state="normal")
        refresh_btn.config(state="normal" if running else "disabled")
        ws_text, ws_color = op.websocket_status()
        ws_label.config(text=ws_text, fg=ws_color)
        return running

    def auto_refresh_status():
        update_status()
        root.after(3000, auto_refresh_status)

    def poll_until_running(tries):
        """Re-check status every 500ms until the service shows up"""
        if not update_status() and tries > 0:
            root.after(500, lambda: poll_until_running(tries - 1))

    def on_start():
        try:
            start_service()
        except OSError as e:
            messagebox.showerror("Error", f"Failed to start: {e}")
            return
        toggle_btn.config(text="Starting...", state="disabled")  # until the status check sees it
        root.after(500, lambda: poll_until_running(5))
        flash("✓ Started!")

    def on_stop():
        stop_service()
        if include_obs_var.get():
            stop_obs()
        update_status()
        flash("✓ Stopped!")

    def on_restart():
        stop_service()
        if include_obs_var.get():
            stop_obs()  # the service starts OBS again
        update_status()

        def do_restart():
            start_service()
            root.after(1000, lambda: poll_until_running(20))
            flash("✓ Script restarted (OBS will restart)" if include_obs_var.get() else "✓ Restarted!")

        root.after(500, do_restart)

    def on_refresh():
        try:
            common.request_refresh()
        except OSError as e:
            flash(f"Refresh failed: {e}", "red", 3000)
            return
        update_status()
        flash("✓ Refreshed!")

    # ---- settings ----
    def wait_for_obs_closed(what):
        """OBS holds its settings in memory and would overwrite our changes, so it must be closed"""
        while common.is_obs_running():
            if not messagebox.askretrycancel(
                    "Auto-Setup",
                    f"{what} turned off in OBS.\n\n"
                    "Please close OBS so Auto-Setup can turn it on, then press Retry."):
                return False
        return True

    def run_auto_setup():
        lines, all_ok = [], True

        obs_exe = op.detect_obs_exe()
        if obs_exe:
            set_entry(obs_exe_path_entry, obs_exe)
            lines.append(f"OBS: found at {obs_exe}")
        else:
            all_ok = False
            lines.append("OBS: not found, please set the path manually.")

        # Work out what needs changing before asking the user to close OBS (once)
        profile_ini = op.current_profile_ini()
        try:
            rb_needed = bool(profile_ini) and not op.is_replay_buffer_enabled(profile_ini)
        except OSError:
            rb_needed = False
            profile_ini = None
        ws_needed = not op.is_websocket_ready()

        if not profile_ini:
            all_ok = False
            lines.append("Replay buffer: could not find your OBS profile. "
                         "Turn it on in OBS: Settings > Output > Replay Buffer.")
        elif not rb_needed:
            lines.append("Replay buffer: already on.")
        if not ws_needed:
            lines.append("WebSocket: already on.")

        if rb_needed or ws_needed:
            what = " and ".join(name for name, needed in
                                (("The replay buffer", rb_needed), ("the WebSocket server", ws_needed)) if needed)
            what += " are" if rb_needed and ws_needed else " is"
            if not wait_for_obs_closed(what):
                all_ok = False
                lines.append(f"{what[0].upper() + what[1:]} still off because OBS was open. "
                             "Run Auto-Setup again after closing OBS.")
            else:
                for needed, action, label in ((rb_needed, lambda: op.enable_replay_buffer(profile_ini), "Replay buffer"),
                                              (ws_needed, enable_websocket, "WebSocket")):
                    if not needed:
                        continue
                    try:
                        action()
                        lines.append(f"{label}: turned on (old settings backed up).")
                    except OSError as e:
                        all_ok = False
                        lines.append(f"{label}: could not change OBS settings ({e}).")

        update_status()
        reload_obs_tab()
        if all_ok:
            flash("✓ OBS is set up", ms=4000)
        else:
            messagebox.showinfo("Auto-Setup", "\n\n".join(lines))

        if op.is_websocket_ready() and op.REPLAY_SCENE not in op.get_obs_scenes() and messagebox.askyesno(
                "Auto-Setup",
                f"Add a '{op.REPLAY_SCENE}' scene to OBS?\n\n"
                "It records whatever game you have fullscreen (Game Capture), and your screen "
                "when no game is open (Display Capture). It switches by itself.\n\n"
                "OBS will be started if it isn't running."):
            add_replay_scene()

    def open_obs():
        if common.is_obs_running():
            if common.show_obs_window():
                return
            flash("Couldn't bring up OBS - open it from its tray icon", "red", 4000)
            return
        exe = obs_exe_path_entry.get()
        if not os.path.exists(exe):
            messagebox.showerror("Open OBS", f"OBS wasn't found at:\n{exe}\n\nSet the OBS Exe Path in App Settings.")
            return
        # Opened on purpose, so don't hide it in the tray
        args = re.sub(r"\s*--minimize-to-tray\b", "", obs_args_entry.get()).strip()
        try:
            common.launch_obs(exe, args)
        except OSError as e:
            messagebox.showerror("Open OBS", f"Could not start OBS: {e}")
            return
        flash("✓ Starting OBS...")

    # ---- replay scene ----
    scene_job = {"thread": None, "result": None}

    def add_replay_scene():
        """Create the replay scene in OBS (starting OBS first if needed) without freezing the window"""
        if scene_job["thread"] and scene_job["thread"].is_alive():
            return
        exe, args = obs_exe_path_entry.get(), obs_args_entry.get()

        def work():
            try:
                if not common.is_obs_running():
                    if not os.path.exists(exe):
                        raise RuntimeError(f"OBS isn't running and wasn't found at {exe}")
                    common.launch_obs(exe, args)
                deadline = time.monotonic() + 45  # OBS can take a while to start
                while True:
                    try:
                        scene_job["result"] = ("ok", op.create_replay_scene())
                        return
                    except ConnectionError:
                        if time.monotonic() > deadline:
                            raise
                        time.sleep(1)
            except Exception as e:
                scene_job["result"] = ("error", e)

        scene_job["result"] = None
        scene_job["thread"] = threading.Thread(target=work, daemon=True)
        scene_job["thread"].start()
        flash("Adding replay scene to OBS...", "gray", 60000)
        root.after(300, wait_for_scene_job)

    def wait_for_scene_job():
        if scene_job["result"] is None:
            root.after(300, wait_for_scene_job)
            return
        status, value = scene_job["result"]
        if status == "error":
            flash("")
            messagebox.showerror(
                "Replay Scene",
                f"Could not add the scene: {value}\n\n"
                "Make sure OBS's WebSocket server is on (Auto-Setup can do it), then try again.")
            return
        # Make it the scene OBS starts on too
        scene_combo["values"] = [NO_SCENE] + sorted(set(op.get_obs_scenes()) | {op.REPLAY_SCENE})
        scene_combo.set(op.REPLAY_SCENE)
        on_save()
        flash(f"✓ '{op.REPLAY_SCENE}' {'added and ' if value else ''}selected in OBS", ms=4000)

    def check_first_run():
        if os.path.exists(common.SETTINGS_FILE) and os.path.exists(common.FIRST_RUN_FILE):
            return
        wants_setup = messagebox.askyesno(
            "First Time Setup",
            "Would you like to auto-detect your OBS setup?\n\n"
            "This will find your OBS installation and turn on\n"
            "OBS's replay buffer and WebSocket server if they're off.\n\n"
            "You can also run this later from the 'Auto-Setup' button."
        )
        try:
            os.makedirs(common.APPDATA_DIR, exist_ok=True)
            with open(common.FIRST_RUN_FILE, "w") as f:
                f.write("1")
        except OSError:
            pass
        if wants_setup:
            root.after(100, run_auto_setup)

    def on_save():
        old = common.read_settings()
        obs_args = set_scene_in_args(obs_args_entry.get(), scene_combo.get())
        set_entry(obs_args_entry, obs_args)
        new = {
            "savereplaysound": savereplaysound_entry.get(),
            "sound": sound_combo.get(),
            "popup": popup_combo.get(),
            "obs_exe_path": obs_exe_path_entry.get(),
            "obs_args": obs_args,
            "include_obs": "yes" if include_obs_var.get() else "no",
        }
        common.save_settings(new)

        if startup_var.get() != is_startup_enabled():
            set_startup(startup_var.get())

        if any(old[k] != new[k] for k in SERVICE_KEYS) and is_service_running():
            on_refresh()
        flash("✓ Saved!")

    def refresh_scenes():
        scenes = op.get_obs_scenes()
        scene_combo["values"] = [NO_SCENE] + scenes
        flash(f"✓ Found {len(scenes)} scenes")

    def browse_file(entry, filetypes):
        filename = filedialog.askopenfilename(filetypes=filetypes)
        if filename:
            set_entry(entry, filename)

    # ---- header ----
    header_frame = tk.Frame(root)
    header_frame.grid(row=0, column=0, columnspan=2, pady=(10, 5), sticky="ew")
    header_frame.grid_columnconfigure(0, weight=1)
    tk.Label(header_frame, text="Settings", font=("Arial", 14, "bold")).grid(row=0, column=0, pady=(0, 5))

    control_frame = tk.Frame(header_frame)
    control_frame.grid(row=1, column=0)
    status_label = tk.Label(control_frame, text="● Checking...", fg="gray")
    status_label.grid(row=0, column=0, padx=5)
    # One button that starts or stops depending on whether the service is running
    toggle_btn = tk.Button(control_frame, text="Start", width=8,
                           command=lambda: on_stop() if is_service_running() else on_start())
    restart_btn = tk.Button(control_frame, text="Restart", command=on_restart, width=8)
    refresh_btn = tk.Button(control_frame, text="Refresh", command=on_refresh, width=8)
    for col, btn in enumerate((toggle_btn, restart_btn, refresh_btn), start=1):
        btn.grid(row=0, column=col, padx=2)

    include_obs_var = tk.BooleanVar(value=current["include_obs"].lower() == "yes")
    tk.Checkbutton(control_frame, text="Include OBS", variable=include_obs_var).grid(row=0, column=5, padx=(10, 5))
    startup_var = tk.BooleanVar(value=is_startup_enabled())
    tk.Checkbutton(control_frame, text="Run on Startup", variable=startup_var).grid(row=0, column=6, padx=5)
    ws_label = tk.Label(header_frame, text="", fg="gray")
    ws_label.grid(row=2, column=0, pady=(4, 0))

    # ---- tabs ----
    notebook = ttk.Notebook(root)
    notebook.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=10)
    frame = tk.Frame(notebook, padx=8, pady=8)       # this app's settings
    frame.grid_columnconfigure(1, weight=1)
    obs_page = tk.Frame(notebook, padx=8, pady=8)    # OBS's own replay buffer settings
    notebook.add(frame, text="App Settings")
    notebook.add(obs_page, text="OBS Replay Buffer")

    def add_row(label, widget_factory):
        """Add a labelled row; widget_factory(parent) builds the right-hand side"""
        row = frame.grid_size()[1]
        tk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=2)
        cell = tk.Frame(frame)
        cell.grid(row=row, column=1, sticky="ew", pady=2, padx=(5, 0))
        cell.grid_columnconfigure(0, weight=1)
        return widget_factory(cell)

    def entry_row(label, key, extra=None):
        def build(cell):
            entry = tk.Entry(cell)
            entry.insert(0, current[key])
            entry.grid(row=0, column=0, sticky="ew")
            if extra:
                extra(cell, entry).grid(row=0, column=1, padx=(5, 0))
            return entry
        return add_row(label, build)

    def combo_row(label, key, values):
        def build(cell):
            combo = ttk.Combobox(cell, values=values, state="readonly")
            combo.set(current[key])
            combo.grid(row=0, column=0, sticky="ew")
            return combo
        return add_row(label, build)

    audio_types = [("Audio Files", "*.wav *.mp3 *.ogg"), ("All Files", "*.*")]
    exe_types = [("Executable", "*.exe"), ("All Files", "*.*")]

    savereplaysound_entry = entry_row("Save Replay Sound:", "savereplaysound", lambda cell, e: tk.Button(
        cell, text="Browse...", command=lambda: browse_file(e, audio_types)))
    sound_combo = combo_row("Sound:", "sound", ["yes", "no"])
    popup_combo = combo_row("Popup:", "popup", ["yes", "no"])
    obs_exe_path_entry = entry_row("OBS Exe Path:", "obs_exe_path", lambda cell, e: tk.Button(
        cell, text="Browse...", command=lambda: browse_file(e, exe_types)))
    obs_args_entry = entry_row("OBS Args:", "obs_args")

    obs_scenes = op.get_obs_scenes()
    current_scene = get_scene_from_args(current["obs_args"])

    def build_scene(cell):
        combo = ttk.Combobox(cell, values=[NO_SCENE] + obs_scenes, state="readonly")
        combo.set(current_scene if current_scene in obs_scenes else NO_SCENE)
        combo.grid(row=0, column=0, sticky="ew")
        tk.Button(cell, text="Refresh", command=refresh_scenes, width=8).grid(row=0, column=1, padx=(5, 0))
        return combo

    scene_combo = add_row("Start Scene:", build_scene)
    tk.Button(frame, text="Save Settings", command=on_save, width=15).grid(
        row=frame.grid_size()[1], column=0, columnspan=2, pady=(12, 0))

    reload_obs_tab = obs_tab.build_obs_tab(obs_page, lambda *a, **k: flash(*a, **k),
                                           add_scene=lambda: add_replay_scene(),
                                           open_obs=lambda: open_obs())

    # ---- bottom buttons ----
    button_frame = tk.Frame(root)
    button_frame.grid(row=2, column=0, columnspan=2, pady=10)
    save_status_label = tk.Label(button_frame, text="", fg="green")
    save_status_label.pack()
    buttons_row = tk.Frame(button_frame)
    buttons_row.pack()
    tk.Button(buttons_row, text="Auto-Setup", command=run_auto_setup, width=12).pack(side=tk.LEFT, padx=5)

    # Size the window to fit the tallest tab (works at any Windows display scaling)
    root.update_idletasks()
    root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())
    root.geometry(f"{max(800, root.winfo_reqwidth())}x{root.winfo_reqheight()}")

    root.after(200, check_first_run)
    root.after(100, auto_refresh_status)
    root.mainloop()


if __name__ == "__main__":
    run_gui()
