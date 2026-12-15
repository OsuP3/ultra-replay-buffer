"""
Shared paths, settings and process helpers for the GUI and the service.
"""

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


def launch_obs(exe, args):
    """Start OBS with its own folder as working directory (OBS needs this)"""
    subprocess.Popen(f'"{exe}" {args}', cwd=os.path.dirname(exe))
