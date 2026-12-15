"""
Run a callback when Windows is about to shut down / log off, before other apps
(OBS included) are told about it.

A hidden top-level window receives WM_QUERYENDSESSION. SetProcessShutdownParameters
with a high level asks Windows to notify this process ahead of normal apps, and
ShutdownBlockReasonCreate shows a reason if the callback takes a few seconds.
"""

import ctypes
import logging
import threading
from ctypes import wintypes

logger = logging.getLogger("ultra-replay-buffer")

WM_QUERYENDSESSION = 0x0011
SHUTDOWN_LEVEL_FIRST = 0x3FF  # highest level allowed for applications: notified first

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = (
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
)
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
user32.ShutdownBlockReasonCreate.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
user32.ShutdownBlockReasonDestroy.argtypes = (wintypes.HWND,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)


def install(on_shutdown, reason="Stopping OBS replay buffer..."):
    """Call on_shutdown() (blocking, keep it under ~5s) when Windows starts shutting down"""
    if not kernel32.SetProcessShutdownParameters(SHUTDOWN_LEVEL_FIRST, 0):
        logger.warning(f"SetProcessShutdownParameters failed: {ctypes.get_last_error()}")

    def wndproc(hwnd, msg, wparam, lparam):
        if msg == WM_QUERYENDSESSION:
            logger.info("Windows is shutting down")
            user32.ShutdownBlockReasonCreate(hwnd, reason)
            try:
                on_shutdown()
            except Exception:
                logger.exception("Shutdown handler failed")
            finally:
                user32.ShutdownBlockReasonDestroy(hwnd)
            return 1  # allow the shutdown to continue
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def message_loop():
        proc = WNDPROC(wndproc)  # must stay referenced while the window exists
        hinstance = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW(lpfnWndProc=proc, hInstance=hinstance, lpszClassName="UltraReplayBufferShutdownHook")
        if not user32.RegisterClassW(ctypes.byref(wc)):
            logger.error(f"RegisterClassW failed: {ctypes.get_last_error()}")
            return
        # A normal (never shown) top-level window: message-only windows don't get WM_QUERYENDSESSION
        hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "Ultra Replay Buffer", 0,
                                      0, 0, 0, 0, None, None, hinstance, None)
        if not hwnd:
            logger.error(f"CreateWindowExW failed: {ctypes.get_last_error()}")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=message_loop, daemon=True, name="shutdown-hook").start()
