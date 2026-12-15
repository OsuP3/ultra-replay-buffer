"""
Ultra Replay Buffer - Background Service
Listens to OBS over WebSocket and shows a toast / plays a sound when a replay is saved.
"""

import atexit
import logging
import msvcrt
import os
import queue
import threading
import time
import tkinter as tk
import winsound
from logging.handlers import RotatingFileHandler

import common
import shutdown_hook
from obs_ws import ObsWebSocket

STOPPED = "OBS_WEBSOCKET_OUTPUT_STOPPED"
SHUTDOWN_STOP_TIMEOUT = 4.0  # seconds; Windows starts complaining at ~5

logger = logging.getLogger("ultra-replay-buffer")


def setup_logging():
    os.makedirs(common.APPDATA_DIR, exist_ok=True)
    handler = RotatingFileHandler(common.LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def acquire_single_instance_lock():
    """Return the open lock file, or None if another instance holds it"""
    lock_file = open(common.LOCK_FILE, "w")
    try:
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        return lock_file
    except OSError:
        lock_file.close()
        return None


class Service:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.toasts = queue.Queue()
        self.buffer_stopped = threading.Event()
        self.obs = ObsWebSocket(on_event=self.on_obs_event, on_connect=self.on_obs_connect)
        self.load_settings()

    # -------------------------------
    # Settings
    # -------------------------------
    def load_settings(self):
        s = common.read_settings()
        sound_file = common.resolve_sound_file(s["savereplaysound"])
        sound_enabled = s["sound"].lower() == "yes"
        if sound_enabled and not os.path.exists(sound_file):
            logger.warning(f"Sound file '{sound_file}' not found. Disabling sound.")
            sound_enabled = False
        self.sound_file = sound_file
        self.sound_enabled = sound_enabled
        self.popup_enabled = s["popup"].lower() == "yes"
        self.obs_exe = s["obs_exe_path"]
        self.obs_args = s["obs_args"]

    def ensure_obs_running(self):
        if not os.path.exists(self.obs_exe):
            logger.warning(f"OBS executable not found at '{self.obs_exe}'. It will be skipped.")
            return
        if common.is_obs_running():
            logger.info("OBS is already running; skipping launch.")
            return
        try:
            common.launch_obs(self.obs_exe, self.obs_args)
            logger.info("OBS started.")
        except OSError:
            logger.exception("Failed to start OBS")

    # -------------------------------
    # OBS WebSocket
    # -------------------------------
    def on_obs_connect(self):
        status = self.obs.request("GetReplayBufferStatus")
        if status is None:
            return
        if status.get("outputActive"):
            logger.info("Replay buffer already active")
        elif self.obs.request("StartReplayBuffer") is not None:
            logger.info("Replay buffer started")

    def on_obs_event(self, event_type, data):
        if event_type == "ReplayBufferSaved":
            path = data.get("savedReplayPath", "")
            logger.info(f"Replay saved: {path}")
            if self.popup_enabled:
                self.toasts.put(path)
            if self.sound_enabled:
                winsound.PlaySound(self.sound_file, winsound.SND_FILENAME | winsound.SND_ASYNC)
        elif event_type == "ReplayBufferStateChanged":
            logger.info(f"Replay buffer state: {data.get('outputState')}")
            if data.get("outputState") == STOPPED:
                self.buffer_stopped.set()

    def on_windows_shutdown(self):
        """Stop the replay buffer before OBS hears about the shutdown, so it has nothing to warn about"""
        if not self.obs.connected:
            logger.info("Shutdown: not connected to OBS, nothing to do")
            return
        deadline = time.monotonic() + SHUTDOWN_STOP_TIMEOUT
        status = self.obs.request("GetReplayBufferStatus", timeout=1.0)
        if not status or not status.get("outputActive"):
            logger.info("Shutdown: replay buffer not active")
            return
        self.buffer_stopped.clear()
        self.obs.request("StopReplayBuffer", timeout=max(0.1, deadline - time.monotonic()))
        if self.buffer_stopped.wait(max(0.0, deadline - time.monotonic())):
            logger.info("Shutdown: replay buffer stopped")
        else:
            logger.warning("Shutdown: replay buffer did not stop in time")

    # -------------------------------
    # Tk-thread loops (toasts + refresh requests)
    # -------------------------------
    def show_toast(self, file_path, duration_ms=5000):
        toast = tk.Toplevel(self.root)
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        toast.attributes("-alpha", 0.9)

        width, height = 250, 60
        x = toast.winfo_screenwidth() - width - 10
        y = toast.winfo_screenheight() - height - 40
        toast.geometry(f"{width}x{height}+{x}+{y}")

        def open_file(_event=None):
            try:
                os.startfile(file_path)
            except OSError:
                logger.exception("Failed to open file from toast")
            toast.destroy()

        frame = tk.Frame(toast, bg="#333333")
        frame.pack(fill="both", expand=True)
        label = tk.Label(frame, text=os.path.basename(file_path), bg="#333333", fg="white", font=("Segoe UI", 10))
        label.pack(pady=10, padx=10)
        for widget in (frame, label):
            widget.bind("<Button-1>", open_file)
        toast.after(duration_ms, toast.destroy)

    def poll_toasts(self):
        try:
            while True:
                self.show_toast(self.toasts.get_nowait())
        except queue.Empty:
            pass
        self.root.after(200, self.poll_toasts)

    def poll_refresh(self):
        if os.path.exists(common.REFRESH_FILE):
            try:
                os.remove(common.REFRESH_FILE)
            except OSError:
                logger.exception("Failed removing refresh file")
            logger.info("Reloading settings")
            try:
                self.load_settings()
                self.ensure_obs_running()
            except Exception:
                logger.exception("Failed to reload settings")
        self.root.after(1000, self.poll_refresh)

    def run(self):
        shutdown_hook.install(self.on_windows_shutdown)
        # Give OBS a moment in case it was launched at login at the same time
        time.sleep(1)
        self.ensure_obs_running()
        threading.Thread(target=self.obs.run_forever, daemon=True, name="obs-websocket").start()
        self.root.after(200, self.poll_toasts)
        self.root.after(1000, self.poll_refresh)
        logger.info("Ready: waiting for replay saves from OBS")
        self.root.mainloop()


def run_service():
    setup_logging()
    logger.info("Starting ultra-replay-buffer service")
    logger.info(f"EXE_DIR: {common.EXE_DIR}, BUNDLE_DIR: {common.BUNDLE_DIR}")

    lock_file = acquire_single_instance_lock()
    if lock_file is None:
        # Already running: ask that instance to reload instead
        try:
            common.request_refresh()
            logger.info("Refresh requested; exiting launcher")
        except OSError:
            pass
        return

    try:
        common.atomic_write(common.PID_FILE, str(os.getpid()))
    except OSError as e:
        logger.error(f"Failed to write PID file: {e}")

    def cleanup():
        lock_file.close()
        for path in (common.PID_FILE, common.LOCK_FILE):
            try:
                os.remove(path)
            except OSError:
                pass
        logger.info("Exiting and cleaned up")

    atexit.register(cleanup)

    try:
        Service().run()
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received, exiting")


if __name__ == "__main__":
    run_service()
