"""
Windows-only helpers with no third-party packages (ctypes + winreg):

  * WinTray      a notification-area (tray) icon with a small menu, run on its
                 own thread; it reports clicks through a callback.
  * single instance: a named mutex, and a way to wake the running copy.
  * start with Windows: the HKCU Run entry.

Everything degrades to a no-op on other platforms.
"""

import os
import sys
import threading

IS_WINDOWS = sys.platform == "win32"

WINDOW_CLASS = "ForzaCarTrackerMsgWnd"
MUTEX_NAME = "Local\\ForzaCarTracker.SingleInstance"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Forza Car Tracker"
MINIMIZED_FLAG = "--minimized"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes
    import winreg

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR)]

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD),
                    ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
                    ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                    ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID),
                    ("hBalloonIcon", wintypes.HICON)]

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR,
                                       wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU,
                                       wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                   wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]
    user32.LoadIconW.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                                   ctypes.c_size_t, wintypes.LPCWSTR]
    user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      wintypes.LPVOID]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
MSG_TRAY = WM_APP + 1        # callback from the notification area
MSG_SHOW_ICON = WM_APP + 2   # posted by the UI thread
MSG_HIDE_ICON = WM_APP + 3
MSG_WAKE = WM_APP + 4        # a second copy of the app asks us to show up

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_CHECKED, MF_SEPARATOR = 0x0, 0x8, 0x800
TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0x2, 0x80, 0x100

CMD_OPEN, CMD_WEB, CMD_QUIT = 1, 2, 3


class WinTray:
    """A tray icon on a background thread with its own message loop.

    on_event(name) is called on that thread with "open", "web" or "quit";
    hand it to the UI thread (e.g. a queue polled with Tk.after), never touch
    Tk from it. The hidden window also exists while the icon is hidden, so a
    second launch can always find this copy and wake it ("open").
    """

    def __init__(self, tooltip, icon_path, on_event):
        self.tooltip = tooltip[:127]
        self.icon_path = icon_path
        self.on_event = on_event
        self.web_on = False          # shown as a check mark in the menu
        self.labels = {"open": "Open Forza Car Tracker", "web": "Web access",
                       "quit": "Quit"}       # menu texts, set by the app per language
        self.hwnd = None
        self._hicon = None
        self._icon_added = False
        self._want_icon = False
        self._ready = threading.Event()
        self._thread = None
        self._wndproc = None         # keep a reference: ctypes callbacks get GC'd
        self._taskbar_created = 0

    # ---- public API (call from any thread) ----
    def start(self):
        if not IS_WINDOWS or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()
        self._ready.wait(3)

    def show_icon(self):
        self._want_icon = True
        self._post(MSG_SHOW_ICON)

    def hide_icon(self):
        self._want_icon = False
        self._post(MSG_HIDE_ICON)

    def stop(self):
        self._post(WM_CLOSE)
        if self._thread:
            self._thread.join(2)

    def _post(self, msg):
        if IS_WINDOWS and self.hwnd:
            user32.PostMessageW(self.hwnd, msg, 0, 0)

    # ---- tray thread ----
    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        self._wndproc = WNDPROC(self._proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = WINDOW_CLASS
        user32.RegisterClassW(ctypes.byref(wc))
        # A plain hidden top-level window (not message-only) so FindWindow and
        # the "TaskbarCreated" broadcast both reach it.
        self.hwnd = user32.CreateWindowExW(0, WINDOW_CLASS, "Forza Car Tracker", 0,
                                           0, 0, 0, 0, None, None, hinst, None)
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self._hicon = self._load_icon()
        self._ready.set()
        if not self.hwnd:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _load_icon(self):
        if self.icon_path and os.path.exists(self.icon_path):
            cx, cy = user32.GetSystemMetrics(49), user32.GetSystemMetrics(50)
            h = user32.LoadImageW(None, self.icon_path, 1, cx, cy, 0x10)  # LR_LOADFROMFILE
            if h:
                return h
        return user32.LoadIconW(None, ctypes.c_void_p(32512))       # IDI_APPLICATION

    def _nid(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = MSG_TRAY
        nid.hIcon = self._hicon
        nid.szTip = self.tooltip
        return nid

    def _add_icon(self):
        if not self._icon_added:
            self._icon_added = bool(shell32.Shell_NotifyIconW(NIM_ADD,
                                                              ctypes.byref(self._nid())))

    def _remove_icon(self):
        if self._icon_added:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid()))
            self._icon_added = False

    def _menu(self):
        menu = user32.CreatePopupMenu()
        labels = dict(self.labels)
        user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, labels.get("open", "Open"))
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if self.web_on else 0),
                           CMD_WEB, labels.get("web", "Web access"))
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, labels.get("quit", "Quit"))
        user32.SetMenuDefaultItem(menu, CMD_OPEN, 0)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)     # so the menu closes on click-away
        cmd = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                                    pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        return {CMD_OPEN: "open", CMD_WEB: "web", CMD_QUIT: "quit"}.get(cmd)

    def _emit(self, name):
        try:
            self.on_event(name)
        # the callback belongs to the app; a bug there must not kill the loop
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    def _proc(self, hwnd, msg, wparam, lparam):
        if msg == MSG_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._emit("open")
            elif event == WM_RBUTTONUP:
                name = self._menu()
                if name:
                    self._emit(name)
            return 0
        if msg == MSG_SHOW_ICON:
            self._add_icon()
            return 0
        if msg == MSG_HIDE_ICON:
            self._remove_icon()
            return 0
        if msg == MSG_WAKE:
            self._emit("open")
            return 0
        if msg == self._taskbar_created and self._taskbar_created:
            self._icon_added = False              # Explorer restarted: re-add
            if self._want_icon:
                self._add_icon()
            return 0
        if msg == WM_CLOSE:
            self._remove_icon()
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            if self._hicon:
                user32.DestroyIcon(self._hicon)
                self._hicon = None
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


# ----------------------------------------------------------------------------
# Single instance
# ----------------------------------------------------------------------------
_mutex = None


def claim_single_instance():
    """True if this is the only running copy. Otherwise wakes the running copy
    (it shows its window) and returns False."""
    global _mutex  # pylint: disable=global-statement
    if not IS_WINDOWS:
        return True
    _mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() != 183:            # ERROR_ALREADY_EXISTS
        return True
    hwnd = user32.FindWindowW(WINDOW_CLASS, None)
    if hwnd:
        user32.PostMessageW(hwnd, MSG_WAKE, 0, 0)
        return False
    return True    # the other copy has no window (still starting / stuck): run anyway


# ----------------------------------------------------------------------------
# Start with Windows (HKCU\...\Run)
# ----------------------------------------------------------------------------
def launch_command(minimized):
    """Command line that starts this app (the exe, or pythonw + script in dev)."""
    if getattr(sys, "frozen", False):
        parts = [sys.executable]
    else:
        exe = sys.executable
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.basename(exe).lower() == "python.exe" and os.path.exists(pythonw):
            exe = pythonw
        parts = [exe, os.path.abspath(sys.argv[0])]
    cmd = " ".join(f'"{p}"' for p in parts)
    return cmd + (" " + MINIMIZED_FLAG if minimized else "")


def get_startup():
    """The current Run entry command, or None."""
    if not IS_WINDOWS:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE)
            return value
    except OSError:
        return None


def set_startup(enabled, minimized=True):
    """Create / update / remove the Run entry. Returns True on success."""
    if not IS_WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ,
                                  launch_command(minimized))
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
