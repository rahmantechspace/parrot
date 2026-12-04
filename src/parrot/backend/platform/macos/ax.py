"""macOS Accessibility (AX) helpers: focused element, selection, caret bounds, window titles.

Every query has a short messaging timeout so a hung app can never freeze Parrot. Electron apps (Slack,
Teams, VS Code...) only build their accessibility tree when asked, so the app element gets
``AXManualAccessibility`` once per process.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import ApplicationServices as AS

log = logging.getLogger(__name__)

TIMEOUT_S = 0.25
_manual_done: set[int] = set()
_lock = threading.Lock()


def trusted(prompt: bool = False) -> bool:
    try:
        if prompt:
            return bool(AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True}))
        return bool(AS.AXIsProcessTrusted())
    except Exception:
        return False


def attr(el, name: str) -> Any:
    """An attribute value, or None (error, unsupported, timeout)."""
    if el is None:
        return None
    try:
        err, value = AS.AXUIElementCopyAttributeValue(el, name, None)
        return value if err == 0 else None
    except Exception:
        return None


def param_attr(el, name: str, param) -> Any:
    try:
        err, value = AS.AXUIElementCopyParameterizedAttributeValue(el, name, param, None)
        return value if err == 0 else None
    except Exception:
        return None


def set_attr(el, name: str, value) -> bool:
    try:
        return AS.AXUIElementSetAttributeValue(el, name, value) == 0
    except Exception:
        return False


def actions(el) -> list:
    try:
        err, names = AS.AXUIElementCopyActionNames(el, None)
        return list(names or []) if err == 0 else []
    except Exception:
        return []


def press(el, action: str = "AXPress") -> bool:
    try:
        return AS.AXUIElementPerformAction(el, action) == 0
    except Exception:
        return False


def app_element(pid: int):
    el = AS.AXUIElementCreateApplication(pid)
    try:
        AS.AXUIElementSetMessagingTimeout(el, TIMEOUT_S)
    except Exception:
        pass   # the timeout is a safety net; the element works without it
    with _lock:
        first = pid not in _manual_done
        _manual_done.add(pid)
    if first:
        # Electron / Chromium: build the accessibility tree (harmless for other apps).
        set_attr(el, "AXManualAccessibility", True)
    return el


_web_done: set = set()


def enable_web_content(pid: int) -> None:
    """Chromium browsers keep the page's own text boxes hidden from other apps until an assistive app asks.
    Ask once per browser process, so Parrot can see the box the cursor is in (its kind, the caret, the text
    around it). Only called for browsers."""
    with _lock:
        if pid in _web_done:
            return
        _web_done.add(pid)
    set_attr(app_element(pid), "AXEnhancedUserInterface", True)


def system_element():
    el = AS.AXUIElementCreateSystemWide()
    try:
        AS.AXUIElementSetMessagingTimeout(el, TIMEOUT_S)
    except Exception:
        pass   # the timeout is a safety net; the element works without it
    return el


def focused_element(pid: int | None = None):
    if pid:
        el = attr(app_element(pid), AS.kAXFocusedUIElementAttribute)
        if el is not None:
            return el
    return attr(system_element(), AS.kAXFocusedUIElementAttribute)


def focused_window_title(pid: int) -> str:
    win = attr(app_element(pid), AS.kAXFocusedWindowAttribute)
    t = attr(win, AS.kAXTitleAttribute)
    return str(t) if t else ""


def _rect(value) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    try:
        ok, r = AS.AXValueGetValue(value, AS.kAXValueCGRectType, None)
        if ok:
            return float(r.origin.x), float(r.origin.y), float(r.size.width), float(r.size.height)
    except Exception:
        pass   # not a rectangle: None tells the caller to try another way
    return None


def _point(value) -> tuple[float, float] | None:
    try:
        ok, p = AS.AXValueGetValue(value, AS.kAXValueCGPointType, None)
        return (float(p.x), float(p.y)) if ok else None
    except Exception:
        return None


def _size(value) -> tuple[float, float] | None:
    try:
        ok, s = AS.AXValueGetValue(value, AS.kAXValueCGSizeType, None)
        return (float(s.width), float(s.height)) if ok else None
    except Exception:
        return None


def element_frame(el) -> tuple[float, float, float, float] | None:
    p, s = attr(el, AS.kAXPositionAttribute), attr(el, AS.kAXSizeAttribute)
    if p is None or s is None:
        return None
    pt, sz = _point(p), _size(s)
    return (pt[0], pt[1], sz[0], sz[1]) if pt and sz else None


def _cfrange(rng) -> tuple[int, int] | None:
    """(location, length) of an AXValue holding a CFRange; PyObjC hands it back as a plain tuple or a struct."""
    try:
        got = AS.AXValueGetValue(rng, AS.kAXValueCFRangeType, None)
        cf = got[1] if isinstance(got, tuple) and len(got) == 2 and isinstance(got[0], bool) else got
        if hasattr(cf, "location"):
            return int(cf.location), int(cf.length)
        return int(cf[0]), int(cf[1])
    except Exception:
        return None


def selected_text(el) -> str | None:
    v = attr(el, AS.kAXSelectedTextAttribute)
    return str(v) if v is not None else None


def caret_rect(el) -> tuple[float, float, float, float] | None:
    """Bounds of the insertion point (or selection) in global top-left screen points."""
    rng = attr(el, AS.kAXSelectedTextRangeAttribute)
    if rng is None:
        return None
    r = _rect(param_attr(el, AS.kAXBoundsForRangeParameterizedAttribute, rng))
    if r and r[3] > 0:
        return r
    # Collapsed ranges often have no bounds: use the character before the caret.
    try:
        cf = _cfrange(rng)
        if cf and cf[0] > 0:
            prev = AS.AXValueCreate(AS.kAXValueCFRangeType, AS.CFRangeMake(cf[0] - 1, 1))
            r = _rect(param_attr(el, AS.kAXBoundsForRangeParameterizedAttribute, prev))
            if r and r[3] > 0:
                return r[0] + r[2], r[1], 1.0, r[3]
    except Exception:
        pass   # this app gives no bounds for a range: the caller falls back to the focused field
    return None


def char_before_caret(el) -> str | None:
    """The character just before the insertion point ("" at the very start), or None if the app can't say."""
    try:
        rng = attr(el, AS.kAXSelectedTextRangeAttribute)
        if rng is None:
            return None
        cf = _cfrange(rng)
        if cf is None:
            return None
        loc = cf[0]
        if loc <= 0:
            return ""
        one = AS.AXValueCreate(AS.kAXValueCFRangeType, AS.CFRangeMake(loc - 1, 1))
        ch = param_attr(el, AS.kAXStringForRangeParameterizedAttribute, one)
        if ch is not None and len(str(ch)) >= 1:
            return str(ch)[-1]
        v = value(el)
        return v[loc - 1] if v is not None and len(v) >= loc else None
    except Exception:
        log.debug("char_before_caret failed", exc_info=True)
        return None


def value(el) -> str | None:
    v = attr(el, AS.kAXValueAttribute)
    return v if isinstance(v, str) else (str(v) if v is not None and hasattr(v, "length") else None)


def set_selected_text(el, text: str) -> bool:
    """Replace the selection (or insert at the caret) without the clipboard. Not every app supports it."""
    try:
        settable = AS.AXUIElementIsAttributeSettable(el, AS.kAXSelectedTextAttribute, None)
        ok = settable[0] == 0 and bool(settable[1])
    except Exception:
        ok = False
    return ok and set_attr(el, AS.kAXSelectedTextAttribute, text)


def _units(text: str) -> int:
    """Length in UTF-16 units, which is how Accessibility counts (an emoji is two)."""
    return len(text.encode("utf-16-le")) // 2


def select_before_caret(el, text: str) -> bool:
    """Select `text` where it ends at the insertion point (spaces and line breaks may differ, and white space
    may follow it). True only when the app then reports exactly that text as selected."""
    import re
    words = text.split()
    val = value(el)
    cf = _cfrange(attr(el, AS.kAXSelectedTextRangeAttribute))
    if not words or not val or cf is None or cf[1] != 0:
        return False
    head = val.encode("utf-16-le")[:cf[0] * 2].decode("utf-16-le", "ignore")
    found = None
    for m in re.finditer(r"\s+".join(re.escape(w) for w in words), head):
        if not head[m.end():].strip():
            found = m
    if found is None:
        return False
    try:
        rng = AS.AXValueCreate(AS.kAXValueCFRangeType,
                               AS.CFRangeMake(_units(head[:found.start()]), _units(found.group(0))))
        if set_attr(el, AS.kAXSelectedTextRangeAttribute, rng) and \
                " ".join((selected_text(el) or "").split()) == " ".join(words):
            return True
        set_attr(el, AS.kAXSelectedTextRangeAttribute,
                 AS.AXValueCreate(AS.kAXValueCFRangeType, AS.CFRangeMake(cf[0], 0)))     # as it was
    except Exception:
        log.debug("select_before_caret failed", exc_info=True)
    return False


def role(el) -> str:
    return str(attr(el, AS.kAXRoleAttribute) or "")


def children(el) -> list:
    v = attr(el, AS.kAXChildrenAttribute)
    return list(v) if v is not None else []


def label(el) -> str:
    for a in (AS.kAXTitleAttribute, AS.kAXDescriptionAttribute, AS.kAXValueAttribute):
        v = attr(el, a)
        if isinstance(v, str) and v.strip():
            return v.strip()
    # web content: the text often lives in a single static-text child
    for c in children(el)[:3]:
        v = attr(c, AS.kAXValueAttribute) or attr(c, AS.kAXTitleAttribute)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""
