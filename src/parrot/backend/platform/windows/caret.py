"""Find the text caret (insertion point) of the app the user is typing in.

Used to fly the desktop parrot next to the text cursor while dictating.
``caret_position()`` is best-effort: it never raises and never blocks the
calling thread for longer than about ``timeout`` seconds. This module is
read-only with respect to other apps: it never sends keyboard/mouse input and
never installs hooks.

Strategies, tried in order (the first *exact* hit wins; a non-exact hit is
remembered as a fallback while the remaining strategies run):

1. ``win32``         GetGUIThreadInfo(foreground thread) -> hwndCaret/rcCaret.
                     Classic Win32 edit controls, many native apps. Runs on the
                     calling thread (pure kernel query, cannot hang).
2. ``uia-caret``     UI Automation: focused element -> TextPattern2.GetCaretRange.
   ``uia-selection`` ... else TextPattern.GetSelection() (a collapsed selection is
                     expanded to the neighbouring character to get a rectangle).
                     Chrome/Edge/Electron, Word, Windows 11 Notepad.
3. ``msaa-caret``    AccessibleObjectFromWindow(OBJID_CARET).accLocation - the
                     caret object Chromium exposes for magnifiers/screen readers.
4. ``uia-focus``     Bounding rectangle of the focused UIA element (exact=False).
5. ``mouse``         GetCursorPos (exact=False), always available.

Strategies 2-4 run on one long-lived daemon worker thread (COM initialised
MTA once, one reused IUIAutomation object, UIA connection/transaction
timeouts set). The caller waits for the worker up to ``timeout`` and then
falls back. A worker stuck inside a hung app is abandoned and replaced (a
bounded number of times) so a single frozen app cannot disable the feature.

Coordinates are screen pixels as seen by this process (Qt makes it per-monitor DPI aware).

PyInstaller
-----------
comtypes generates the UIA wrapper modules (``comtypes.gen.*``) from
UIAutomationCore.dll's type library at runtime. For a frozen build:

* Pre-generate the wrappers in the build environment before running
  PyInstaller (they then get bundled like normal modules)::

      python -c "import comtypes.client as c; c.GetModule('UIAutomationCore.dll')"

* Add to the PyInstaller command line::

      --hidden-import comtypes.gen.UIAutomationClient
      --hidden-import comtypes.gen._944DE083_8FB8_45CF_BCB7_C477ACB2F897_0_1_0

  (or simply ``--collect-submodules comtypes``, which also pulls in
  ``comtypes.gen`` and the code generator). The stock pyinstaller-hooks-contrib
  hook for ``comtypes.client`` only adds the core comtypes modules.

* If the wrappers are missing, the module first tries to generate them at
  runtime (comtypes writes to ``%TEMP%\\comtypes_cache\\<exe>-<python version>`` when frozen;
  that needs ``comtypes.tools`` in the bundle - ``--collect-submodules
  comtypes`` covers it). If that also fails, the UIA strategies are skipped
  and win32 / msaa-caret / mouse keep working. MSAA is called through raw
  ctypes, so it needs no generated wrappers.

Chromium note: Chrome/Edge only build their accessibility tree once an
assistive client asks for it. The UIA query itself and the OBJID_CARET
WM_GETOBJECT request are the (harmless, read-only) triggers; the very first
query in a freshly focused Chromium window can therefore come back empty and
subsequent ones succeed.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

MAX_CARET_H = 400          # a caret taller than this is not a caret
MAX_CARET_W = 400
FOCUS_CARET_H = 48         # height reported for tall focused elements
STUCK_AFTER = 3.0          # worker busy this long on one request -> abandon it
INIT_BUDGET = 30.0         # first-run comtypes wrapper generation can take several seconds
MAX_ABANDONED = 4          # after this many stuck workers, give up on COM strategies
UIA_TIMEOUT_MS = 1500      # IUIAutomation2 connection/transaction timeouts


@dataclass
class CaretInfo:
    x: int
    y: int
    w: int
    h: int
    source: str            # "win32" | "uia-caret" | "uia-selection" | "msaa-caret" | "uia-focus" | "mouse"
    exact: bool            # True if it's the actual caret, False if just the focused control/mouse


# ----------------------------------------------------------------- win32 API
class GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND),
                ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND),
                ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]


user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetForegroundWindow.restype = wt.HWND
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.IsWindowVisible.argtypes = [wt.HWND]

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79


def virtual_screen():
    """(left, top, right, bottom) of the whole multi-monitor desktop."""
    try:
        x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if w > 0 and h > 0:
            return x, y, x + w, y + h
    except Exception:
        pass   # no answer from Windows: the fallback below applies
    return -32000, -32000, 32000, 32000


def valid_caret_rect(x, y, w, h, screen=None, max_h=MAX_CARET_H) -> bool:
    """A plausible caret rectangle: height in (0, max_h), width 0..MAX_CARET_W, on screen."""
    try:
        if any(v != v for v in (x, y, w, h)):      # NaN
            return False
        if not (0 < h < max_h) or not (0 <= w <= MAX_CARET_W):
            return False
        left, top, right, bottom = screen or virtual_screen()
        # The caret's anchor point must be on the desktop (allow w == 0).
        return left <= x < right and top <= y < bottom and y + h <= bottom + max_h
    except Exception:
        return False


def _make(x, y, w, h, source, exact, screen=None) -> CaretInfo | None:
    x, y, w, h = int(round(x)), int(round(y)), int(round(w)), int(round(h))
    if valid_caret_rect(x, y, w, h, screen):
        return CaretInfo(x, y, w, h, source, exact)
    return None


def focus_rect_to_caret(left, top, width, height, screen=None) -> CaretInfo | None:
    """Turn a focused control's bounds into a caret-like rect at its top-left.

    Single-line inputs keep their full height; tall editors are reduced to the
    first line so the parrot sits where text starts rather than mid-window.
    """
    if not (width > 0 and height > 0):
        return None
    sl, st, sr, sb = screen or virtual_screen()
    # Clip to the desktop (elements can extend past a scrolled viewport).
    l2, t2 = max(left, sl), max(top, st)
    r2, b2 = min(left + width, sr), min(top + height, sb)
    if r2 <= l2 or b2 <= t2:
        return None
    h = b2 - t2
    if h >= MAX_CARET_H or h > 2 * FOCUS_CARET_H:
        h = FOCUS_CARET_H
    return _make(l2, t2, 0, h, "uia-focus", False, (sl, st, sr, sb))


def _foreground():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, 0
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    return hwnd, tid


def _gui_info(tid) -> GUITHREADINFO | None:
    gti = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(gti)):
        return gti
    return None


def _win32_caret() -> CaretInfo | None:
    _, tid = _foreground()
    gti = _gui_info(tid)
    if not gti or not gti.hwndCaret:
        return None
    rc = gti.rcCaret
    pt = wt.POINT(rc.left, rc.top)
    if not user32.ClientToScreen(gti.hwndCaret, ctypes.byref(pt)):
        return None
    w, h = rc.right - rc.left, rc.bottom - rc.top
    if (pt.x, pt.y) == (0, 0) and w <= 1 and h <= 1:       # placeholder caret some apps create
        return None
    return _make(pt.x, pt.y, w, h, "win32", True)


def _mouse() -> CaretInfo | None:
    pt = wt.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return None
    return CaretInfo(pt.x, pt.y, 0, 20, "mouse", False)


# --------------------------------------------------------------------- MSAA
class _VARIANT(ctypes.Structure):
    # Just enough of VARIANT to pass VT_I4 CHILDID_SELF by value (24 bytes on x64).
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("lVal", ctypes.c_long), ("pad", ctypes.c_byte * (ctypes.sizeof(ctypes.c_void_p) * 2 - 4))]


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]


IID_IAccessible = _GUID(0x618736E0, 0x3C3D, 0x11CF, (ctypes.c_ubyte * 8)(0x81, 0x0C, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71))
OBJID_CARET = -8
VT_I4 = 3
_ACC_LOCATION = 22      # IAccessible vtable slot: IUnknown(3) + IDispatch(4) + 15 getters/accSelect
_RELEASE = 2
_ACCLOC_PROTO = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_long),
                                   ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.c_long),
                                   ctypes.POINTER(ctypes.c_long), _VARIANT)
_RELEASE_PROTO = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_oleacc = None


def _vtbl(ptr, index, proto):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return proto(vtable[index])


def _msaa_caret(ctx=None) -> CaretInfo | None:
    global _oleacc
    if _oleacc is None:
        _oleacc = ctypes.windll.oleacc
        _oleacc.AccessibleObjectFromWindow.argtypes = [wt.HWND, wt.DWORD, ctypes.POINTER(_GUID),
                                                       ctypes.POINTER(ctypes.c_void_p)]
        _oleacc.AccessibleObjectFromWindow.restype = ctypes.c_long
    hwnd, tid = _foreground()
    if not hwnd:
        return None
    gti = _gui_info(tid)
    target = (gti.hwndFocus if gti and gti.hwndFocus else None) or hwnd
    acc = ctypes.c_void_p()
    hr = _oleacc.AccessibleObjectFromWindow(target, OBJID_CARET & 0xFFFFFFFF, ctypes.byref(IID_IAccessible),
                                            ctypes.byref(acc))
    if hr < 0 or not acc.value:
        return None
    try:
        lx, t, w, h = ctypes.c_long(), ctypes.c_long(), ctypes.c_long(), ctypes.c_long()
        child = _VARIANT(vt=VT_I4, lVal=0)
        hr = _vtbl(acc, _ACC_LOCATION, _ACCLOC_PROTO)(acc, ctypes.byref(lx), ctypes.byref(t), ctypes.byref(w),
                                                      ctypes.byref(h), child)
        if hr != 0:
            return None
        return _make(lx.value, t.value, w.value, h.value, "msaa-caret", True)
    finally:
        _vtbl(acc, _RELEASE, _RELEASE_PROTO)(acc)


# ---------------------------------------------------------------------- UIA
UIA_TextPatternId = 10014
UIA_TextPattern2Id = 10024
TextUnit_Character = 0
TextPatternRangeEndpoint_Start = 0
TextPatternRangeEndpoint_End = 1


class _UIA:
    """The worker thread's UI Automation handle (created once, reused)."""

    def __init__(self):
        self.ok = False
        self.mod = None
        self.uia = None
        try:
            self._init()
            self.ok = True
        except Exception as e:  # missing wrappers when frozen, COM errors, ...
            log.info("caret: UI Automation unavailable (%s); using win32/msaa/mouse only", e)

    def _init(self):
        if "comtypes" not in sys.modules:
            # comtypes calls CoInitializeEx on import in the importing thread; make that MTA.
            had = hasattr(sys, "coinit_flags")
            old = getattr(sys, "coinit_flags", None)
            sys.coinit_flags = 0
            try:
                import comtypes
            finally:
                if had:
                    sys.coinit_flags = old
                else:
                    del sys.coinit_flags
        else:
            try:
                ctypes.oledll.ole32.CoInitializeEx(None, 0)
            except OSError:
                pass            # already initialised on this thread
        import comtypes.client
        try:
            import comtypes.gen.UIAutomationClient as mod
        except ImportError:
            mod = comtypes.client.GetModule("UIAutomationCore.dll")
        self.mod = mod
        uia = None
        for clsid, iface in (("CUIAutomation8", "IUIAutomation2"), ("CUIAutomation", "IUIAutomation")):
            if hasattr(mod, clsid):
                try:
                    uia = comtypes.client.CreateObject(getattr(mod, clsid), interface=getattr(mod, iface))
                    break
                except Exception:
                    continue
        if uia is None:
            raise RuntimeError("could not create CUIAutomation")
        try:
            uia.ConnectionTimeout = UIA_TIMEOUT_MS
            uia.TransactionTimeout = UIA_TIMEOUT_MS
        except Exception:
            pass   # the timeouts are a safety net that older Windows versions do not have
        self.uia = uia


def _rects(rng):
    """Bounding rectangles of a UIA text range as [(l, t, w, h), ...]."""
    try:
        arr = rng.GetBoundingRectangles()
    except Exception:
        return []
    vals = list(arr or ())
    return [tuple(vals[i:i + 4]) for i in range(0, len(vals) - 3, 4)]


def _range_caret(rng, source) -> CaretInfo | None:
    """Caret rect for a UIA text range; collapsed ranges are widened by one character."""
    rs = _rects(rng)
    if rs:
        x, t, w, h = rs[0]
        # A real selection: the caret is usually at its end, but start is fine for placement.
        return _make(x, t, max(0, min(w, 2)), h, source, True)
    try:  # character after the caret -> its left edge
        r = rng.Clone()
        r.ExpandToEnclosingUnit(TextUnit_Character)
        rs = _rects(r)
        if rs:
            x, t, w, h = rs[0]
            return _make(x, t, 1, h, source, True)
    except Exception:
        pass   # this control does not offer it: the next way is tried
    try:  # at end of text: character before the caret -> its right edge
        r = rng.Clone()
        if r.MoveEndpointByUnit(TextPatternRangeEndpoint_Start, TextUnit_Character, -1):
            rs = _rects(r)
            if rs:
                x, t, w, h = rs[-1]
                return _make(x + w, t, 1, h, source, True)
    except Exception:
        pass   # this control does not offer it: the next way is tried
    return None


def _text_pattern_caret(ctx, el) -> CaretInfo | None:
    mod = ctx.uia.mod
    try:
        p2 = el.GetCurrentPattern(UIA_TextPattern2Id)
        if p2:
            tp2 = p2.QueryInterface(mod.IUIAutomationTextPattern2)
            _active, rng = tp2.GetCaretRange()
            if rng:
                info = _range_caret(rng, "uia-caret")
                if info:
                    return info
    except Exception:
        pass   # this control does not offer it: the next way is tried
    try:
        p = el.GetCurrentPattern(UIA_TextPatternId)
        if p:
            tp = p.QueryInterface(mod.IUIAutomationTextPattern)
            sel = tp.GetSelection()
            if sel and sel.Length > 0:
                return _range_caret(sel.GetElement(0), "uia-selection")
    except Exception:
        pass   # this control does not offer it: the next way is tried
    return None


def _uia_focused(ctx):
    if ctx.focused is None and ctx.uia is not None and ctx.uia.ok:
        ctx.focused = ctx.uia.uia.GetFocusedElement() or False
    return ctx.focused or None


def _uia_caret(ctx) -> CaretInfo | None:
    el = _uia_focused(ctx)
    if el is None:
        return None
    # Offer the focused control's rect straight away so a timeout still has something.
    try:
        r = el.CurrentBoundingRectangle
        info = focus_rect_to_caret(r.left, r.top, r.right - r.left, r.bottom - r.top)
        if info:
            ctx.offer(info)
    except Exception:
        pass   # this control does not offer it: the next way is tried
    info = _text_pattern_caret(ctx, el)
    if info:
        return info
    # Some providers (e.g. Chromium) put the text pattern on an ancestor (document).
    try:
        walker = ctx.uia.uia.RawViewWalker
        cur = el
        for _ in range(3):
            cur = walker.GetParentElement(cur)
            if not cur:
                break
            info = _text_pattern_caret(ctx, cur)
            if info:
                return info
    except Exception:
        pass   # this control does not offer it: the next way is tried
    return None


def _uia_focus(ctx) -> CaretInfo | None:
    el = _uia_focused(ctx)
    if el is None:
        return None
    r = el.CurrentBoundingRectangle
    return focus_rect_to_caret(r.left, r.top, r.right - r.left, r.bottom - r.top)


# ------------------------------------------------------------------- worker
# Strategy lists are looked up at call time so tests can monkeypatch them.
FAST_STRATEGIES: list[Callable[[], CaretInfo | None]] = [_win32_caret]
WORKER_STRATEGIES: list[Callable[[_Ctx], CaretInfo | None]] = [_uia_caret, _msaa_caret, _uia_focus]
FALLBACK = _mouse


class _Request:
    def __init__(self, timeout):
        self.created = time.monotonic()
        self.timeout = timeout
        self.done = threading.Event()
        self.result: CaretInfo | None = None     # best exact result
        self.fallback: CaretInfo | None = None   # first non-exact result
        self.lock = threading.Lock()

    def offer(self, info: CaretInfo | None):
        if info is None:
            return
        with self.lock:
            if info.exact and self.result is None:
                self.result = info
            elif not info.exact and self.fallback is None:
                self.fallback = info

    def best(self) -> CaretInfo | None:
        with self.lock:
            return self.result or self.fallback


class _Ctx:
    def __init__(self, uia, req):
        self.uia = uia
        self.req = req
        self.focused = None

    def offer(self, info):
        self.req.offer(info)


class _Worker:
    def __init__(self, use_uia=True):
        self.q: queue.Queue[_Request] = queue.Queue()
        self.busy_since: float | None = None
        self.abandoned = False
        self.use_uia = use_uia
        self.initializing = True
        self.uia: _UIA | None = None
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name="parrot-caret", daemon=True)
        self.thread.start()

    def _run(self):
        try:
            self.busy_since = time.monotonic()
            if self.use_uia:
                self.uia = _UIA()
            else:
                try:
                    ctypes.oledll.ole32.CoInitializeEx(None, 0)
                except OSError:
                    pass
        except Exception:
            log.exception("caret: worker init failed")
        finally:
            self.busy_since = None
            self.initializing = False
            self.ready.set()
        while not self.abandoned:
            req = self.q.get()
            if req is None or self.abandoned:
                break
            if time.monotonic() - req.created > req.timeout + 0.05:
                req.done.set()                  # nobody is waiting for this one any more
                continue
            self.busy_since = time.monotonic()
            try:
                self._serve(req)
            finally:
                self.busy_since = None
                req.done.set()

    def _serve(self, req):
        ctx = _Ctx(self.uia, req)
        for strat in list(WORKER_STRATEGIES):
            if req.result is not None:
                break
            try:
                req.offer(strat(ctx))
            except Exception as e:
                log.debug("caret: %s failed: %s", getattr(strat, "__name__", strat), e)

    def stuck(self) -> bool:
        since = self.busy_since
        limit = INIT_BUDGET if self.initializing else STUCK_AFTER
        return since is not None and time.monotonic() - since > limit


_worker: _Worker | None = None
_worker_lock = threading.Lock()
_abandoned = 0


def _get_worker() -> _Worker | None:
    global _worker, _abandoned
    with _worker_lock:
        if _worker is not None and _worker.stuck():
            log.warning("caret: worker stuck in a hung app; replacing it")
            _worker.abandoned = True
            _worker = None
            _abandoned += 1
        if _worker is None:
            if _abandoned >= MAX_ABANDONED:
                return None
            _worker = _Worker()
        return _worker


def warm_up() -> None:
    """Start the worker thread and create the UIA object in the background."""
    try:
        _get_worker()
    except Exception:
        log.exception("caret: warm_up failed")


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        log.debug("caret: %s failed: %s", getattr(fn, "__name__", fn), e)
        return None


def caret_position(timeout: float = 0.15) -> CaretInfo | None:
    """Best-effort caret location in the foreground window. Never raises, never blocks longer than ~timeout."""
    try:
        deadline = time.monotonic() + max(0.0, timeout)
        for strat in list(FAST_STRATEGIES):
            info = _safe(strat)
            if info is not None and info.exact:
                return info
        best = None
        worker = _get_worker()
        if worker is not None and not worker.stuck():
            req = _Request(timeout)
            worker.q.put(req)
            req.done.wait(max(0.0, deadline - time.monotonic()))
            best = req.best()
        if best is not None and best.exact:
            return best
        return best or _safe(FALLBACK)
    except Exception:
        log.exception("caret: caret_position failed")
        return None
