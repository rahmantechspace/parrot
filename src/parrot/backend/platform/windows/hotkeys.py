"""Global shortcuts via the Windows RegisterHotKey API.

No keyboard hook is installed: Windows only notifies Parrot when one of its exact key combinations is pressed,
so every other keystroke goes straight to the user's apps untouched, and Parrot can never slow down or
swallow typing. Key release is detected by watching the main key's state after the press.

The hotkey thread owns the registrations (RegisterHotKey is per-thread) and runs a message loop; changes are
requested from other threads via posted messages.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import queue
import threading
from collections.abc import Callable

from parrot.backend.platform.base import HotkeyBackend
from parrot.backend.platform.hotkeys import HotkeyError, format_combo, parse_combo
from parrot.backend.platform.windows.input import key_is_down, send_menu_mask

log = logging.getLogger(__name__)
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
WM_APP_CMD = 0x8000 + 17
WM_QUIT = 0x0012

MOD_FLAGS = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN, "cmd": MOD_WIN}
VK = {
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "backspace": 0x08, "insert": 0x2D, "delete": 0x2E,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "pause": 0x13, "scrolllock": 0x91,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC,
    "[": 0xDB, "]": 0xDD,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 21)})
VK.update({chr(c): ord(chr(c).upper()) for c in range(ord("a"), ord("z") + 1)})
VK.update({str(d): 0x30 + d for d in range(10)})


def to_native(combo: str, allow_bare: bool = False) -> tuple[int, int]:
    mods, key = parse_combo(combo, allow_bare=allow_bare)
    flags = 0
    for m in mods:
        flags |= MOD_FLAGS[m]
    return flags, VK[key]


class WindowsHotkeys(HotkeyBackend):
    """Owns RegisterHotKey registrations on a dedicated message-loop thread."""

    def __init__(self):
        self._on_down: Callable[[str], None] = lambda n: None
        self._on_up: Callable[[str], None] = lambda n: None
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._requests: queue.Queue = queue.Queue()
        self._ids: dict[int, str] = {}
        self._mods: dict[int, int] = {}
        self._vks: dict[int, int] = {}
        self._held: dict[int, bool] = {}
        self._by_name: dict[str, int] = {}
        self._next_id = 1

    # ------------------------------------------------------------ lifecycle
    def start(self, on_down, on_up):
        self._on_down, self._on_up = on_down, on_up
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
            self._thread.start()
            self._ready.wait(3)

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def register(self, name, combo, allow_bare=False):
        return self._call("register_bare" if allow_bare else "register", name, combo)

    def unregister(self, name):
        self._call("unregister", name, None)

    def _call(self, op, name, combo):
        if not self._thread_id:
            return "Shortcut service isn't running"
        done = threading.Event()
        box: dict = {}
        self._requests.put((op, name, combo, done, box))
        user32.PostThreadMessageW(self._thread_id, WM_APP_CMD, 0, 0)
        if not done.wait(2):
            return "Shortcut service did not respond"
        return box.get("error")

    # ----------------------------------------------------------- the thread
    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # create the message queue
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                hid = msg.wParam
                name = self._ids.get(hid)
                # One notification per physical press: auto-repeat must not re-trigger.
                if self._held.get(hid):
                    continue
                self._held[hid] = True
                if self._mods.get(hid, 0) & (MOD_ALT | MOD_WIN):
                    try:
                        send_menu_mask()          # must happen while Alt/Win is still held
                    except Exception:
                        log.exception("menu mask failed")
                if name:
                    try:
                        self._on_down(name)
                    except Exception:
                        log.exception("hotkey handler failed")
                threading.Thread(target=self._wait_release, args=(hid, name, self._vks.get(hid, 0)),
                                 daemon=True).start()
            elif msg.message == WM_APP_CMD:
                self._drain_requests()
        for hid in list(self._ids):
            user32.UnregisterHotKey(None, hid)

    def _wait_release(self, hid, name, vk):
        while vk and key_is_down(vk):
            threading.Event().wait(0.02)
        self._held[hid] = False
        if name:
            try:
                self._on_up(name)
            except Exception:
                log.exception("hotkey release handler failed")

    def _drain_requests(self):
        while True:
            try:
                op, name, combo, done, box = self._requests.get_nowait()
            except queue.Empty:
                return
            try:
                old = self._by_name.pop(name, None)
                if old is not None:
                    user32.UnregisterHotKey(None, old)
                    self._ids.pop(old, None)
                    self._mods.pop(old, None)
                if op in ("register", "register_bare"):
                    mods, vk = to_native(combo, allow_bare=op == "register_bare")
                    hid = self._next_id
                    self._next_id += 1
                    if not user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk):
                        box["error"] = (f"{format_combo(combo)} is already used by another app or Windows. "
                                        f"Pick a different shortcut.")
                    else:
                        self._ids[hid] = name
                        self._by_name[name] = hid
                        self._mods[hid] = mods
                        self._vks[hid] = vk
            except HotkeyError as e:
                box["error"] = str(e)
            except Exception as e:  # pragma: no cover - defensive
                box["error"] = str(e)
            finally:
                done.set()
