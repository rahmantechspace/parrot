"""Global shortcuts on macOS via Carbon's RegisterEventHotKey.

Like RegisterHotKey on Windows this is not a keyboard hook: macOS tells Parrot only about its own exact key
combinations, every other keystroke is never seen, and no Input Monitoring permission is needed. The system
also reports when the key is released, which is how hold-to-talk works.

Carbon wants registrations made on the main thread; requests from other threads are marshalled there.
"""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Callable

from parrot.backend.platform.base import HotkeyBackend
from parrot.backend.platform.hotkeys import HotkeyError, format_combo, parse_combo
from parrot.qtutil import call_on_main

log = logging.getLogger(__name__)

_carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")


def _fourcc(s: str) -> int:
    return int.from_bytes(s.encode("ascii"), "big")


class EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

_carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
_carbon.InstallEventHandler.argtypes = [ctypes.c_void_p, _HANDLER, ctypes.c_uint32, ctypes.POINTER(EventTypeSpec),
                                        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_carbon.InstallEventHandler.restype = ctypes.c_int32
_carbon.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, EventHotKeyID, ctypes.c_void_p,
                                        ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
_carbon.RegisterEventHotKey.restype = ctypes.c_int32
_carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
_carbon.UnregisterEventHotKey.restype = ctypes.c_int32
_carbon.GetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                      ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
_carbon.GetEventParameter.restype = ctypes.c_int32
_carbon.GetEventKind.argtypes = [ctypes.c_void_p]
_carbon.GetEventKind.restype = ctypes.c_uint32

kEventClassKeyboard = _fourcc("keyb")
kEventHotKeyPressed, kEventHotKeyReleased = 5, 6
kEventParamDirectObject = _fourcc("----")
typeEventHotKeyID = _fourcc("hkid")
SIGNATURE = _fourcc("PRRT")
eventHotKeyExistsErr = -9878

MOD_FLAGS = {"cmd": 1 << 8, "shift": 1 << 9, "alt": 1 << 11, "ctrl": 1 << 12}

KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    "enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "delete": 117, "insert": 114,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64, "f18": 79, "f19": 80,
    "f20": 90,
}


def to_native(combo: str, allow_bare: bool = False) -> tuple[int, int]:
    mods, key = parse_combo(combo, allow_bare=allow_bare)
    if "win" in mods:
        raise HotkeyError("There's no Windows key on a Mac")
    if key not in KEYCODES:
        raise HotkeyError(f"The key '{key}' can't be used on a Mac")
    flags = 0
    for m in mods:
        flags |= MOD_FLAGS[m]
    return flags, KEYCODES[key]


class MacHotkeys(HotkeyBackend):
    def __init__(self):
        self._on_down: Callable[[str], None] = lambda n: None
        self._on_up: Callable[[str], None] = lambda n: None
        self._installed = False
        self._handler_ref = ctypes.c_void_p()
        self._proc = _HANDLER(self._handle)          # keep a reference: Carbon calls it
        self._refs: dict[str, ctypes.c_void_p] = {}
        self._names: dict[int, str] = {}
        self._next_id = 1

    def start(self, on_down, on_up):
        self._on_down, self._on_up = on_down, on_up
        call_on_main(self._install, wait=True)

    def _install(self):
        if self._installed:
            return
        specs = (EventTypeSpec * 2)(EventTypeSpec(kEventClassKeyboard, kEventHotKeyPressed),
                                    EventTypeSpec(kEventClassKeyboard, kEventHotKeyReleased))
        err = _carbon.InstallEventHandler(_carbon.GetApplicationEventTarget(), self._proc, 2, specs, None,
                                          ctypes.byref(self._handler_ref))
        if err:
            log.error("hotkeys: InstallEventHandler failed (%d)", err)
            return
        self._installed = True

    def stop(self):
        try:
            call_on_main(self._unregister_all, wait=True)
        except Exception:
            log.debug("unregistering the shortcuts failed", exc_info=True)

    def _unregister_all(self):
        for ref in self._refs.values():
            _carbon.UnregisterEventHotKey(ref)
        self._refs.clear()
        self._names.clear()

    def register(self, name: str, combo: str, allow_bare: bool = False) -> str | None:
        try:
            mods, code = to_native(combo, allow_bare=allow_bare)
        except HotkeyError as e:
            return str(e)
        try:
            return call_on_main(lambda: self._register(name, combo, mods, code), wait=True)
        except Exception as e:
            return f"Couldn't set the shortcut ({e})"

    def _register(self, name, combo, mods, code) -> str | None:
        self._unregister(name)
        hid = self._next_id
        self._next_id += 1
        ref = ctypes.c_void_p()
        err = _carbon.RegisterEventHotKey(code, mods, EventHotKeyID(SIGNATURE, hid),
                                          _carbon.GetApplicationEventTarget(), 0, ctypes.byref(ref))
        if err:
            if err == eventHotKeyExistsErr:
                return f"{format_combo(combo)} is already used by another app. Pick a different shortcut."
            return f"macOS refused {format_combo(combo)} (error {err}). Pick a different shortcut."
        self._refs[name] = ref
        self._names[hid] = name
        return None

    def unregister(self, name: str) -> None:
        try:
            call_on_main(lambda: self._unregister(name), wait=True)
        except Exception:
            log.debug("unregistering a shortcut failed", exc_info=True)

    def _unregister(self, name):
        ref = self._refs.pop(name, None)
        if ref is not None:
            _carbon.UnregisterEventHotKey(ref)
            for k, v in list(self._names.items()):
                if v == name:
                    del self._names[k]

    def _handle(self, _call_ref, event, _user):
        try:
            hk = EventHotKeyID()
            if _carbon.GetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID, None,
                                         ctypes.sizeof(hk), None, ctypes.byref(hk)) == 0 and hk.signature == SIGNATURE:
                name = self._names.get(hk.id)
                if name:
                    kind = _carbon.GetEventKind(event)
                    (self._on_down if kind == kEventHotKeyPressed else self._on_up)(name)
        except Exception:
            log.exception("hotkey handler failed")
        return 0
