"""macOS: foreground app, pasteboard (all types kept), key events and text insertion.

Text goes in, in order of preference:
  1. Accessibility "set selected text" for native text fields (no clipboard involved at all), then
  2. the pasteboard + ⌘V, waiting until the user's hands are off the modifier keys, with the user's
     pasteboard (every type: text, images, files) restored afterwards unless they copied something new.
Posting key events needs the Accessibility permission; without it the text stays on the pasteboard and
the caller tells the user to press ⌘V.
"""

from __future__ import annotations

import logging
import re
import threading
import time

import AppKit
import Quartz

from parrot.apps import AppContext
from parrot.backend.core.richtext import text_to_html, wants_html
from parrot.backend.platform.base import InsertResult
from parrot.backend.platform.macos import ax

log = logging.getLogger(__name__)

kVK = {"a": 0, "c": 8, "v": 9, "x": 7, "z": 6, "return": 36, "tab": 48, "delete": 51, "escape": 53,
       "forward_delete": 117, "up": 126, "down": 125,
       "left": 123, "right": 124}
CMD = Quartz.kCGEventFlagMaskCommand
SHIFT = Quartz.kCGEventFlagMaskShift
ALT = Quartz.kCGEventFlagMaskAlternate
CTRL = Quartz.kCGEventFlagMaskControl
_MODS = CMD | SHIFT | ALT | CTRL | Quartz.kCGEventFlagMaskSecondaryFn

KEY_ACTIONS = {
    "enter": ("return", 0), "shift_enter": ("return", SHIFT),
    "undo": ("z", CMD), "redo": ("z", CMD | SHIFT), "select_all": ("a", CMD), "copy": ("c", CMD),
    "paste": ("v", CMD), "cut": ("x", CMD), "delete_word": ("delete", ALT), "tab": ("tab", 0),
    "escape": ("escape", 0), "doc_end": ("down", CMD), "doc_start": ("up", CMD), "delete": ("forward_delete", 0),
}

_PARROT_TAG = 0x50415252                      # marks our own synthetic events


# --------------------------------------------------------------------------- keys
def _source():
    return Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)


# modifier keys as real keys: (flag, virtual key code of the left-hand key)
_MOD_KEYS = ((CTRL, 59), (ALT, 58), (SHIFT, 56), (CMD, 55))


def send_key(key: str, flags: int = 0) -> bool:
    """Press a key with modifiers the way a keyboard does: modifiers down, key down, key up, modifiers up.

    Posting only the key with modifier flags set leaves macOS believing the modifier is still held until the
    next real key press (the user's next click becomes a ⌘-click, and Parrot's own "hands off the keys?"
    check waits for nothing). Releasing each modifier explicitly ends with a clean keyboard state.
    """
    code = kVK[key]
    try:
        src = _source()

        def post(vk: int, down: bool, fl: int):
            ev = Quartz.CGEventCreateKeyboardEvent(src, vk, down)
            Quartz.CGEventSetFlags(ev, fl)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGEventSourceUserData, _PARROT_TAG)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

        held = 0
        mods = [(f, vk) for f, vk in _MOD_KEYS if flags & f]
        for f, vk in mods:
            held |= f
            post(vk, True, held)
        post(code, True, flags)
        post(code, False, flags)
        for f, vk in reversed(mods):
            held &= ~f
            post(vk, False, held)
        return True
    except Exception as e:
        log.warning("key event failed: %s", e)
        return False


def send_key_repeat(key: str, flags: int, times: int) -> bool:
    """The same key `times` times with the modifiers held throughout (Shift+Left to select backwards)."""
    code = kVK[key]
    try:
        src = _source()

        def post(vk: int, down: bool, fl: int):
            ev = Quartz.CGEventCreateKeyboardEvent(src, vk, down)
            Quartz.CGEventSetFlags(ev, fl)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGEventSourceUserData, _PARROT_TAG)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

        held = 0
        mods = [(f, vk) for f, vk in _MOD_KEYS if flags & f]
        for f, vk in mods:
            held |= f
            post(vk, True, held)
        try:
            for i in range(times):
                post(code, True, flags)
                post(code, False, flags)
                if i % 20 == 19:
                    time.sleep(0.004)              # a flood of key events gets dropped by some apps
        finally:
            for f, vk in reversed(mods):
                held &= ~f
                post(vk, False, held)
        return True
    except Exception as e:
        log.warning("key event failed: %s", e)
        return False


def type_unicode(text: str) -> bool:
    """Type text as keystrokes (no pasteboard), 16 UTF-16 units per event."""
    try:
        src = _source()
        text = text.replace("\r\n", "\n")
        for part in re.split(r"(\n)", text):
            if part == "\n":
                send_key("return")
                continue
            for i in range(0, len(part), 16):
                chunk = part[i:i + 16]
                for is_down in (True, False):
                    ev = Quartz.CGEventCreateKeyboardEvent(src, 0, is_down)
                    Quartz.CGEventKeyboardSetUnicodeString(ev, len(chunk.encode("utf-16-le")) // 2, chunk)
                    Quartz.CGEventSetFlags(ev, 0)
                    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
                time.sleep(0.004)
        return True
    except Exception as e:
        log.warning("typing failed: %s", e)
        return False


def modifiers_down() -> bool:
    try:
        return bool(Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState) & _MODS)
    except Exception:
        return False


def wait_for_hands_off(timeout: float = 3.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not modifiers_down():
            return True
        time.sleep(0.02)
    return False


# --------------------------------------------------------------------------- pasteboard
def _on_main(fn):
    """AppKit objects (NSPasteboard, NSWorkspace) are only safe on the main thread: run the call there."""
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **k):
        from parrot.qtutil import call_on_main
        try:
            return call_on_main(lambda: fn(*a, **k), wait=True, timeout=3.0)
        except TimeoutError:
            log.warning("%s: the UI thread is busy", fn.__name__)
            return None
    return wrapper


def _pb():
    return AppKit.NSPasteboard.generalPasteboard()


@_on_main
def change_count() -> int:
    return int(_pb().changeCount())


@_on_main
def get_clipboard_text() -> str | None:
    try:
        s = _pb().stringForType_(AppKit.NSPasteboardTypeString)
        return str(s) if s is not None else None
    except Exception:
        return None


@_on_main
def set_clipboard_text(text: str, html: str | None = None, private: bool = False) -> bool:
    """`private`: the text is there only for Parrot to paste. It is marked the way clipboard managers agree on
    (nspasteboard.org), so they do not keep dictated text in their history."""
    try:
        pb = _pb()
        pb.clearContents()
        item = AppKit.NSPasteboardItem.alloc().init()
        item.setString_forType_(text, AppKit.NSPasteboardTypeString)
        if html:
            item.setString_forType_(html, AppKit.NSPasteboardTypeHTML)
        if private:
            for marker in ("org.nspasteboard.TransientType", "org.nspasteboard.AutoGeneratedType"):
                item.setString_forType_("", marker)
        return bool(pb.writeObjects_([item]))
    except Exception as e:
        log.warning("pasteboard write failed: %s", e)
        return False


@_on_main
def save_pasteboard() -> list:
    """Deep copy of every item and type on the pasteboard (text, rich text, images, files)."""
    saved = []
    try:
        for item in _pb().pasteboardItems() or []:
            entry = {}
            for t in item.types() or []:
                data = item.dataForType_(t)
                if data is not None:
                    entry[str(t)] = data
            if entry:
                saved.append(entry)
    except Exception as e:
        log.info("pasteboard save failed: %s", e)
    return saved


@_on_main
def restore_pasteboard(saved: list) -> None:
    if not saved:
        return
    try:
        pb = _pb()
        pb.clearContents()
        items = []
        for entry in saved:
            item = AppKit.NSPasteboardItem.alloc().init()
            for t, data in entry.items():
                item.setData_forType_(data, t)
            items.append(item)
        pb.writeObjects_(items)
    except Exception as e:
        log.info("pasteboard restore failed: %s", e)


# --------------------------------------------------------------------------- foreground
def window_info(pid: int) -> tuple[int, tuple[float, float, float, float] | None, str]:
    """(CGWindowID, bounds in top-left points, title) of the app's frontmost normal window."""
    try:
        infos = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID) or []
        for w in infos:
            if int(w.get(Quartz.kCGWindowOwnerPID, -1)) == pid and int(w.get(Quartz.kCGWindowLayer, 1)) == 0:
                b = w.get(Quartz.kCGWindowBounds) or {}
                bounds = (float(b.get("X", 0)), float(b.get("Y", 0)), float(b.get("Width", 0)),
                          float(b.get("Height", 0)))
                return int(w.get(Quartz.kCGWindowNumber, 0)), bounds, str(w.get(Quartz.kCGWindowName) or "")
    except Exception as e:
        log.debug("window list failed: %s", e)
    return 0, None, ""


_front_lock = threading.Lock()
_front: tuple = (0, "", "")          # (pid, name, bundle id) of the frontmost app, refreshed on the main thread


def refresh_front() -> None:
    """Read the frontmost app. NSWorkspace is main-thread only: call this from the UI thread (a timer does)."""
    global _front
    try:
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        value = (int(app.processIdentifier()), str(app.localizedName() or ""), str(app.bundleIdentifier() or "")) \
            if app is not None else (0, "", "")
    except Exception:
        return
    with _front_lock:
        _front = value


def _is_main_thread() -> bool:
    try:
        import Foundation
        return bool(Foundation.NSThread.isMainThread())
    except Exception:
        return threading.current_thread() is threading.main_thread()


def foreground_app() -> AppContext:
    """The app in front. Safe on any thread: the app identity comes from the main-thread cache, the window
    title and id from Accessibility / CoreGraphics (both thread-safe)."""
    if _is_main_thread():
        refresh_front()
    with _front_lock:
        pid, name, bundle = _front
    if not pid:
        return AppContext()
    title = ax.focused_window_title(pid) if ax.trusted() else ""
    wid, bounds, cg_title = window_info(pid)
    return AppContext(process=name.lower(), title=title or cg_title, bundle_id=bundle, name=name, pid=pid,
                      window=wid, extra={"bounds": bounds})


# --------------------------------------------------------------------------- selection & insertion
def get_selected_text(pid: int | None = None, timeout: float = 0.8) -> str:
    """The selected text: read through Accessibility, else with ⌘C (the pasteboard is put back)."""
    if ax.trusted():
        el = ax.focused_element(pid)
        sel = ax.selected_text(el)
        if sel:
            return sel
        if el is not None and sel == "" and ax.role(el) in ("AXTextField", "AXTextArea"):
            return ""                       # a native text field that says "nothing selected"
    wait_for_hands_off()
    saved = save_pasteboard()
    before = change_count()
    if not send_key("c", CMD):
        return ""
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        if change_count() != before:
            time.sleep(0.03)
            text = get_clipboard_text() or ""
            break
        time.sleep(0.02)
    if text:
        restore_pasteboard(saved)
    return text


def _caret_xy(pid):
    el = ax.focused_element(pid)
    r = ax.caret_rect(el) if el is not None else None
    return (round(r[0]), round(r[1])) if r else None


def with_leading_space(text: str, before: str | None, terminal: bool = False) -> str:
    """Dictating right after existing text ("...Third line.|") must not glue words together: add the space a
    person would type. `before` is the character before the caret (None = unknown: leave the text alone)."""
    if not before or not text or terminal or text[0].isspace():
        return text
    if before.isspace() or before in "([{<\"'“‘/\\@#$-_":
        return text
    if text[0] in ".,;:!?)]}%":
        return text                                   # punctuation attaches to the word before it
    return " " + text


def insert_text(text: str, restore: bool = True, verify: bool = True, ctx: AppContext | None = None) -> str:
    if not text:
        return InsertResult.OK
    pid = ctx.pid if ctx else None
    trusted = ax.trusted()
    el = ax.focused_element(pid) if trusted else None
    before_ch = ax.char_before_caret(el) if el is not None else None
    text = with_leading_space(text, before_ch, terminal=bool(ctx and "terminal" in ctx.categories))
    log.debug("insert: char before caret %r", before_ch)
    # 1) Native text fields: set the text directly (no pasteboard, no key events).
    if trusted and "\n" not in text:
        if el is not None and ax.role(el) in ("AXTextField", "AXTextArea", "AXComboBox") and \
                not (ctx and ("browser" in ctx.categories or "chat" in ctx.categories)):
            before_val = ax.value(el)
            was_selected = ax.selected_text(el)
            if ax.set_selected_text(el, text):
                after_val = ax.value(el)
                # An unchanged field normally means the app ignored the request. But replacing a selection
                # with the very same text also leaves it unchanged: that worked, and pasting on top of it
                # would add the text a second time.
                if before_val is None or after_val is None or after_val != before_val or was_selected == text:
                    log.info("insert: AX set-selected-text (%d chars)", len(text))
                    return InsertResult.OK
    # 2) Pasteboard + ⌘V.
    html = text_to_html(text) if ("\n" in text and ctx is not None and
                                   wants_html(ctx.key, ctx.categories, ctx.title)) else None
    saved = save_pasteboard() if restore else []
    if not set_clipboard_text(text, html, private=True):
        return InsertResult.FAILED
    ours = change_count()
    if not trusted:
        log.info("insert: no Accessibility permission; text left on the pasteboard")
        return InsertResult.NO_PERMISSION
    hands_off = wait_for_hands_off()
    before = _caret_xy(pid) if verify else None
    ok = send_key("v", CMD)
    after = None
    if verify and before is not None:
        time.sleep(0.25)
        after = _caret_xy(pid)
    confirmed = before is None or after is None or after != before
    log.info("paste: hands_off=%s posted=%s caret %s->%s confirmed=%s chars=%d", hands_off, ok, before, after,
             confirmed, len(text))
    if not ok:
        return InsertResult.FAILED
    if not confirmed:
        return InsertResult.UNCONFIRMED
    if restore and saved:
        def _restore():
            if change_count() == ours:            # never overwrite something the user copied since
                restore_pasteboard(saved)
        threading.Timer(1.0, _restore).start()
    return InsertResult.OK


def paste_plain(text: str) -> bool:
    if not set_clipboard_text(text, private=True):
        return False
    wait_for_hands_off()
    return send_key("v", CMD)
