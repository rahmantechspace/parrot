"""Windows backend."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import sys
import time

from parrot.apps import AppContext
from parrot.backend.platform.base import CaretInfo, Platform

log = logging.getLogger(__name__)
user32 = ctypes.WinDLL("user32", use_last_error=True)


class _MONITORINFOEX(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD),
                ("szDevice", wt.WCHAR * 32)]


user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HMONITOR
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HMONITOR
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MONITORINFOEX)]


def _monitor_info(hmon) -> _MONITORINFOEX | None:
    mi = _MONITORINFOEX()
    mi.cbSize = ctypes.sizeof(_MONITORINFOEX)
    return mi if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)) else None


def to_logical(x: float, y: float) -> tuple[int, int]:
    """Physical screen pixels (Win32 APIs in a per-monitor-aware process) -> Qt logical coordinates."""
    try:
        from PySide6.QtGui import QGuiApplication
        mi = _monitor_info(user32.MonitorFromPoint(wt.POINT(int(x), int(y)), 2))
        screens = QGuiApplication.screens()
        if mi is not None:
            for s in screens:
                if s.name() == mi.szDevice:
                    g, dpr = s.geometry(), s.devicePixelRatio() or 1.0
                    return (int(g.x() + (x - mi.rcMonitor.left) / dpr), int(g.y() + (y - mi.rcMonitor.top) / dpr))
        primary = QGuiApplication.primaryScreen()
        dpr = primary.devicePixelRatio() if primary else 1.0
        return int(x / dpr), int(y / dpr)
    except Exception:
        return int(x), int(y)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


class WindowsPlatform(Platform):
    name = "windows"
    paste_hint = "Ctrl+V"

    def idle_seconds(self) -> float | None:
        """GetLastInputInfo: the time of the last keyboard/mouse input in this session (no hook needed)."""
        try:
            info = _LASTINPUTINFO()
            info.cbSize = ctypes.sizeof(info)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                return None
            now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
            return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0
        except Exception:
            return None

    def __init__(self):
        self._hotkeys = None

    # ---- shortcuts
    def hotkeys(self):
        if self._hotkeys is None:
            from parrot.backend.platform.windows.hotkeys import WindowsHotkeys
            self._hotkeys = WindowsHotkeys()
        return self._hotkeys

    def start(self):
        try:
            from parrot.backend.platform.windows.caret import warm_up
            warm_up()
        except Exception:
            log.exception("caret warm-up failed")

    def stop(self):
        if self._hotkeys is not None:
            self._hotkeys.stop()

    # ---- context
    def foreground(self) -> AppContext:
        from parrot.backend.platform.windows.input import foreground_app
        try:
            return foreground_app()
        except Exception:
            log.exception("foreground app lookup failed")
            return AppContext()

    def is_fullscreen(self, ctx: AppContext) -> bool:
        hwnd = ctx.window
        if not hwnd or "remote" in ctx.categories:
            return False                     # remote desktops / Cloud PCs are where people work
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return False
        style = user32.GetWindowLongW(hwnd, -16)
        if style & 0x00C00000 == 0x00C00000:
            return False                     # has a title bar: maximized, not a slideshow/video
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        mi = _monitor_info(user32.MonitorFromWindow(hwnd, 2))
        if mi is None:
            return False
        m = mi.rcMonitor
        return rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom

    def caret_position(self, timeout: float = 0.15) -> CaretInfo | None:
        try:
            from parrot.backend.platform.windows.caret import caret_position
            c = caret_position(timeout=timeout)
        except Exception:
            return None
        if c is None:
            return None
        x, y = to_logical(c.x, c.y)
        x2, y2 = to_logical(c.x + c.w, c.y + c.h)
        return CaretInfo(x, y, max(0, x2 - x), max(1, y2 - y), c.source, c.exact)

    def user_full_name(self) -> str:
        try:
            n = ctypes.c_ulong(256)
            buf = ctypes.create_unicode_buffer(256)
            if ctypes.WinDLL("secur32").GetUserNameExW(3, buf, ctypes.byref(n)):     # NameDisplay
                name = buf.value.strip()
                if "," in name:                                   # "Doe, Jane" -> "Jane Doe"
                    last, first = [p.strip() for p in name.split(",", 1)]
                    name = f"{first} {last}"
                return name
        except Exception:
            log.debug("could not read the user's display name", exc_info=True)
        return ""

    # ---- text
    def insert_text(self, text, restore=True, verify=True, ctx=None):
        from parrot.backend.platform.windows.input import insert_text
        return insert_text(text, restore=restore, verify=verify, ctx=ctx)

    def get_selected_text(self) -> str:
        from parrot.backend.platform.windows.input import get_selected_text
        # The selection is read by pressing Ctrl+C. In a terminal with nothing selected that key stops the
        # program that is running (a build, a server, an ssh session), so a terminal is never asked.
        if "terminal" in self.foreground().categories:
            return ""
        return get_selected_text()

    def get_clipboard(self):
        from parrot.backend.platform.windows.input import get_clipboard_text
        return get_clipboard_text()

    def set_clipboard(self, text, html=None):
        from parrot.backend.platform.windows.input import set_clipboard_text
        return set_clipboard_text(text, html=html)

    def extend_selection(self, chars: int) -> bool:
        from parrot.backend.platform.windows.input import extend_selection, wait_for_hands_off
        wait_for_hands_off()
        return extend_selection(chars)

    def collapse_selection(self) -> bool:
        from parrot.backend.platform.windows.input import collapse_selection
        return collapse_selection()

    def send_key_action(self, action: str) -> bool:
        from parrot.backend.platform.windows.input import KEY_ACTIONS, send_shortcut, wait_for_hands_off
        chord = KEY_ACTIONS.get(action)
        if not chord:
            return False
        wait_for_hands_off()
        return send_shortcut(*chord)

    def type_text(self, text: str) -> bool:
        from parrot.backend.platform.windows.input import type_unicode
        return type_unicode(text)

    def paste_plain(self, text: str) -> bool:
        from parrot.backend.platform.windows.input import paste_plain
        return paste_plain(text)

    def wait_for_hands_off(self, timeout=3.0):
        from parrot.backend.platform.windows.input import wait_for_hands_off
        return wait_for_hands_off(timeout)

    def focused_text(self, ctx=None):
        from parrot.backend.platform.windows.automation import focused_text
        return focused_text()

    def field_kind(self, ctx=None):
        from parrot.backend.platform.windows.automation import focused_field_kind
        return focused_field_kind()

    def context_text(self, ctx, max_chars=6000):
        from parrot.backend.platform.windows.automation import window_text
        return window_text(ctx.window, max_chars)

    def open_app(self, name: str) -> bool:
        from parrot.backend.platform.windows.automation import open_app
        try:
            return open_app(name)
        except Exception:
            log.exception("open app failed")
            return False

    # ---- integrations
    def capture_window(self, ctx, max_side=1600):
        from parrot.backend.platform.windows.capture import capture_window
        return capture_window(ctx.window, max_side) if ctx.window else None

    def mention_picker(self, ctx):
        try:
            from parrot.backend.platform.windows.automation import UiaPicker
            p = UiaPicker(ctx.window)
            return p if p.available else None
        except Exception as e:
            log.info("mentions: picker unavailable (%s)", e)
            return None

    def excel(self):
        from parrot.backend.platform.windows.automation import ExcelCom
        return ExcelCom()

    # ---- voice
    def system_voices(self):
        from parrot.backend.platform.windows.sapi import list_voices
        try:
            return list_voices()
        except Exception:
            log.exception("listing voices failed")
            return []

    def synthesize(self, text, voice_id=None, rate=1.0):
        from parrot.backend.platform.windows.sapi import synthesize
        return synthesize(text, voice_id, rate)

    _mic_cache = {"t": 0.0, "busy": False}

    def mic_busy_elsewhere(self) -> bool:
        """True while another app (Teams, Zoom, ...) uses the microphone (Windows privacy "in use" records)."""
        now = time.time()
        if now - self._mic_cache["t"] < 3.0:
            return self._mic_cache["busy"]
        busy = False
        try:
            import winreg
            base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

            def scan(path):
                nonlocal busy
                try:
                    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
                except OSError:
                    return
                i = 0
                while not busy:
                    try:
                        sub = winreg.EnumKey(key, i)
                    except OSError:
                        break
                    i += 1
                    if sub == "NonPackaged":
                        scan(path + "\\" + sub)
                        continue
                    if "parrot" in sub.lower() or "python" in sub.lower():
                        continue
                    try:
                        k = winreg.OpenKey(key, sub)
                        stop, _ = winreg.QueryValueEx(k, "LastUsedTimeStop")
                        start, _ = winreg.QueryValueEx(k, "LastUsedTimeStart")
                        if stop == 0 and start:
                            busy = True
                    except OSError:
                        continue
            scan(base)
        except Exception:
            busy = False
        self._mic_cache.update(t=now, busy=busy)
        return busy

    # ---- system
    def set_autostart(self, enabled: bool) -> None:
        import winreg
        exe = sys.executable if getattr(sys, "frozen", False) else f'{sys.executable}" -m "parrot'
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                             winreg.KEY_SET_VALUE)
        try:
            if enabled:
                winreg.SetValueEx(key, "Parrot", 0, winreg.REG_SZ, f'"{exe}" --background')
            else:
                try:
                    winreg.DeleteValue(key, "Parrot")
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)

    def permissions(self):
        return {"microphone": "unknown", "accessibility": "not_needed", "screen": "not_needed",
                "automation": "not_needed"}

    def open_permission_settings(self, name):
        import os
        if name == "microphone":
            os.startfile("ms-settings:privacy-microphone")

    def mouse_down_anywhere(self) -> bool:
        # 0x8000: down now. 0x0001: went down since this was last asked, so a click shorter than the time
        # between two looks is not missed
        return any(user32.GetAsyncKeyState(vk) & 0x8001 for vk in (0x01, 0x02, 0x04))

    def make_floating(self, widget, interactive=True, level="floating"):
        """WS_EX_NOACTIVATE + tool window: never takes focus, not in Alt+Tab or the taskbar."""
        try:
            hwnd = int(widget.winId())
            GWL_EXSTYLE = -20
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style |= 0x08000000 | 0x00000080 | 0x00000008     # NOACTIVATE | TOOLWINDOW | TOPMOST
            if not interactive:
                style |= 0x00000020                            # TRANSPARENT: clicks go through
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            log.exception("make_floating failed")
