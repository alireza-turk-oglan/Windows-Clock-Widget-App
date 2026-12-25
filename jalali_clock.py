"""Jalali (Persian) clock, date and calendar for the Windows 11 taskbar.

Left-click the clock or tray icon for the calendar, right-click for the menu.
"""
import sys
import os
import json
import time
import ctypes
import threading
from datetime import date, datetime
from zoneinfo import ZoneInfo, available_timezones

from PySide6.QtCore import Qt, QTimer, QPoint, QRect, QEvent, Signal
from PySide6.QtGui import (QPainter, QColor, QFont, QFontMetrics, QIcon, QImage,
                           QPixmap, QActionGroup, QGuiApplication, QCursor,
                           QFontDatabase)
from PySide6.QtWidgets import (QApplication, QWidget, QMenu, QSystemTrayIcon,
                               QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
                               QGroupBox, QComboBox, QRadioButton, QButtonGroup,
                               QCheckBox, QSpinBox, QSlider, QPushButton, QLabel,
                               QGridLayout, QMessageBox, QTabWidget, QColorDialog,
                               QFileDialog, QFrame)

import jalali_lockscreen as lockscreen

# Menu and dialog fonts; the first one installed wins.
UI_FONT_FAMILIES = ["Mikhak", "Mikhak FD", "Segoe UI", "Tahoma"]
UI_FONT_SIZE_PT = 10
MIN_FONT, MAX_FONT = 8, 40

APP_NAME = "JalaliTaskbarClock"
IS_WIN = sys.platform == "win32"
DEVELOPER = "Alireza Hosseinzadeh"
REPO_URL = "https://github.com/alireza-turk-oglan/Windows-Clock-Widget-App"

# --- Jalali calendar ----------------------------------------------------------
J_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
            "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
# Indexed by date.weekday(): Monday is 0.
J_WEEKDAYS = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]
FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def gregorian_to_jalali(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 + gd + g_d_m[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy, jm, jd):
    jy += 1595
    days = (-355668 + 365 * jy + (jy // 33) * 8 + (jy % 33 + 3) // 4 + jd
            + ((jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186))
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    lengths = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    for n in lengths:
        if gd <= n:
            break
        gd -= n
        gm += 1
    return gy, gm, gd


def jalali_month_length(jy, jm):
    """Number of days in a Jalali month."""
    next_y, next_m = (jy + 1, 1) if jm == 12 else (jy, jm + 1)
    return (date(*jalali_to_gregorian(next_y, next_m, 1))
            - date(*jalali_to_gregorian(jy, jm, 1))).days


def format_now(cfg, now=None):
    """Return (time text, date text, tooltip) for the current settings."""
    try:
        tz = ZoneInfo(cfg["tz"])
    except Exception:
        tz = ZoneInfo("Asia/Tehran")
    now = now or datetime.now(tz)
    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    wd = J_WEEKDAYS[now.weekday()]

    if cfg["hour24"]:
        fmt = "%H:%M:%S" if cfg["seconds"] else "%H:%M"
        t = now.strftime(fmt)
    else:
        h12 = now.hour % 12 or 12
        t = f"{h12:02d}:{now.minute:02d}"
        if cfg["seconds"]:
            t += f":{now.second:02d}"
        t += " ق.ظ" if now.hour < 12 else " ب.ظ"

    if cfg["date_style"] == "long":
        d = f"{wd} {jd} {J_MONTHS[jm - 1]} {jy}"
    else:
        d = f"{jy:04d}/{jm:02d}/{jd:02d}"

    tip = (f"{wd} {jd} {J_MONTHS[jm - 1]} {jy}\n"
           f"{now.strftime('%Y-%m-%d')}  ({cfg['tz']}, UTC{now.strftime('%z')})")

    if cfg["persian_digits"]:
        t, d, tip = (x.translate(FA_DIGITS) for x in (t, d, tip))
    return t, d, tip


def lock_texts(cfg):
    """Return (date, time) for the lock screen; time is "" when turned off."""
    try:
        tz = ZoneInfo(cfg["tz"])
    except Exception:
        tz = ZoneInfo("Asia/Tehran")
    now = datetime.now(tz)
    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    d = f"{J_WEEKDAYS[now.weekday()]} ، {jd:02d} {J_MONTHS[jm - 1]} {jy}"
    hour, suffix = now.hour, ""
    if not cfg["hour24"]:
        hour, suffix = hour % 12 or 12, " ق.ظ" if hour < 12 else " ب.ظ"
    # Keep the hour before the minute inside Persian text.
    t = f"\u202d{hour:02d} : {now.minute:02d}\u202c{suffix}" if cfg["lock_time"] else ""
    if cfg["persian_digits"]:
        d, t = d.translate(FA_DIGITS), t.translate(FA_DIGITS)
    return d, t


# --- Configuration ------------------------------------------------------------
DEFAULTS = {
    "tz": "Asia/Tehran",
    "mode": "overlay",       # "overlay" covers the Windows clock, "beside" sits next to it
    "seconds": True,
    "hour24": True,
    "persian_digits": False,
    "date_style": "short",   # "short" (numeric) or "long" (with month name)
    "align": "center",       # "right", "center" or "left"
    "font_size": 13,         # pixels
    "trim_top": 1,           # physical pixels removed from the top
    "offset": 0,             # horizontal shift, positive moves left
    "cover_width": 96,       # minimum width
    "cal_font": "Vazir",     # "" uses the application font
    "cal_font_size": 12,     # points
    "lock_enabled": False,   # date and time on the lock screen
    "lock_style": lockscreen.DEFAULT_STYLE,
    "lock_time": True,       # False shows only the date
    "lock_font": "",         # "" uses the default font
    "lock_time_font": "",    # "" uses the same font as the date
    "lock_scale": 100,       # percent
    "lock_x": 50,            # percent, 0 is the left edge
    "lock_y": 50,            # percent, 0 is the top edge
    "lock_blur": 70,         # percent, behind the glass
    "lock_bg_blur": 0,       # percent, the whole picture
    "lock_colors": {},       # {style: {role: "#rrggbb"}}; replaced, never modified
    "lock_image": "",        # "" uses the user's lock screen picture
}

CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")


def resource_path(name):
    """Path of a bundled file, both from source and from a PyInstaller build."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load_bundled_fonts():
    """Register the fonts shipped in the fonts folder; no system install needed."""
    folder = resource_path("fonts")
    if not os.path.isdir(folder):
        return
    for name in os.listdir(folder):
        if name.lower().endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(folder, name))


def app_version():
    """Version written by the release build; "dev" when run from source."""
    try:
        with open(resource_path("version.txt"), encoding="utf-8-sig") as f:
            return f.read().strip()
    except OSError:
        return "dev"


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


COMMON_ZONES = [
    ("تهران", "Asia/Tehran"),
    ("UTC", "UTC"),
    ("برلین", "Europe/Berlin"),
]

# --- Windows integration ------------------------------------------------------
if IS_WIN:
    from ctypes import wintypes
    import winreg

    user32 = ctypes.windll.user32
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND,
                                     wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.UINT]
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE

    HWND_TOPMOST = wintypes.HWND(-1)
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SWP_NOZORDER = 0x0004
    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

    def win_rect(hwnd):
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def win_class(hwnd):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def screen_size_px():
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)

    def taskbar_band(dpr):
        """Return (top, height) of the bottom taskbar in physical pixels.

        Derived from the work area because Shell_TrayWnd can report a height
        larger than the visible taskbar on Windows 11.
        """
        sh = user32.GetSystemMetrics(1)
        wa = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(wa), 0)  # SPI_GETWORKAREA
        h = sh - wa.bottom
        if not (16 * dpr <= h <= 200 * dpr):      # auto-hidden or implausible value
            h = int(round(48 * dpr))              # Windows 11 default height
        return sh - h, h

    # Shell windows that may span the screen while the taskbar stays visible:
    # the desktop, Start, search, notification center, Task View and Alt+Tab.
    SHELL_CLASSES = frozenset((
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame", "ForegroundStaging"))

    def fullscreen_app_active():
        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        if win_class(fg) in SHELL_CLASSES:
            return False
        l, t, r, b = win_rect(fg)
        sw, sh = screen_size_px()
        return l <= 0 and t <= 0 and r >= sw and b >= sh

    WinEventProc = ctypes.WINFUNCTYPE(
        None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
        wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
    user32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD,
                                       wintypes.HMODULE, WinEventProc,
                                       wintypes.DWORD, wintypes.DWORD,
                                       wintypes.DWORD]
    user32.SetWinEventHook.restype = wintypes.HANDLE

    def watch_foreground(callback):
        """Call callback() on this thread whenever another window is activated."""
        proc = WinEventProc(lambda *_: callback())
        watch_foreground._proc = proc  # keep the callback alive
        # EVENT_SYSTEM_FOREGROUND, WINEVENT_OUTOFCONTEXT
        user32.SetWinEventHook(3, 3, None, proc, 0, 0, 0)

    kernel32.GetLocalTime.argtypes = [ctypes.c_void_p]
    kernel32.GetLocalTime.restype = None

    def system_now():
        """The Windows clock; follows time zone changes made while running."""
        st = (wintypes.WORD * 8)()     # SYSTEMTIME
        kernel32.GetLocalTime(st)
        year, month, _, day, hour, minute, second, ms = st
        return datetime(year, month, day, hour, minute, second, ms * 1000)

    def system_uses_light_theme():
        try:
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
        except Exception:
            return False

    def autostart_command():
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pyw):
            exe = pyw
        return f'"{exe}" "{os.path.abspath(__file__)}"'

    def is_autostart():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, APP_NAME)
                return True
        except OSError:
            return False

    def set_autostart(enable):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass

    def already_running():
        h = kernel32.CreateMutexW(None, False, "Local\\" + APP_NAME + "_Mutex")
        already_running._h = h  # keep the handle alive
        return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS

    # Notification center (Win+N)
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD,
                                   ctypes.c_size_t]
    user32.keybd_event.restype = None
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT

    VK_LWIN, VK_N, KEYEVENTF_KEYUP = 0x5B, 0x4E, 0x0002
    FLYOUT_CLASS = "Windows.UI.Core.CoreWindow"
    FLYOUT_TOGGLE_ID = "ExpandCollapseButton"   # chevron beside the flyout's date
    # Logical pixels from the chevron to the bottom of the work area: about 150
    # when the month view is collapsed, over 400 when it is expanded.
    FLYOUT_COLLAPSED_MAX = 280

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    class BstrVariant(ctypes.Structure):
        """VARIANT holding a string; 24 bytes on 64-bit Windows."""
        _fields_ = [("vt", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
                    ("bstr", ctypes.c_void_p), ("unused", ctypes.c_void_p)]

    def com_call(obj, index, *args):
        """Call a COM method by vtable index; args are (type, value) pairs."""
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, *(t for t, _ in args))
        proto(index, "com_call")(obj, *(v for _, v in args))   # OSError on failure

    def com_get(obj, index, *args):
        """Like com_call, for methods whose last parameter returns an interface."""
        out = ctypes.c_void_p()
        com_call(obj, index, *args, (ctypes.c_void_p, ctypes.addressof(out)))
        return out

    def com_release(*objects):
        for obj in objects:
            if obj:
                ctypes.WINFUNCTYPE(ctypes.c_ulong)(2, "Release")(obj)

    def toggle_extent(button, hwnd):
        """Logical pixels from the chevron's middle to the work area's bottom."""
        r = wintypes.RECT()
        com_call(button, 43, (ctypes.c_void_p, ctypes.addressof(r)))  # BoundingRectangle
        if r.bottom <= r.top:                # not laid out yet
            return None
        info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
        user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
        scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
        return (info.rcWork.bottom - (r.top + r.bottom) / 2) / scale

    def collapse_flyout_calendar(timeout=3.0):
        """Collapse the month view of the notification center once it is open.

        Windows has no setting for this, so the flyout's own chevron is pressed
        through UI Automation. Windows then remembers the collapsed state.
        """
        ole32, oleaut32 = ctypes.OleDLL("ole32"), ctypes.WinDLL("oleaut32")
        ole32.CoUninitialize.restype = None
        oleaut32.SysAllocString.argtypes = [wintypes.LPCWSTR]
        oleaut32.SysAllocString.restype = ctypes.c_void_p
        oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
        oleaut32.SysFreeString.restype = None
        clsid, iid = (ctypes.c_byte * 16)(), (ctypes.c_byte * 16)()
        ole32.CLSIDFromString("{FF48DBA4-60EF-4201-AA87-54103EEF594E}", clsid)
        ole32.CLSIDFromString("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}", iid)

        ole32.CoInitializeEx(None, 0)
        uia, condition = ctypes.c_void_p(), None
        name = oleaut32.SysAllocString(FLYOUT_TOGGLE_ID)
        try:
            ole32.CoCreateInstance(clsid, None, 1, iid, ctypes.byref(uia))
            condition = com_get(uia, 23, (ctypes.c_int, 30011),     # AutomationId ==
                                (BstrVariant, BstrVariant(vt=8, bstr=name)))
            deadline, previous = time.monotonic() + timeout, None
            while time.monotonic() < deadline:
                time.sleep(0.1)
                hwnd = user32.GetForegroundWindow()
                if not hwnd or win_class(hwnd) != FLYOUT_CLASS:
                    continue
                window = button = pattern = None
                try:
                    window = com_get(uia, 6, (wintypes.HWND, hwnd))  # ElementFromHandle
                    button = com_get(window, 5, (ctypes.c_int, 4),   # FindFirst descendant
                                     (ctypes.c_void_p, condition))
                    extent = toggle_extent(button, hwnd) if button else None
                    if extent is None or extent != previous:         # still animating
                        previous = extent
                        continue
                    if extent > FLYOUT_COLLAPSED_MAX:
                        pattern = com_get(button, 16, (ctypes.c_int, 10000))
                        if pattern:
                            com_call(pattern, 3)                     # Invoke
                    return
                except OSError:
                    previous = None              # the flyout changed meanwhile; retry
                finally:
                    com_release(pattern, button, window)
        finally:
            com_release(condition, uia)
            oleaut32.SysFreeString(name)
            ole32.CoUninitialize()

    def _collapse_quietly():
        try:
            collapse_flyout_calendar()
        except OSError:
            pass          # the notification center is open; only its size differs

    def open_notification_center():
        for key, flags in ((VK_LWIN, 0), (VK_N, 0), (VK_N, KEYEVENTF_KEYUP),
                           (VK_LWIN, KEYEVENTF_KEYUP)):
            user32.keybd_event(key, 0, flags, 0)
        # Off the UI thread, so a slow shell cannot freeze the clock.
        threading.Thread(target=_collapse_quietly, daemon=True).start()
else:
    def system_uses_light_theme(): return False
    def is_autostart(): return False
    def set_autostart(enable): pass
    def already_running(): return False
    def fullscreen_app_active(): return False
    def open_notification_center(): pass
    def watch_foreground(callback): pass
    def system_now(): return datetime.now()


_theme_cache = [0.0, False]


def is_light_theme():
    """Cached theme lookup; reads the registry at most every 5 seconds."""
    now = time.monotonic()
    if now - _theme_cache[0] > 5:
        _theme_cache[0], _theme_cache[1] = now, system_uses_light_theme()
    return _theme_cache[1]


# --- Lock screen preview ------------------------------------------------------
class LockPreview(QWidget):
    """Live picture of the lock screen; the text can be dragged with the mouse."""
    DRAG_WIDTH = 1280       # a smaller picture keeps dragging and browsing smooth

    def __init__(self, dialog, parent=None):
        super().__init__(parent)
        self.dialog = dialog
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMouseTracking(True)
        self.setToolTip("نوشته را با ماوس بکشید")
        self._bases = {}               # size: (key, background)
        self._image = None
        self._grab = None              # mouse position and block place at the start
        self._redraw = QTimer(self)    # joins many changes into one redraw
        self._redraw.setSingleShot(True)
        self._redraw.timeout.connect(self._render)

    def refresh(self):
        self._redraw.start(0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.refresh()

    def _background(self, size):
        cfg = self.dialog.clock.cfg
        key = cfg["lock_image"] or self.dialog.clock.lock.original
        try:
            key = (key, os.path.getmtime(key))
        except OSError:                # no picture saved yet
            key = (key, 0)
        if self._bases.get(size, (None,))[0] != key:
            self._bases[size] = (key, lockscreen.cover(QImage(key[0]), *size))
        return self._bases[size][1]

    def _render(self):
        ratio = self.devicePixelRatioF()
        w, h = self.width() * ratio, self.height() * ratio
        busy = self._grab or self.dialog._browsed
        if busy and w > self.DRAG_WIDTH:
            w, h = self.DRAG_WIDTH, h * self.DRAG_WIDTH / w
        cfg = self.dialog.clock.cfg
        self._image = lockscreen.render(self._background((round(w), round(h))),
                                        cfg, *lock_texts(cfg))
        self.update()

    def paintEvent(self, _):
        if self._image is not None:
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(self.rect(), self._image)

    def _layout(self):
        cfg = self.dialog.clock.cfg
        return lockscreen.layout(self.width(), self.height(), cfg, *lock_texts(cfg))[1:]

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._layout()[0].contains(e.position()):
            cfg = self.dialog.clock.cfg
            self._grab = (e.position(), cfg["lock_x"], cfg["lock_y"])
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        rect, free_w, free_h = self._layout()
        if self._grab is None:
            inside = rect.contains(e.position())
            self.setCursor(Qt.OpenHandCursor if inside else Qt.ArrowCursor)
            return
        start, x, y = self._grab
        moved = e.position() - start
        self.dialog.move_block(*(
            self._snap(v + 100 * d / free) if free else v
            for v, d, free in ((x, moved.x(), free_w), (y, moved.y(), free_h))))

    @staticmethod
    def _snap(v):
        """Stick to the edges and the middle when close to them."""
        return next((s for s in (0, 50, 100) if abs(v - s) < 1.5), v)

    def mouseReleaseEvent(self, e):
        if self._grab is not None and e.button() == Qt.LeftButton:
            self._grab = None
            self.setCursor(Qt.OpenHandCursor)
            self.refresh()             # once more in full detail


class LiveCombo(QComboBox):
    """Combo box that reports the item under the cursor while its list is open."""
    browsing = Signal(object)          # data of the highlighted item
    browsed = Signal()                 # the list was closed, with or without a choice

    def __init__(self):
        super().__init__()
        self._open = False
        self.highlighted.connect(self._on_highlighted)
        self.view().installEventFilter(self)
        self.view().viewport().installEventFilter(self)

    def _on_highlighted(self, i):
        if self._open:
            self.browsing.emit(self.itemData(i))

    def showPopup(self):
        self._open = True
        super().showPopup()

    def eventFilter(self, watched, e):
        # Hide also covers a click elsewhere, which does not call hidePopup().
        if e.type() == QEvent.Hide and watched is self.view() and self._open:
            self._open = False
            self.browsed.emit()
        elif e.type() == QEvent.Wheel and self._open:
            # The list moves under a resting cursor.
            QTimer.singleShot(0, self._highlight_under_cursor)
        return super().eventFilter(watched, e)

    def _highlight_under_cursor(self):
        view = self.view()
        index = view.indexAt(view.viewport().mapFromGlobal(QCursor.pos()))
        if self._open and index.isValid() and index != view.currentIndex():
            view.setCurrentIndex(index)
            self._on_highlighted(index.row())


class LockEditor(QDialog):
    """The lock screen in full size, with the settings in a panel on top."""
    STEPS = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
             Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}

    def __init__(self, dialog, controls):
        super().__init__(dialog)
        self.dialog = dialog
        self.preview = LockPreview(dialog, self)
        self.panel = QFrame(self)
        self.panel.setAutoFillBackground(True)
        self.panel.setFrameShape(QFrame.StyledPanel)
        root = QVBoxLayout(self.panel)
        hint = QLabel("نوشته را با ماوس بکشید یا با کلیدهای جهت جابه‌جا کنید.\n"
                      "H: پنهان یا نمایش پنل    Esc: بازگشت")
        hint.setWordWrap(True)
        root.addWidget(hint)
        root.addWidget(controls)
        controls.show()
        row = QHBoxLayout()
        side = QPushButton("پنل به طرف دیگر")
        hide = QPushButton("پنهان کردن پنل")
        back = QPushButton("بازگشت")
        side.clicked.connect(self._other_side)
        hide.clicked.connect(self._toggle_panel)
        back.clicked.connect(self.close)
        for b in (side, hide, back):
            b.setAutoDefault(False)
            row.addWidget(b)
        root.addLayout(row)
        self.on_left = True
        self.setFocusPolicy(Qt.StrongFocus)
        # The lock screen picture is made for the primary screen.
        self.setGeometry(QGuiApplication.primaryScreen().geometry())
        self.setWindowState(Qt.WindowFullScreen)
        self.preview.refresh()
        self.setFocus()

    def _place(self):
        self.preview.setGeometry(self.rect())
        size = self.panel.sizeHint().boundedTo(self.size())
        x = 24 if self.on_left else self.width() - size.width() - 24
        self.panel.setGeometry(max(0, x), max(0, (self.height() - size.height()) // 2),
                               size.width(), size.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()

    def _other_side(self):
        self.on_left = not self.on_left
        self._place()

    def _toggle_panel(self):
        self.panel.setVisible(self.panel.isHidden())
        self.setFocus()

    def mousePressEvent(self, e):
        self.setFocus()                # give the keys back to the editor

    def keyPressEvent(self, e):
        cfg = self.dialog.clock.cfg
        if e.key() in self.STEPS:
            step = 5 if e.modifiers() & Qt.ShiftModifier else 0.5
            dx, dy = self.STEPS[e.key()]
            self.dialog.move_block(cfg["lock_x"] + dx * step, cfg["lock_y"] + dy * step)
        elif e.nativeVirtualKey() == 0x48 or e.key() == Qt.Key_H:   # any keyboard layout
            self._toggle_panel()
        else:
            super().keyPressEvent(e)


# --- Settings dialog ----------------------------------------------------------
class SettingsDialog(QDialog):
    PREVIEW = (400, 225)
    def __init__(self, clock):
        super().__init__(None)
        self.clock = clock
        self._syncing = False
        self._placed = False
        self._browsed = None          # (key, value) before browsing an open list
        self.pending = {}             # previewed but not yet saved
        self.saved = dict(clock.cfg)  # restored on cancel
        self.setWindowTitle("تنظیمات ساعت شمسی")
        self.setMinimumWidth(820)    # preview and controls side by side
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        page = QWidget()
        root = QVBoxLayout(page)
        self._add_tab(page, "ساعت")

        g = QGroupBox("منطقه زمانی")
        gl = QVBoxLayout(g)
        self.tz = QComboBox()
        self.tz.setEditable(True)
        self.tz.setInsertPolicy(QComboBox.NoInsert)
        self.tz.setLayoutDirection(Qt.LeftToRight)
        common = [z for _, z in COMMON_ZONES]
        rest = sorted(z for z in available_timezones()
                      if ("/" in z or z == "UTC") and z not in common)
        self.tz.addItems(common + rest)
        comp = self.tz.completer()
        comp.setFilterMode(Qt.MatchContains)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        self.tz.activated.connect(lambda i: self.apply("tz", self.tz.itemText(i)))
        gl.addWidget(self.tz)
        root.addWidget(g)

        g = QGroupBox("جایگاه روی نوار وظیفه")
        gl = QVBoxLayout(g)
        self.radios = {}
        self._radios(gl, "mode", [("کنار ساعت ویندوز", "beside"),
                                  ("روی ساعت ویندوز (پوشاندن)", "overlay")])
        form = QFormLayout()
        self.offset = self._spin(-2000, 2000, "offset")
        self.width_ = self._spin(40, 400, "cover_width")
        self.trim = self._spin(0, 12, "trim_top")
        form.addRow("جابه‌جایی افقی (مثبت = به چپ):", self.offset)
        form.addRow("حداقل عرض:", self.width_)
        form.addRow("کم‌کردن ارتفاع از بالا:", self.trim)
        gl.addLayout(form)
        root.addWidget(g)

        g = QGroupBox("ظاهر")
        gl = QVBoxLayout(g)
        row = QHBoxLayout()
        row.addWidget(QLabel("چینش متن:"))
        self._radios(row, "align", [("راست‌چین", "right"), ("وسط‌چین", "center"),
                                    ("چپ‌چین", "left")])
        gl.addLayout(row)

        zoom = QHBoxLayout()
        zoom.addWidget(QLabel("بزرگنمایی:"))
        box = QWidget()
        box.setLayoutDirection(Qt.LeftToRight)
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        self.minus = QPushButton("−")
        self.plus = QPushButton("+")
        for b_ in (self.minus, self.plus):
            b_.setFixedWidth(32)
            b_.setAutoRepeat(True)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(MIN_FONT, MAX_FONT)
        self.fs_spin = QSpinBox()
        self.fs_spin.setRange(MIN_FONT, MAX_FONT)
        self.fs_spin.setSuffix(" px")
        self.fs_spin.setLayoutDirection(Qt.LeftToRight)
        self.fs_spin.setMinimumWidth(100)
        bl.addWidget(self.minus)
        bl.addWidget(self.slider, 1)
        bl.addWidget(self.plus)
        bl.addWidget(self.fs_spin)
        zoom.addWidget(box, 1)
        gl.addLayout(zoom)
        self.slider.valueChanged.connect(self._on_font)
        self.fs_spin.valueChanged.connect(self._on_font)
        self.minus.clicked.connect(lambda: self.fs_spin.stepBy(-1))
        self.plus.clicked.connect(lambda: self.fs_spin.stepBy(1))

        row = QHBoxLayout()
        row.addWidget(QLabel("قالب تاریخ:"))
        self._radios(row, "date_style", [("عددی", "short"), ("متنی", "long")])
        gl.addLayout(row)

        self.checks = {}
        for text, key in (("نمایش ثانیه", "seconds"), ("ساعت ۲۴ ساعته", "hour24"),
                          ("ارقام فارسی", "persian_digits")):
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: self.apply(k, on))
            self.checks[key] = cb
            gl.addWidget(cb)
        root.addWidget(g)

        root.addStretch(1)

        page = QWidget()
        form = QFormLayout(page)
        self._add_tab(page, "تقویم")
        self.cal_font = QComboBox()
        self.cal_font.addItem("پیش‌فرض", "")
        for family in QFontDatabase.families():
            self.cal_font.addItem(family, family)
        self.cal_font.activated.connect(
            lambda i: self.apply("cal_font", self.cal_font.itemData(i)))
        self.cal_size = QSpinBox()
        self.cal_size.setRange(8, 24)
        self.cal_size.setSuffix(" pt")
        self.cal_size.setLayoutDirection(Qt.LeftToRight)
        self.cal_size.setMinimumWidth(100)
        self.cal_size.valueChanged.connect(lambda v: self.apply("cal_font_size", v))
        form.addRow("فونت متن:", self.cal_font)
        form.addRow("اندازه فونت:", self.cal_size)
        self.tabs.addTab(self._lock_page(), "صفحه لاک")

        self.auto = QCheckBox("اجرا همراه ویندوز")
        self.auto.toggled.connect(self._on_auto)
        self.auto.setVisible(IS_WIN)
        outer.addWidget(self.auto)

        btns = QHBoxLayout()
        reset = QPushButton("بازنشانی همه")
        self.apply_btn = QPushButton("اعمال")
        ok = QPushButton("تایید")
        close = QPushButton("بستن")
        reset.clicked.connect(self._reset)
        self.apply_btn.clicked.connect(self.commit)
        ok.clicked.connect(self._ok)
        close.clicked.connect(self.close)
        ok.setDefault(True)
        btns.addWidget(reset)
        btns.addStretch(1)
        btns.addWidget(ok)
        btns.addWidget(self.apply_btn)
        btns.addWidget(close)
        outer.addLayout(btns)
        self.sync()

    def _lock_page(self):
        page = QWidget()
        self.lock_page = QHBoxLayout(page)
        self.lock_page.setSpacing(16)
        root = QVBoxLayout()
        self.lock_page.addLayout(root)
        self.lock_on = QCheckBox("نمایش تاریخ و ساعت شمسی روی صفحه لاک ویندوز")
        self.lock_on.toggled.connect(lambda on: self.apply("lock_enabled", on))
        root.addWidget(self.lock_on)
        self.preview = LockPreview(self)
        self.preview.setFixedSize(*self.PREVIEW)
        root.addWidget(self.preview)
        full = QPushButton("تنظیم تمام‌صفحه")
        full.clicked.connect(self._open_full_screen)
        root.addWidget(full)
        self.full_screen = None
        self.lock_status = QLabel()
        self.lock_status.setWordWrap(True)
        self.clock.lock.status.connect(self._show_status)
        root.addWidget(self.lock_status)
        root.addStretch(1)
        # Moved into the full screen editor while that is open.
        self.lock_controls = self._lock_controls()
        self.lock_page.insertWidget(1, self.lock_controls, 1)
        return page

    def _add_tab(self, page, title):
        """Add a page that keeps its width in the middle of the wide dialog."""
        page.setMaximumWidth(480)
        tab = QWidget()
        row = QHBoxLayout(tab)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(page)
        self.tabs.addTab(tab, title)

    def _lock_controls(self):
        box = QWidget()
        form = QFormLayout(box)
        form.setContentsMargins(0, 0, 0, 0)
        self.lock_style = self._live_combo("lock_style")
        for key, (name, *_) in lockscreen.STYLES.items():
            self.lock_style.addItem(name, key)
        form.addRow("استایل:", self.lock_style)

        self.lock_fonts = {}
        for key, label, default in (
                ("lock_time_font", "فونت ساعت:", "همان فونت تاریخ"),
                ("lock_font", "فونت تاریخ:", "پیش‌فرض (وزیر)")):
            combo = self._live_combo(key)
            combo.addItem(default, "")
            for family in QFontDatabase.families():
                combo.addItem(family, family)
            combo.setMinimumWidth(120)
            self.lock_fonts[key] = combo
            form.addRow(label, combo)

        self.lock_sliders = {}
        for key, label, low, high in (("lock_scale", "اندازه:", 50, 200),
                                      ("lock_blur", "بلر شیشه:", 0, 100),
                                      ("lock_bg_blur", "بلر پس‌زمینه:", 0, 100)):
            form.addRow(label, self._slider(key, low, high))

        # Position: nine directions beside the two sliders. Physical left and
        # right, hence left-to-right although the dialog is right-to-left.
        place = QWidget()
        place.setLayoutDirection(Qt.LeftToRight)
        row = QHBoxLayout(place)
        row.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.place_buttons = {}
        for i, arrow in enumerate("↖↑↗←•→↙↓↘"):
            x, y = i % 3 * 50, i // 3 * 50
            b = QPushButton(arrow)
            b.setCheckable(True)
            b.setFixedSize(32, 24)
            b.clicked.connect(lambda _=False, x=x, y=y: self.move_block(x, y))
            self.place_buttons[x, y] = b
            grid.addWidget(b, i // 3, i % 3)
        row.addLayout(grid)
        axes = QVBoxLayout()
        axes.addWidget(self._slider("lock_x", 0, 100, "↔"))
        axes.addWidget(self._slider("lock_y", 0, 100, "↕"))
        row.addLayout(axes, 1)
        form.addRow("موقعیت:", place)

        # One button per color; only those the chosen style uses are visible.
        grid = QGridLayout()
        self.color_buttons = []
        for i in range(max(len(s[2]) for s in lockscreen.STYLES.values())):
            b = QPushButton()
            b.clicked.connect(lambda _=False, i=i: self._pick_color(i))
            self.color_buttons.append(b)
            grid.addWidget(b, i // 3, i % 3)
        self.color_reset = QPushButton("رنگ‌های پیش‌فرض")
        self.color_reset.clicked.connect(lambda: self._set_colors({}))
        grid.addWidget(self.color_reset, 1, 2)
        form.addRow("رنگ‌ها:", grid)

        row = QHBoxLayout()
        self.lock_image = QLabel()
        choose = QPushButton("انتخاب…")
        self.image_reset = QPushButton("عکس خود ویندوز")
        choose.clicked.connect(self._pick_image)
        self.image_reset.clicked.connect(lambda: self.apply("lock_image", ""))
        row.addWidget(self.lock_image, 1)
        row.addWidget(choose)
        row.addWidget(self.image_reset)
        form.addRow("پس‌زمینه:", row)

        self.lock_time = QCheckBox("نمایش ساعت (خاموش = فقط تاریخ)")
        self.lock_time.toggled.connect(lambda on: self.apply("lock_time", on))
        form.addRow(self.lock_time)
        return box

    def _live_combo(self, key):
        """Combo box that already shows an item while the open list is browsed."""
        combo = LiveCombo()
        combo.browsing.connect(lambda value: self._browse(key, value))
        combo.browsed.connect(self._end_browse)
        combo.activated.connect(lambda i: self.apply(key, combo.itemData(i)))
        return combo

    def _browse(self, key, value):
        """Show a value without choosing it."""
        if self._browsed is None:
            self._browsed = (key, self.clock.cfg[key])
        self.clock.cfg[key] = value
        self._update_lock_page()

    def _end_browse(self):
        """Back to the value before; a choice made in the list is applied next."""
        if self._browsed is not None:
            key, value = self._browsed
            self._browsed = None
            self.clock.cfg[key] = value
            self._update_lock_page()

    def _slider(self, key, low, high, icon=""):
        """Slider with its value beside it, for a lock screen percentage."""
        box = QWidget()
        box.setLayoutDirection(Qt.LeftToRight)
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        if icon:
            row.addWidget(QLabel(icon))
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        value = QLabel(f"{low} %")
        value.setFixedWidth(44)
        slider.valueChanged.connect(lambda v: value.setText(f"{v} %"))
        slider.valueChanged.connect(lambda v: self.apply(key, v))
        row.addWidget(slider, 1)
        row.addWidget(value)
        self.lock_sliders[key] = slider
        return box

    def move_block(self, x, y):
        """Place the text; x and y are percentages of the free space."""
        x, y = (max(0, min(100, round(v, 1))) for v in (x, y))
        self._syncing = True               # both at once, with one redraw
        self.lock_sliders["lock_x"].setValue(round(x))
        self.lock_sliders["lock_y"].setValue(round(y))
        self._syncing = False
        self.pending["lock_x"] = self.clock.cfg["lock_x"] = x
        self.apply("lock_y", y)

    def _open_full_screen(self):
        self.full_screen = LockEditor(self, self.lock_controls)
        self.full_screen.exec()
        # Take the controls back first; the editor would delete them with itself.
        self.lock_page.insertWidget(1, self.lock_controls, 1)
        self.lock_controls.show()
        self.full_screen.deleteLater()
        self.full_screen = None
        self._update_lock_page()

    def _show_status(self, message):
        self.lock_status.setText("وضعیت: " + (message or "غیرفعال"))

    def _window(self):
        """Parent for further dialogs, so they open above the full screen editor."""
        return self.full_screen or self

    def _pick_color(self, i):
        cfg = self.clock.cfg
        role, (name, _) = list(lockscreen.style_roles(cfg).items())[i]
        color = QColorDialog.getColor(lockscreen.style_colors(cfg)[role], self._window(),
                                      f"رنگ {name}")
        if color.isValid():
            own = cfg["lock_colors"].get(lockscreen.style_key(cfg), {})
            self._set_colors({**own, role: color.name()})

    def _set_colors(self, colors):
        """Replace the chosen colors of the current style."""
        everything = dict(self.clock.cfg["lock_colors"])
        everything.pop(lockscreen.style_key(self.clock.cfg), None)
        if colors:
            everything[lockscreen.style_key(self.clock.cfg)] = colors
        self.apply("lock_colors", everything)

    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self._window(), "عکس پس‌زمینه صفحه لاک", "", "Images (*.jpg *.jpeg *.png *.bmp)")
        if path:
            self.apply("lock_image", os.path.normpath(path))

    def _update_lock_page(self):
        """Refresh the preview and everything that depends on the style."""
        cfg = self.clock.cfg
        colors = lockscreen.style_colors(cfg)
        roles = list(lockscreen.style_roles(cfg).items())
        for i, b in enumerate(self.color_buttons):
            b.setVisible(i < len(roles))
            if i < len(roles):
                role, (name, _) = roles[i]
                swatch = QPixmap(16, 16)
                swatch.fill(colors[role])
                b.setIcon(QIcon(swatch))
                b.setText(name)
        self.color_reset.setEnabled(lockscreen.style_key(cfg) in cfg["lock_colors"])
        self.lock_image.setText(os.path.basename(cfg["lock_image"]) or "عکس خود ویندوز")
        self.image_reset.setEnabled(bool(cfg["lock_image"]))

        glass = "panel" in colors          # only glass styles have it
        self.lock_sliders["lock_blur"].setEnabled(glass)
        self.lock_fonts["lock_time_font"].setEnabled("time" in colors)
        for place, b in self.place_buttons.items():
            b.setChecked(place == (cfg["lock_x"], cfg["lock_y"]))
        (self.full_screen.preview if self.full_screen else self.preview).refresh()

    def _radios(self, layout, key, options):
        group = QButtonGroup(self)
        self.radios[key] = {}
        for text, val in options:
            rb = QRadioButton(text)
            group.addButton(rb)
            layout.addWidget(rb)
            rb.toggled.connect(lambda on, v=val: on and self.apply(key, v))
            self.radios[key][val] = rb

    def _spin(self, lo, hi, key):
        sp = QSpinBox()
        sp.setRange(lo, hi)
        sp.setSuffix(" px")
        sp.setLayoutDirection(Qt.LeftToRight)
        sp.setMinimumWidth(100)
        sp.valueChanged.connect(lambda v: self.apply(key, v))
        return sp

    # Live preview, save and cancel
    def apply(self, key, value):
        """Preview a change immediately; it is saved only by Apply or OK."""
        if self._syncing:
            return
        self.pending[key] = value
        self.apply_btn.setEnabled(True)
        if key != "autostart":        # the registry is only written on save
            self.clock.cfg[key] = value
            if not key.startswith("lock_"):
                self.clock.refresh()
            self._update_lock_page()

    def _on_font(self, v):
        if self._syncing:
            return
        self._syncing = True
        self.slider.setValue(v)
        self.fs_spin.setValue(v)
        self._syncing = False
        self.apply("font_size", v)

    def _on_auto(self, on):
        self.apply("autostart", on)

    def commit(self):
        changes, self.pending = self.pending, {}
        self.apply_btn.setEnabled(False)
        autostart = changes.get("autostart")
        if autostart is not None and IS_WIN:
            set_autostart(autostart)
        save_config(self.clock.cfg)
        self.saved = dict(self.clock.cfg)
        if changes:
            self.clock.lock.configure(self.saved)

    def _ok(self):
        self.commit()
        self.close()

    def done(self, result):
        """Closing without OK reverts unsaved changes."""
        if self.pending:
            self.pending = {}
            self.clock.cfg.update(self.saved)
            self.clock.refresh()
        super().done(result)

    def _reset(self):
        self._show_values(DEFAULTS)
        self.pending.update(DEFAULTS)
        self.apply_btn.setEnabled(True)
        self.clock.cfg.update(DEFAULTS)
        self.clock.refresh()
        self._update_lock_page()

    def sync(self):
        """Load the saved settings into the widgets."""
        self.pending = {}
        self.saved = dict(self.clock.cfg)
        self._show_values(self.clock.cfg)
        self._syncing = True
        self.auto.setChecked(is_autostart())
        self._syncing = False
        self._update_lock_page()
        self._show_status(self.clock.lock.message)
        self.apply_btn.setEnabled(False)

    def _show_values(self, c):
        self._syncing = True
        if self.tz.findText(c["tz"]) < 0:
            self.tz.insertItem(0, c["tz"])
        self.tz.setCurrentText(c["tz"])
        for key, d in self.radios.items():
            if c[key] in d:
                d[c[key]].setChecked(True)
        self.offset.setValue(int(c["offset"]))
        self.width_.setValue(int(c["cover_width"]))
        self.trim.setValue(int(c["trim_top"]))
        self.slider.setValue(int(c["font_size"]))
        self.fs_spin.setValue(int(c["font_size"]))
        for key, cb in self.checks.items():
            cb.setChecked(bool(c[key]))
        self.cal_font.setCurrentIndex(max(0, self.cal_font.findData(c["cal_font"])))
        self.cal_size.setValue(int(c["cal_font_size"]))
        self.lock_on.setChecked(bool(c["lock_enabled"]))
        self.lock_time.setChecked(bool(c["lock_time"]))
        self.lock_style.setCurrentIndex(self.lock_style.findData(lockscreen.style_key(c)))
        for key, combo in self.lock_fonts.items():
            combo.setCurrentIndex(max(0, combo.findData(c[key])))
        for key, slider in self.lock_sliders.items():
            slider.setValue(round(c[key]))
        self._syncing = False

    def showEvent(self, e):
        super().showEvent(e)
        if not self._placed:           # center on screen, away from the taskbar
            self._placed = True
            avail = QGuiApplication.primaryScreen().availableGeometry()
            self.adjustSize()
            self.move(avail.center() - self.rect().center())


# --- Calendar popup -----------------------------------------------------------
class CalendarPopup(QWidget):
    WEEK_HEADER = ["ش", "ی", "د", "س", "چ", "پ", "ج"]   # Saturday to Friday
    YEAR_SPAN = 2                       # years offered before and after the current one

    def __init__(self, clock):
        super().__init__(None, Qt.Popup | Qt.FramelessWindowHint
                         | Qt.WindowStaysOnTopHint)
        self.clock = clock
        self.closed_at = 0.0
        self.year = self.month = 0
        self.selected = None
        self.setObjectName("calendar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setLayoutDirection(Qt.RightToLeft)   # Saturday on the right

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)

        self.info = QLabel()
        self.info.setObjectName("info")
        self.info.setAlignment(Qt.AlignCenter)
        root.addWidget(self.info)

        head = QHBoxLayout()
        prev_btn = QPushButton("▶")
        next_btn = QPushButton("◀")
        prev_btn.setToolTip("ماه قبل")
        next_btn.setToolTip("ماه بعد")
        prev_btn.clicked.connect(lambda: self.shift_month(-1))
        next_btn.clicked.connect(lambda: self.shift_month(1))
        self.month_box = QComboBox()
        self.year_box = QComboBox()
        for box in (self.month_box, self.year_box):
            box.setMaxVisibleItems(12)
            box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for m in range(1, 13):
            self.month_box.addItem("", m)
        self.month_box.activated.connect(
            lambda i: self.show_month(self.year, self.month_box.itemData(i)))
        self.year_box.activated.connect(
            lambda i: self.show_month(self.year_box.itemData(i), self.month))
        head.addWidget(prev_btn)
        head.addWidget(self.month_box, 1)
        head.addWidget(self.year_box)
        head.addWidget(next_btn)
        root.addLayout(head)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_info)

        grid = QGridLayout()
        grid.setSpacing(2)
        for col, name in enumerate(self.WEEK_HEADER):
            lb = QLabel(name)
            lb.setObjectName("weekFri" if col == 6 else "week")
            lb.setAlignment(Qt.AlignCenter)
            grid.addWidget(lb, 0, col)
        self.cells = []
        for i in range(42):                       # 6 weeks x 7 days
            b = QPushButton()
            b.setObjectName("day")
            b.clicked.connect(lambda _=False, i=i: self.select_cell(i))
            grid.addWidget(b, 1 + i // 7, i % 7)
            self.cells.append(b)
        root.addLayout(grid)

        today_btn = QPushButton("امروز")
        today_btn.setObjectName("todayBtn")
        today_btn.clicked.connect(self.go_today)
        root.addWidget(today_btn)

    def now(self):
        try:
            tz = ZoneInfo(self.clock.cfg["tz"])
        except Exception:
            tz = ZoneInfo("Asia/Tehran")
        return datetime.now(tz)

    def today(self):
        now = self.now()
        return gregorian_to_jalali(now.year, now.month, now.day)

    def num(self, value):
        text = str(value)
        return text.translate(FA_DIGITS) if self.clock.cfg["persian_digits"] else text

    def go_today(self):
        self.selected = self.today()
        self.year, self.month = self.selected[:2]
        # Rebuilt on every open so it follows the current year.
        current = self.year
        self.year_box.clear()
        for y in range(current - self.YEAR_SPAN, current + self.YEAR_SPAN + 1):
            self.year_box.addItem("", y)
        self.refresh()

    def show_month(self, year, month):
        """Show a month, keeping the selected day where possible."""
        if self.year_box.findData(year) < 0:      # outside the offered years
            return
        self.year, self.month = year, month
        day = min(self.selected[2], jalali_month_length(year, month))
        self.selected = (year, month, day)
        self.refresh()

    def shift_month(self, step):
        y, m = divmod(self.year * 12 + self.month - 1 + step, 12)
        self.show_month(y, m + 1)

    def first_column(self):
        """Column of the month's first day (Saturday is 0)."""
        first = date(*jalali_to_gregorian(self.year, self.month, 1))
        return (first.weekday() + 2) % 7

    def select_cell(self, i):
        self.selected = (self.year, self.month, i - self.first_column() + 1)
        self.refresh()

    def refresh(self):
        today = self.today()
        start = self.first_column()
        length = jalali_month_length(self.year, self.month)
        for i, name in enumerate(J_MONTHS):
            self.month_box.setItemText(i, f"\u200f{self.num(i + 1)} - {name}")
        for i in range(self.year_box.count()):
            self.year_box.setItemText(i, self.num(self.year_box.itemData(i)))
        self.month_box.setCurrentIndex(self.month - 1)
        self.year_box.setCurrentIndex(self.year_box.findData(self.year))
        for i, b in enumerate(self.cells):
            day = i - start + 1
            inside = 1 <= day <= length
            b.setEnabled(inside)
            b.setText(self.num(day) if inside else "")
            key = (self.year, self.month, day)
            b.setProperty("today", inside and key == today)
            b.setProperty("selected", inside and key == self.selected)
            b.setProperty("friday", i % 7 == 6)
            b.style().unpolish(b)
            b.style().polish(b)

        self.update_info()

    def clock_text(self, now):
        hour = now.hour if self.clock.cfg["hour24"] else now.hour % 12 or 12
        text = f"{hour:02d} : {now.minute:02d} : {now.second:02d}"
        if not self.clock.cfg["hour24"]:
            text += " ق.ظ" if now.hour < 12 else " ب.ظ"
        return text

    def update_info(self):
        """Jalali date with the chosen zone's time, Gregorian with Windows' own."""
        system = system_now()
        jy, jm, jd = self.selected
        if self.selected == self.today():
            g = system.date()      # may differ from the chosen zone's date
        else:
            g = date(*jalali_to_gregorian(jy, jm, jd))
        lines = (f"{jy:04d}/{jm:02d}/{jd:02d} - {self.clock_text(self.now())}",
                 f"{g.year:04d}/{g.month:02d}/{g.day:02d} - {self.clock_text(system)}")
        # Force left-to-right order, also with Persian digits.
        self.info.setText("\n".join(f"\u202d{self.num(x)}\u202c" for x in lines))

    def apply_theme(self):
        size = int(self.clock.cfg["cal_font_size"])
        family = self.clock.cfg["cal_font"]
        # The chosen font applies to text only, not to day numbers.
        text_font = f'font-family: "{family}";' if family else ""
        for b in self.cells:
            b.setFixedSize(round(36 * size / 10), round(32 * size / 10))
        if is_light_theme():
            bg, fg, hover, border = "#f3f3f3", "#000000", "#e0e0e0", "#c8c8c8"
            red = "#c62828"
        else:
            bg, fg, hover, border = "#2b2b2b", "#ffffff", "#3d3d3d", "#454545"
            red = "#ff7b72"
        self.setStyleSheet(f"""
            #calendar {{ background: {bg}; border: 1px solid {border}; }}
            QLabel, QPushButton {{ font-size: {size}pt; }}
            QLabel, QPushButton#todayBtn {{ {text_font} }}
            QLabel {{ color: {fg}; }}
            QLabel#info {{ font-weight: bold; }}
            QComboBox {{ color: {fg}; background: {bg}; border: 1px solid {border};
                         border-radius: 4px; padding: 3px 6px; font-size: {size}pt;
                         combobox-popup: 0; {text_font} }}
            QComboBox QAbstractItemView {{ color: {fg}; background: {bg};
                         selection-background-color: #1E88E5; selection-color: white; }}
            QLabel#weekFri {{ color: {red}; }}
            QPushButton {{ color: {fg}; background: transparent; border: 1px solid transparent;
                           border-radius: 4px; padding: 4px 8px; }}
            QPushButton#day {{ padding: 0; }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton[friday="true"] {{ color: {red}; }}
            QPushButton[selected="true"] {{ border-color: #1E88E5; }}
            QPushButton[today="true"] {{ background: #1E88E5; color: white; }}
        """)

    def open_at(self, anchor):
        """Show today's month just above the anchor point."""
        self.apply_theme()
        self.go_today()
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = max(area.left() + 8,
                min(anchor.x() - self.width() // 2, area.right() - self.width() - 8))
        y = max(area.top() + 8,
                min(anchor.y() - self.height() - 8, area.bottom() - self.height() - 8))
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(500)

    def hideEvent(self, e):
        self.timer.stop()
        self.closed_at = time.monotonic()
        super().hideEvent(e)


# --- Taskbar widget -----------------------------------------------------------
class ClockWidget(QWidget):
    PAD = 8
    HIDDEN_POLL_MS = 200           # check interval while waiting for the taskbar
    RAISE_DELAYS_MS = (0, 60, 250) # the shell may raise the taskbar a bit later

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.cfg = load_config()
        self.font_ = QFont()
        self.font_.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Tahoma"])
        self.font_.setWeight(QFont.Normal)
        self.font_.setHintingPreference(QFont.PreferFullHinting)
        self.time_txt = self.date_txt = ""
        self.logical_w = 100
        self._last_day = None
        self.settings = None
        self.tray = self.calendar = None
        self.lock = lockscreen.LockScreen(os.path.join(CONFIG_DIR, "lockscreen"), self)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._on_timer)
        self.tick(force=True)
        self._schedule()

    def finish_startup(self):
        """Create everything that is not needed to show the clock itself.

        Adding a tray icon can block for seconds while Windows is signing in,
        so it runs only after the clock is on screen.
        """
        self.calendar = CalendarPopup(self)
        self.tray = QSystemTrayIcon(self)
        self.tray_menu = QMenu()
        self.tray_menu.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.tray_menu.aboutToShow.connect(lambda: self.build_menu(self.tray_menu))
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.update_tray_icon()    # set the icon before showing the tray
        self.tray.show()
        watch_foreground(self._on_foreground)
        self.lock.configure(self.cfg)
        app = QApplication.instance()
        # Must run before Windows ends the session, hence the direct connection.
        app.commitDataRequest.connect(lambda _: self.lock.suspend(), Qt.DirectConnection)

    def _on_foreground(self):
        # Clicking the taskbar raises it over the clock; go back on top at once.
        for delay in self.RAISE_DELAYS_MS:
            QTimer.singleShot(delay, self.reposition)

    def _schedule(self):
        # wake just after each second boundary, or sooner while hidden
        delay = 1000 - datetime.now().microsecond // 1000 + 15
        if not self.isVisible():
            delay = min(delay, self.HIDDEN_POLL_MS)
        self.timer.start(delay)

    def _on_timer(self):
        self.tick()
        size = QGuiApplication.primaryScreen().size() * self.dpr()
        self.lock.poll(lock_texts, (size.width(), size.height()))
        self._schedule()

    def dpr(self):
        return QGuiApplication.primaryScreen().devicePixelRatio()

    def tick(self, force=False):
        self.font_.setPixelSize(int(self.cfg["font_size"]))
        t, d, tip = format_now(self.cfg)
        changed = force or (t, d) != (self.time_txt, self.date_txt)
        if changed:
            self.time_txt, self.date_txt = t, d
            self.setToolTip(tip)
            fm = QFontMetrics(self.font_)
            w = max(fm.horizontalAdvance(t), fm.horizontalAdvance(d)) + 2 * self.PAD
            w = max(w, int(self.cfg["cover_width"]))
            self.logical_w = w
            self.update()
            self.update_tray_icon()
        self.reposition()

    def update_tray_icon(self):
        if self.tray is None:      # still starting
            return
        now = datetime.now(ZoneInfo(self.cfg["tz"]))
        key = (now.year, now.month, now.day, self.cfg["persian_digits"], self.cfg["tz"])
        if key == self._last_day:
            return
        self._last_day = key
        jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
        txt = str(jd).translate(FA_DIGITS) if self.cfg["persian_digits"] else str(jd)
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#1E88E5"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(2, 2, 60, 60, 14, 14)
        f = QFont(self.font_)
        f.setPixelSize(38)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(QRect(0, 0, 64, 64), Qt.AlignCenter, txt)
        p.end()
        self.tray.setIcon(QIcon(pm))
        wd = J_WEEKDAYS[now.weekday()]
        self.tray.setToolTip(
            f"\u200f{wd}، {jd} {J_MONTHS[jm - 1]} {jy}".translate(FA_DIGITS))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setLayoutDirection(Qt.RightToLeft)
        p.setRenderHint(QPainter.TextAntialiasing)
        light = is_light_theme()
        if self.cfg["mode"] == "overlay":
            bg = QColor(243, 243, 243) if light else QColor(32, 32, 32)
        else:
            bg = QColor(0, 0, 0, 1)   # nearly transparent but still clickable
        p.fillRect(self.rect(), bg)
        p.setPen(QColor(0, 0, 0) if light else QColor(255, 255, 255))
        p.setFont(self.font_)
        lh = QFontMetrics(self.font_).height()
        top = (self.height() - 2 * lh) // 2
        amap = {"right": Qt.AlignRight, "center": Qt.AlignHCenter, "left": Qt.AlignLeft}
        # AlignAbsolute keeps left/right literal in a right-to-left painter.
        flags = amap.get(self.cfg["align"], Qt.AlignHCenter) | Qt.AlignAbsolute | Qt.AlignVCenter
        w = self.width() - 2 * self.PAD
        p.drawText(QRect(self.PAD, top, w, lh), flags, self.time_txt)
        p.drawText(QRect(self.PAD, top + lh, w, lh), flags, self.date_txt)

    def reposition(self):
        if not IS_WIN:
            self.resize(self.logical_w, 48)
            if not self.isVisible():
                self.show()
            return
        tray = user32.FindWindowW("Shell_TrayWnd", None)
        sw, sh = screen_size_px()
        if not tray:
            self.hide()
            return
        l, t, r, b = win_rect(tray)
        if t >= sh - 2 or fullscreen_app_active():   # auto-hidden or full screen
            self.hide()
            return
        dpr = self.dpr()
        notify = user32.FindWindowExW(tray, None, "TrayNotifyWnd", None)
        nl, nt, nr, nb = win_rect(notify) if notify else (0, 0, 0, 0)
        if (not notify) or (nr - nl) < 20 * dpr or nr > r + 2 or nl < l:
            nr, nl = r, r - int(260 * dpr)

        w = int(round(self.logical_w * dpr))
        t, h = taskbar_band(dpr)
        trim = max(0, min(int(self.cfg["trim_top"]), h // 2))
        t, h = t + trim, h - trim
        off = int(self.cfg["offset"] * dpr)
        if self.cfg["mode"] == "overlay":
            right = nr - off
        else:
            right = nl - int(4 * dpr) - off
        x = right - w
        if not self.isVisible():
            self.show()
        hwnd = int(self.winId())
        flags = SWP_NOACTIVATE | SWP_SHOWWINDOW
        if QApplication.activePopupWidget() is not None:
            flags |= SWP_NOZORDER      # do not cover an open menu
        user32.SetWindowPos(hwnd, HWND_TOPMOST, x, t, w, h, flags)

    def refresh(self):
        self._last_day = None
        self.tick(force=True)

    def set_cfg(self, key, value):
        """Change a setting from the menu and save it at once."""
        self.cfg[key] = value
        dialog = self.settings
        if dialog is not None and dialog.isVisible():
            # Do not persist the dialog's unsaved previews along with it.
            dialog.saved[key] = value
            dialog.pending.pop(key, None)
            dialog._show_values(self.cfg)
            dialog._update_lock_page()
            save_config(dialog.saved)
            self.lock.configure(dialog.saved)
        else:
            save_config(self.cfg)
            self.lock.configure(self.cfg)
        self.refresh()

    def build_menu(self, menu):
        menu.clear()
        tzm = menu.addMenu("منطقه زمانی")
        g = QActionGroup(tzm)
        zones = list(COMMON_ZONES)
        if self.cfg["tz"] not in [z for _, z in zones]:
            zones.insert(0, (self.cfg["tz"], self.cfg["tz"]))
        for label, z in zones:
            a = tzm.addAction(label)
            a.setCheckable(True)
            a.setChecked(self.cfg["tz"] == z)
            g.addAction(a)
            a.triggered.connect(lambda _=False, z=z: self.set_cfg("tz", z))
        tzm.addSeparator()
        tzm.addAction("سایر مناطق…", lambda: self.open_settings(focus_tz=True))
        menu.addAction("تقویم", lambda: self.calendar.open_at(QCursor.pos()))
        # Delayed so the closing menu does not take the focus back from the flyout.
        menu.addAction("اعلان‌های ویندوز",
                       lambda: QTimer.singleShot(150, open_notification_center))
        menu.addAction("تنظیمات…", self.open_settings)
        menu.addAction("درباره برنامه", self.show_about)
        menu.addSeparator()
        menu.addAction("خروج", self.quit)

    def toggle_calendar(self, anchor):
        if self.calendar is None:  # still starting
            return
        if self.calendar.isVisible():
            self.calendar.hide()
        elif time.monotonic() - self.calendar.closed_at > 0.3:
            # ignore the click that has just closed the popup
            self.calendar.open_at(anchor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            top = self.mapToGlobal(QPoint(self.width() // 2, 0))
            self.toggle_calendar(top)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:     # left click only
            self.toggle_calendar(QCursor.pos())

    def contextMenuEvent(self, e):
        if self.calendar is None:  # still starting
            return
        menu = QMenu(self)
        menu.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.build_menu(menu)
        # open above the taskbar so the clock stays visible
        h = menu.sizeHint().height()
        top = self.mapToGlobal(QPoint(0, 0)).y()
        menu.exec(QPoint(e.globalPos().x(), top - h - 4))

    def open_settings(self, focus_tz=False):
        if self.settings is None:
            self.settings = SettingsDialog(self)
        if not self.settings.isVisible():     # keep edits in progress
            self.settings.sync()
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()
        if focus_tz:
            self.settings.tz.setFocus()
            self.settings.tz.lineEdit().selectAll()

    def show_about(self):
        QMessageBox.about(
            None, "درباره برنامه",
            f"<b>ساعت و تقویم شمسی</b><br>نسخه: {app_version()}<br>"
            f"توسعه‌دهنده: {DEVELOPER}<br><br>"
            f'<a href="{REPO_URL}">مخزن پروژه در گیت‌هاب</a>')

    def quit(self):
        self.tray.hide()
        self.lock.suspend()
        QApplication.instance().quit()


def _log_exception(et, ev, tb):
    """Append uncaught errors to error.log, since there is no console."""
    try:
        import traceback
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(os.path.join(CONFIG_DIR, "error.log"), "a", encoding="utf-8") as f:
            f.write(datetime.now().isoformat() + "\n"
                    + "".join(traceback.format_exception(et, ev, tb)) + "\n")
    except Exception:
        pass


def main():
    sys.excepthook = _log_exception
    if already_running():
        return 0
    if IS_WIN:   # separate taskbar identity from python.exe
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)
    app.setLayoutDirection(Qt.RightToLeft)
    clock = ClockWidget()  # keep a reference
    clock.repaint()        # draw now, before the slower setup below

    def finish_startup():
        load_bundled_fonts()
        icon_file = resource_path("icon.ico")
        if os.path.exists(icon_file):
            app.setWindowIcon(QIcon(icon_file))
        ui_font = QFont()
        ui_font.setFamilies(UI_FONT_FAMILIES)
        ui_font.setPointSize(UI_FONT_SIZE_PT)
        app.setFont(ui_font)
        clock.finish_startup()

    QTimer.singleShot(0, finish_startup)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
