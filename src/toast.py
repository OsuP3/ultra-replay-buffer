"""
"Replay saved" pop-up that behaves like a game overlay:
- never takes focus, so a fullscreen game keeps keyboard/mouse (clicking it doesn't either)
- keeps itself above other always-on-top windows, since many games keep pushing themselves to the top
- appears on the monitor of the active window (where the game is)

It shows over borderless / "windowed fullscreen" games and the "fullscreen optimized" mode
Windows uses for most games. True exclusive fullscreen can't be drawn over by any normal window
(overlays like Discord's inject into the game for that), so the sound notification covers that case.
"""

import ctypes
import os
import tkinter as tk
from ctypes import wintypes

WIDTH, HEIGHT, MARGIN = 250, 60, 10
TOPMOST_REFRESH_MS = 250

GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000008, 0x00000080, 0x08000000
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
MONITOR_DEFAULTTOPRIMARY = 1


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO))


def _active_work_area():
    """(left, top, right, bottom) of the usable area on the monitor with the active window"""
    monitor = user32.MonitorFromWindow(user32.GetForegroundWindow(), MONITOR_DEFAULTTOPRIMARY)
    info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
    if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        r = info.rcWork
        return r.left, r.top, r.right, r.bottom
    return None


def _keep_on_top(hwnd):
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def show_toast(root, file_path, on_click, duration_ms=5000):
    """Show the pop-up for file_path; on_click(file_path) runs when it's clicked"""
    toast = tk.Toplevel(root)
    toast.withdraw()  # set it up fully before it appears, so it never grabs focus
    toast.overrideredirect(True)
    toast.attributes("-alpha", 0.9)

    area = _active_work_area()
    if area:
        left, top, right, bottom = area
    else:
        left, top, right, bottom = 0, 0, toast.winfo_screenwidth(), toast.winfo_screenheight() - 30
    toast.geometry(f"{WIDTH}x{HEIGHT}+{right - WIDTH - MARGIN}+{bottom - HEIGHT - MARGIN}")

    frame = tk.Frame(toast, bg="#333333")
    frame.pack(fill="both", expand=True)
    label = tk.Label(frame, text=os.path.basename(file_path), bg="#333333", fg="white", font=("Segoe UI", 10))
    label.pack(pady=10, padx=10)

    def clicked(_event=None):
        toast.destroy()
        on_click(file_path)

    for widget in (frame, label):
        widget.bind("<Button-1>", clicked)

    toast.update_idletasks()
    hwnd = int(toast.wm_frame(), 16)  # the real top-level window Tk wraps the toast in
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
    toast.deiconify()
    _keep_on_top(hwnd)

    def refresh_topmost():
        if toast.winfo_exists():
            _keep_on_top(hwnd)
            toast.after(TOPMOST_REFRESH_MS, refresh_topmost)

    toast.after(TOPMOST_REFRESH_MS, refresh_topmost)
    toast.after(duration_ms, lambda: toast.winfo_exists() and toast.destroy())
    return toast
