"""
Shared paths, settings and process helpers for the GUI and the service.
"""

import contextlib
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

# -------------------------------
# Paths
# -------------------------------
FROZEN = getattr(sys, "frozen", False)
# Folder holding the exes (frozen) or the source files (dev)
EXE_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
# Folder holding bundled data files (PyInstaller contents dir when frozen)
BUNDLE_DIR = getattr(sys, "_MEIPASS", EXE_DIR)

SERVICE_EXE_NAME = "OBS-Ultra-Replay-Buffer-Service.exe"
SERVICE_SCRIPT = os.path.join(EXE_DIR, "service.py")

APPDATA_DIR = os.path.join(os.getenv("LOCALAPPDATA") or os.getenv("TEMP", "."), "OBS-Ultra-Replay-Buffer")
SETTINGS_FILE = os.path.join(APPDATA_DIR, "settings.txt")
LOG_FILE = os.path.join(APPDATA_DIR, "ultra-replay-buffer.log")
FIRST_RUN_FILE = os.path.join(APPDATA_DIR, ".setup_done")

TEMP_DIR = os.getenv("TEMP") or os.getenv("TMP") or "."
LOCK_FILE = os.path.join(TEMP_DIR, "obs_toast.lock")
PID_FILE = os.path.join(TEMP_DIR, "obs_toast.pid")
REFRESH_FILE = os.path.join(TEMP_DIR, "obs_toast.refresh")

OBS_PROCESS_NAMES = ("obs64.exe", "obs32.exe")

NO_WINDOW = subprocess.CREATE_NO_WINDOW

# -------------------------------
# Settings
# -------------------------------
DEFAULTS = {
    "savereplaysound": "notification.wav",
    "sound": "no",
    "popup": "yes",
    "obs_exe_path": r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
    "obs_args": "--disable-crash-handler --disable-shutdown-check --startreplaybuffer --minimize-to-tray",
    "include_obs": "no",
}


def read_settings():
    """Read settings.txt as {key: value}, falling back to DEFAULTS for missing keys"""
    settings = dict(DEFAULTS)
    try:
        # utf-8-sig: tolerate a BOM from editors like Notepad/PowerShell
        with open(SETTINGS_FILE, "r", encoding="utf-8-sig") as f:
            for line in f:
                key, sep, value = line.partition("=")
                if sep:
                    value = value.strip()
                    if len(value) >= 2 and value[0] == value[-1] == '"':
                        value = value[1:-1]
                    settings[key.strip().lower()] = value
    except FileNotFoundError:
        pass
    return settings


def save_settings(settings):
    os.makedirs(APPDATA_DIR, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        for key, value in settings.items():
            f.write(f'{key}="{value}"\n')


def atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def request_refresh():
    """Ask a running service to reload its settings"""
    atomic_write(REFRESH_FILE, f"{time.time()}:{os.getpid()}")


def resolve_sound_file(setting):
    """Find the sound file: absolute path, else next to the exe, else in the bundle"""
    name = setting or "notification.wav"
    if os.path.isabs(name) and os.path.exists(name):
        return name
    # assets/ only exists when running from source
    for base in (EXE_DIR, BUNDLE_DIR, os.path.join(EXE_DIR, "..", "assets")):
        for candidate in (name, os.path.basename(name)):
            path = os.path.join(base, candidate)
            if os.path.exists(path):
                return path
    return name


# -------------------------------
# Processes (Toolhelp snapshot: much faster than spawning tasklist)
# -------------------------------
class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
_kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
_kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_INVALID_HANDLE = wintypes.HANDLE(-1).value
_TH32CS_SNAPPROCESS = 0x2


def running_processes():
    """Return {lowercase exe name: [pids]} for all running processes"""
    procs = {}
    snapshot = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == _INVALID_HANDLE:
        return procs
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            procs.setdefault(entry.szExeFile.lower(), []).append(entry.th32ProcessID)
            ok = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snapshot)
    return procs


def is_obs_running(procs=None):
    procs = running_processes() if procs is None else procs
    return any(name in procs for name in OBS_PROCESS_NAMES)


def read_pid_file():
    try:
        with open(PID_FILE, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


_kernel32.SetDllDirectoryW.argtypes = (wintypes.LPCWSTR,)


@contextlib.contextmanager
def normal_dll_search():
    """PyInstaller points the DLL search path at our bundle, and programs we start inherit it.
    Without resetting it, OBS (or the video player opened from a toast) would load our copies
    of DLLs such as VCRUNTIME140.dll instead of its own."""
    if not FROZEN:
        yield
        return
    _kernel32.SetDllDirectoryW(None)
    try:
        yield
    finally:
        _kernel32.SetDllDirectoryW(BUNDLE_DIR)


def launch_obs(exe, args):
    """Start OBS with its own folder as working directory (OBS needs this)"""
    with normal_dll_search():
        subprocess.Popen(f'"{exe}" {args}', cwd=os.path.dirname(exe))


def open_file(path):
    """Open a file with its default program"""
    with normal_dll_search():
        os.startfile(path)


# -------------------------------
# OBS window
# -------------------------------
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = (_WNDENUMPROC, wintypes.LPARAM)
_user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.IsWindowVisible.argtypes = (wintypes.HWND,)
_user32.IsIconic.argtypes = (wintypes.HWND,)
_user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
_user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)
_user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_SW_RESTORE = 9
# Qt (which OBS uses) gives each tray icon a hidden window of this class and sends it
# WM_APP + 101 for tray events; NIN_SELECT is a left click on the icon. Qt puts its
# version in front of the class name (e.g. "Qt683TrayIconMessageWindowClass" for Qt 6.8.3).
_QT_TRAY_CLASS_SUFFIX = "TrayIconMessageWindowClass"
_QT_TRAY_MESSAGE = 0x8000 + 101
_NIN_SELECT = 0x0400


def _find_obs_windows():
    """(main_hwnd or None, tray_hwnd or None, obs pid or None)"""
    procs = running_processes()
    pids = {pid for name in OBS_PROCESS_NAMES for pid in procs.get(name, [])}
    found = {"main": None, "tray": None, "pid": None}
    text = ctypes.create_unicode_buffer(512)

    def check(hwnd, _):
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            found["pid"] = pid.value
            _user32.GetClassNameW(hwnd, text, 512)
            if text.value.endswith(_QT_TRAY_CLASS_SUFFIX):
                found["tray"] = found["tray"] or hwnd
            else:
                _user32.GetWindowTextW(hwnd, text, 512)
                # Main window title looks like "OBS 31.1.2 - Profile: X - Scenes: Y"
                if text.value.startswith("OBS ") and "Profile:" in text.value:
                    found["main"] = found["main"] or hwnd
        return True

    _user32.EnumWindows(_WNDENUMPROC(check), 0)
    return found["main"], found["tray"], found["pid"]


def show_obs_window():
    """Bring OBS's main window to the front, also from the tray. Returns True on success.
    A hidden OBS window must be shown by OBS itself (via its tray icon): forcing it visible
    from outside leaves OBS thinking it's hidden, and it never paints (a blank white window)."""
    main, tray, pid = _find_obs_windows()
    if main and _user32.IsWindowVisible(main):
        if _user32.IsIconic(main):
            _user32.ShowWindow(main, _SW_RESTORE)
        _user32.SetForegroundWindow(main)
        return True
    if not tray:
        return False
    _user32.AllowSetForegroundWindow(pid)  # let OBS take focus when it shows itself
    _user32.PostMessageW(tray, _QT_TRAY_MESSAGE, 0, _NIN_SELECT)
    for _ in range(20):  # wait up to 2s for OBS to show the window
        time.sleep(0.1)
        main, _, _ = _find_obs_windows()
        if main and _user32.IsWindowVisible(main):
            _user32.SetForegroundWindow(main)
            return True
    return False
