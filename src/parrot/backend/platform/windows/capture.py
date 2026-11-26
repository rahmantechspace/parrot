"""Capture one window (Windows): PrintWindow with a BitBlt fallback, DPI-correct.

Privacy: only ever ONE top-level window is captured (by HWND) - never the desktop. Nothing is written to disk.
Windows that opted out of capture (SetWindowDisplayAffinity) come back black and are treated as "no capture".
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging

from PIL import Image

from parrot.backend.vision.imaging import downscale

log = logging.getLogger(__name__)

# =========================================================================== capture

_user32 = ctypes.WinDLL("user32", use_last_error=True)   # private handles: no argtypes clashes
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
try:
    _dwm = ctypes.WinDLL("dwmapi")
except OSError:  # pragma: no cover
    _dwm = None

_user32.IsWindow.argtypes = [wt.HWND]
_user32.IsWindowVisible.argtypes = [wt.HWND]
_user32.IsIconic.argtypes = [wt.HWND]
_user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
_user32.GetForegroundWindow.restype = wt.HWND
_user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
_user32.GetAncestor.restype = wt.HWND
_user32.GetWindowDC.argtypes = [wt.HWND]
_user32.GetWindowDC.restype = wt.HDC
_user32.GetDC.argtypes = [wt.HWND]
_user32.GetDC.restype = wt.HDC
_user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
_user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
_user32.PrintWindow.restype = wt.BOOL
_gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
_gdi32.CreateCompatibleDC.restype = wt.HDC
_gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
_gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
_gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
_gdi32.SelectObject.restype = wt.HGDIOBJ
_gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wt.HDC]
_gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC,
                          ctypes.c_int, ctypes.c_int, wt.DWORD]
_gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
try:
    _shcore = ctypes.WinDLL("shcore")
    _shcore.GetDpiForMonitor.argtypes = [wt.HMONITOR, ctypes.c_int, ctypes.POINTER(ctypes.c_uint),
                                         ctypes.POINTER(ctypes.c_uint)]
    _user32.GetDpiForWindow.argtypes = [wt.HWND]
    _user32.GetDpiForWindow.restype = wt.UINT
    _user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    _user32.MonitorFromWindow.restype = wt.HMONITOR
except (OSError, AttributeError):  # pragma: no cover - pre Win10
    _shcore = None
try:
    _user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
except AttributeError:  # pragma: no cover - pre Win10 1607
    pass

PW_RENDERFULLCONTENT = 0x00000002
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
GA_ROOT = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
MAX_CAPTURE_SIDE = 16384


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class _PerMonitorDpi:
    """Temporarily make THIS thread per-monitor DPI aware so rects/bitmaps are physical pixels.

    The Parrot process is system-DPI-aware (SetProcessDpiAwareness(1)); on a secondary
    monitor with a different scale a system-aware thread would get virtualised
    coordinates and a blurry/cropped capture. The change is thread-local and restored.
    """

    def __enter__(self):
        self.old = None
        try:
            self.old = _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
        except Exception:
            self.old = None
        return self

    def __exit__(self, *exc):
        if self.old:
            try:
                _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(self.old))
            except Exception:
                pass   # the capture is already taken; nothing depends on the old DPI mode
        return False


def _is_cloaked(hwnd: int) -> bool:
    if _dwm is None:
        return False
    val = ctypes.c_int(0)
    try:
        if _dwm.DwmGetWindowAttribute(wt.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val)) == 0:
            return bool(val.value)
    except Exception:
        pass   # no answer from the window manager: treated as not cloaked
    return False


def _window_rect(hwnd: int) -> wt.RECT | None:
    r = wt.RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r


def _frame_rect(hwnd: int, fallback: wt.RECT) -> wt.RECT:
    """Visible frame (without the invisible Win10/11 resize borders)."""
    if _dwm is not None:
        r = wt.RECT()
        try:
            if _dwm.DwmGetWindowAttribute(wt.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r),
                                          ctypes.sizeof(r)) == 0 and r.right > r.left and r.bottom > r.top:
                return r
        except Exception:
            pass   # no answer from the window manager: the plain window rectangle below is used
    return fallback


def _bitmap_to_image(mem_dc, bmp, w: int, h: int) -> Image.Image | None:
    bih = _BIH(biSize=ctypes.sizeof(_BIH), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32, biCompression=0)
    buf = ctypes.create_string_buffer(w * h * 4)
    lines = _gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bih), 0)
    if lines != h:
        return None
    return Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)


def _grab(hwnd: int, w: int, h: int, use_print: bool, src_xy=(0, 0)) -> Image.Image | None:
    screen_dc = _user32.GetDC(None)
    if not screen_dc:
        return None
    mem_dc = bmp = old = None
    try:
        mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
        bmp = _gdi32.CreateCompatibleBitmap(screen_dc, w, h)
        if not mem_dc or not bmp:
            return None
        old = _gdi32.SelectObject(mem_dc, bmp)
        if use_print:
            ok = _user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        else:
            ok = _gdi32.BitBlt(mem_dc, 0, 0, w, h, screen_dc, src_xy[0], src_xy[1], SRCCOPY | CAPTUREBLT)
        if not ok:
            return None
        _gdi32.SelectObject(mem_dc, old)
        old = None
        return _bitmap_to_image(mem_dc, bmp, w, h)
    finally:
        if old:
            _gdi32.SelectObject(mem_dc, old)
        if bmp:
            _gdi32.DeleteObject(bmp)
        if mem_dc:
            _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(None, screen_dc)


def _is_blank(img: Image.Image) -> bool:
    """All (near) one colour - PrintWindow failures and capture-protected windows look like this."""
    thumb = img.resize((64, 64)) if img.width * img.height > 4096 else img
    return all(hi - lo <= 3 for lo, hi in thumb.getextrema())


def _dpi_scale(hwnd: int) -> float:
    """monitor DPI / window DPI: > 1 for DPI-unaware (or system-aware on another monitor) windows."""
    try:
        win_dpi = _user32.GetDpiForWindow(hwnd)
        mon = _user32.MonitorFromWindow(hwnd, 2)                  # MONITOR_DEFAULTTONEAREST
        x, y = ctypes.c_uint(0), ctypes.c_uint(0)
        if not win_dpi or not mon or _shcore is None or                 _shcore.GetDpiForMonitor(mon, 0, ctypes.byref(x), ctypes.byref(y)) != 0 or not x.value:
            return 1.0
        return x.value / float(win_dpi)
    except Exception:
        return 1.0


def _undo_dpi_virtualisation(hwnd: int, img: Image.Image, crop) -> Image.Image:
    """PrintWindow draws a DPI-virtualised window at its LOGICAL size in the top-left corner of
    the physical-size bitmap (the rest stays black). Keep just the logical part in that case."""
    scale = _dpi_scale(hwnd)
    if scale > 1.01:
        lw, lh = max(1, int(round(img.width / scale))), max(1, int(round(img.height / scale)))
        right = img.crop((min(lw + 2, img.width - 1), 0, img.width, img.height))
        bottom = img.crop((0, min(lh + 2, img.height - 1), img.width, img.height))
        if max(right.getextrema()[c][1] for c in range(3)) <= 3 and                 max(bottom.getextrema()[c][1] for c in range(3)) <= 3:
            c = [int(round(v / scale)) for v in crop]
            if c[2] - c[0] > 1 and c[3] - c[1] > 1:
                return img.crop((c[0], c[1], min(c[2], lw), min(c[3], lh)))
            return img.crop((0, 0, lw, lh))
    return img.crop(crop)


def capture_window(hwnd, max_side: int = 1600) -> Image.Image | None:
    """Capture one top-level window (frame + client) as an RGB image, or None.

    Uses PrintWindow(PW_RENDERFULLCONTENT) so Chrome/Edge/Electron/WinUI windows
    render even when partly covered. If that fails or comes back blank, and the
    window is the foreground window, falls back to BitBlt of its on-screen rect.
    Minimized, cloaked (other virtual desktop / UWP suspended), invisible and
    zero-size windows return None. Never raises.
    """
    try:
        hwnd = int(hwnd or 0)
        if not hwnd or not _user32.IsWindow(hwnd):
            return None
        root = _user32.GetAncestor(hwnd, GA_ROOT)
        if root:
            hwnd = int(root)
        if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd) or _is_cloaked(hwnd):
            return None
        with _PerMonitorDpi():
            wr = _window_rect(hwnd)
            if wr is None:
                return None
            w, h = wr.right - wr.left, wr.bottom - wr.top
            if w <= 1 or h <= 1 or w > MAX_CAPTURE_SIDE or h > MAX_CAPTURE_SIDE:
                return None
            fr = _frame_rect(hwnd, wr)
            crop = (max(0, fr.left - wr.left), max(0, fr.top - wr.top),
                    min(w, fr.right - wr.left), min(h, fr.bottom - wr.top))
            if crop[2] - crop[0] <= 1 or crop[3] - crop[1] <= 1:
                crop = (0, 0, w, h)
            img = _grab(hwnd, w, h, use_print=True)
            if img is not None:
                img = _undo_dpi_virtualisation(hwnd, img, crop)
            if img is None or _is_blank(img):
                fg = _user32.GetForegroundWindow()
                fg_root = int(_user32.GetAncestor(fg, GA_ROOT) or fg or 0) if fg else 0
                if fg_root == hwnd:
                    fw, fh = fr.right - fr.left, fr.bottom - fr.top
                    shot = _grab(hwnd, fw, fh, use_print=False, src_xy=(fr.left, fr.top))
                    img = shot if shot is not None and not _is_blank(shot) else None
                else:
                    img = None
            if img is None:
                return None
        return downscale(img, max_side).convert("RGB")
    except Exception as e:
        log.info("capture_window(%s) failed: %s", hwnd, e)
        return None


def capture_foreground(max_side: int = 1600) -> tuple[Image.Image | None, int]:
    """Capture the current foreground window. Returns (image or None, hwnd)."""
    try:
        hwnd = int(_user32.GetForegroundWindow() or 0)
    except Exception:
        hwnd = 0
    return (capture_window(hwnd, max_side) if hwnd else None), hwnd
