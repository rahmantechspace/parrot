"""Windows: foreground app, clipboard (text + HTML) and text insertion with SendInput.

Parrot never sends synthetic key-ups for keys the user is holding (that can flip keyboard layouts or leave
modifiers stuck); it waits until the user's hands are off the modifier keys before pasting, and every paste
is verified by watching the caret move.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import re
import threading
import time

import psutil
import win32clipboard
import win32con

from parrot.apps import AppContext
from parrot.backend.core.richtext import cf_html_bytes, text_to_html, wants_html
from parrot.backend.platform.base import InsertResult

log = logging.getLogger(__name__)
# Private handle: other modules set argtypes on the shared windll.user32, which must not clash here.
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.windll.kernel32
advapi32 = ctypes.windll.advapi32

# ---------------------------------------------------------------- SendInput
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN, VK_RETURN = 0x11, 0x10, 0x12, 0x5B, 0x5C, 0x0D
VK_BACK, VK_TAB, VK_ESCAPE, VK_END, VK_HOME, VK_DELETE = 0x08, 0x09, 0x1B, 0x23, 0x24, 0x2E
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT

PARROT_TAG = 0x50415252  # 'PARR' marks our own synthetic input in dwExtraInfo

# Logical key actions (voice commands) -> chords of virtual keys. Never Alt or Win.
KEY_ACTIONS = {
    "enter": (VK_RETURN,), "shift_enter": (VK_SHIFT, VK_RETURN),
    "undo": (VK_CONTROL, ord("Z")), "redo": (VK_CONTROL, ord("Y")), "select_all": (VK_CONTROL, ord("A")),
    "copy": (VK_CONTROL, ord("C")), "paste": (VK_CONTROL, ord("V")), "cut": (VK_CONTROL, ord("X")),
    "delete_word": (VK_CONTROL, VK_BACK), "tab": (VK_TAB,), "escape": (VK_ESCAPE,),
    "doc_end": (VK_CONTROL, VK_END), "doc_start": (VK_CONTROL, VK_HOME), "delete": (VK_DELETE,),
}


def _key(vk=0, scan=0, flags=0):
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(vk, scan, flags, 0, PARROT_TAG)
    return inp


def _send(inputs):
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        log.warning("SendInput delivered %d/%d events (err %d)", sent, len(inputs), kernel32.GetLastError())
    return sent == len(inputs)


def send_shortcut(*vks):
    """Press and release a shortcut, e.g. send_shortcut(VK_CONTROL, ord('V'))."""
    downs = [_key(vk) for vk in vks]
    ups = [_key(vk, flags=KEYEVENTF_KEYUP) for vk in reversed(vks)]
    return _send(downs + ups)


def send_menu_mask():
    """An unassigned key (0xE8) while Alt is held turns "Alt tap" into "Alt+<nothing>" (no menu activation)."""
    _send([_key(0xE8), _key(0xE8, flags=KEYEVENTF_KEYUP)])


def type_unicode(text):
    """Type text directly (no clipboard) using Unicode key events."""
    events = []
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            events += [_key(VK_RETURN), _key(VK_RETURN, flags=KEYEVENTF_KEYUP)]
            continue
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):     # surrogate pairs become two units
            unit = int.from_bytes(data[i:i + 2], "little")
            events += [_key(0, unit, KEYEVENTF_UNICODE), _key(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return _send(events) if events else True


def key_is_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def modifiers_down():
    return any(key_is_down(vk) for vk in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN))


def wait_for_hands_off(timeout=3.0):
    """Wait until the user has released Ctrl/Alt/Shift/Win (so Ctrl+V isn't Ctrl+Alt+V)."""
    end = time.time() + timeout
    while time.time() < end:
        if not modifiers_down():
            return True
        time.sleep(0.02)
    return False


# --------------------------------------------------------------- foreground
def foreground_app() -> AppContext:
    hwnd = user32.GetForegroundWindow()
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    name = ""
    try:
        name = psutil.Process(pid.value).name().lower()
    except Exception:
        pass   # process gone or not readable: an empty name means an unknown app
    return AppContext(process=name, title=buf.value, name=name.removesuffix(".exe"), pid=pid.value,
                      window=int(hwnd or 0))


def _is_elevated_pid(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        token = wt.HANDLE()
        if not advapi32.OpenProcessToken(h, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return False
        try:
            elevated = wt.DWORD()
            size = wt.DWORD()
            advapi32.GetTokenInformation(token, 20, ctypes.byref(elevated), 4, ctypes.byref(size))  # TokenElevation
            return bool(elevated.value)
        finally:
            kernel32.CloseHandle(token)
    finally:
        kernel32.CloseHandle(h)


def cannot_type_into(hwnd):
    """True if Windows will block our input to this window (admin app while Parrot isn't)."""
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return _is_elevated_pid(pid.value) and not _is_elevated_pid(kernel32.GetCurrentProcessId())
    except Exception:
        return False


# ---------------------------------------------------------------- clipboard
def _open_clipboard(retries=20):
    for _ in range(retries):
        try:
            win32clipboard.OpenClipboard()
            return True
        except Exception:
            time.sleep(0.03)
    return False


def get_clipboard_text():
    """The clipboard's text, or None (no text, or the clipboard is busy). Never raises."""
    if not _open_clipboard():
        return None
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        return None
    except Exception as e:
        log.info("clipboard: could not read (%s)", e)
        return None
    finally:
        try:
            win32clipboard.CloseClipboard()
        except Exception:
            pass   # the clipboard was not open


_CF_HTML = None


def _cf_html():
    global _CF_HTML
    if _CF_HTML is None:
        _CF_HTML = win32clipboard.RegisterClipboardFormat("HTML Format")
    return _CF_HTML


def set_clipboard_text(text, html=None, attempts=5):
    """Put text (and optionally an HTML version, for rich editors) on the clipboard. Never raises.

    Right after a Ctrl+C, the source app (Excel especially) can still be finishing its own clipboard
    work and Windows refuses the write ("The handle is invalid"); a short retry gets through."""
    for attempt in range(attempts):
        if not _open_clipboard():
            return False
        try:
            win32clipboard.EmptyClipboard()
            if text is not None:
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            if html:
                win32clipboard.SetClipboardData(_cf_html(), cf_html_bytes(html))
            return True
        except Exception as e:
            if attempt == attempts - 1:
                log.warning("clipboard: could not write (%s)", e)
                return False
        finally:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                pass   # the clipboard was not open
        time.sleep(0.06 * (attempt + 1))
    return False


def clipboard_seq():
    return user32.GetClipboardSequenceNumber()


def get_selected_text(timeout=0.8):
    """Copy the current selection with Ctrl+C and put the user's clipboard back. Returns the text ("" if none)."""
    wait_for_hands_off()
    previous = get_clipboard_text()
    before = clipboard_seq()
    send_shortcut(VK_CONTROL, ord("C"))
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        if clipboard_seq() != before:
            time.sleep(0.03)
            text = get_clipboard_text() or ""
            break
        time.sleep(0.02)
    if text and previous is not None:
        set_clipboard_text(previous)            # Ctrl+C was only to read the selection
    return text


GUI_INMENUMODE, GUI_SYSTEMMENUMODE, GUI_POPUPMENUMODE = 0x4, 0x8, 0x10


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND),
                ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND),
                ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]


def _focus_state(hwnd):
    """(menu_mode: bool, focused control class) for the window's UI thread."""
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if not user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
        return False, ""
    cls = ctypes.create_unicode_buffer(64)
    if info.hwndFocus:
        user32.GetClassNameW(info.hwndFocus, cls, 64)
    return bool(info.flags & (GUI_INMENUMODE | GUI_SYSTEMMENUMODE | GUI_POPUPMENUMODE)), cls.value


def _rich_editor(focus_cls: str) -> bool:
    """Chromium / WebView2 editors (new Outlook, Teams, Gmail, Jira in a browser) take HTML paste."""
    return (focus_cls or "").startswith("Chrome_WidgetWin") or (focus_cls or "") == "Chrome_RenderWidgetHostHWND"


def _caret_now():
    try:
        from parrot.backend.platform.windows.caret import caret_position
        c = caret_position(timeout=0.12)
        return (c.x, c.y) if c and c.exact else None
    except Exception:
        return None


def insert_text(text, restore=True, verify=True, ctx: AppContext | None = None):
    """Paste `text` wherever the user's cursor is. Returns an InsertResult value.

    UNCONFIRMED means the paste could not be verified (the caret did not move):
    the text is then left on the clipboard so the user can press Ctrl+V.
    """
    if not text:
        return InsertResult.OK
    hwnd = user32.GetForegroundWindow()
    previous = get_clipboard_text() if restore else None
    html = None
    if "\n" in text:
        text = re.sub(r"\r?\n", "\r\n", text)          # Windows line ends: blank lines survive plain-text paste
        rich = _rich_editor(_focus_state(hwnd)[1])
        if ctx is not None:
            rich = rich or wants_html(ctx.key, ctx.categories, ctx.title)
        if rich:
            html = text_to_html(text)
    if not set_clipboard_text(text, html=html):
        log.warning("paste: could not set the clipboard")
        return InsertResult.FAILED
    if cannot_type_into(hwnd):
        log.info("paste: target runs as administrator; left text on clipboard")
        return InsertResult.BLOCKED
    hands_off = wait_for_hands_off()
    menu, focus_cls = _focus_state(hwnd)
    if menu:
        # e.g. an Alt tap left the app in menu mode, where Ctrl+V is ignored
        send_shortcut(VK_ESCAPE)
        time.sleep(0.08)
    before = _caret_now() if verify else None
    ours = clipboard_seq()
    ok = send_shortcut(VK_CONTROL, ord("V"))
    after = None
    if verify and before is not None:
        time.sleep(0.25)
        after = _caret_now()
    confirmed = before is None or after is None or after != before
    log.info("paste: focus=%s menu_mode=%s hands_off=%s sendinput=%s caret %s->%s confirmed=%s chars=%d",
             focus_cls, menu, hands_off, ok, before, after,
             "yes" if before and after else "unknown" if confirmed else "NO", len(text))
    if not ok:
        return InsertResult.FAILED
    if not confirmed:
        return InsertResult.UNCONFIRMED           # keep our text on the clipboard for a manual Ctrl+V
    if restore and previous is not None:
        # Browsers/Electron read the clipboard asynchronously - give them time,
        # and never overwrite something the user copied in the meantime.
        def _restore():
            if clipboard_seq() == ours:
                set_clipboard_text(previous)
        threading.Timer(1.0, _restore).start()
    return InsertResult.OK


def paste_plain(text: str) -> bool:
    """Paste a chunk without saving/restoring the clipboard (mentions insert several chunks in a row)."""
    if not set_clipboard_text(text):
        return False
    wait_for_hands_off()
    return send_shortcut(VK_CONTROL, ord("V"))
