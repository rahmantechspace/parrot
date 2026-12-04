"""Shortcut strings ("ctrl+shift+space"): parsing, the rules for user-chosen shortcuts, display.

Modifier names: ctrl, alt (= Option on macOS), shift, cmd (macOS Command), win (Windows key).
"""

from __future__ import annotations

import sys

MODIFIERS = {"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt", "shift": "shift",
             "cmd": "cmd", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "win", "windows": "win"}
NAMED_KEYS = {"space", "enter", "return", "tab", "esc", "escape", "backspace", "delete", "insert", "home", "end",
              "pageup", "pagedown", "pause", "scrolllock", "up", "down", "left", "right",
              "`", "-", "=", ";", "'", ",", ".", "/", "\\", "[", "]"}
NAMED_KEYS |= {f"f{i}" for i in range(1, 21)}
NAMED_KEYS |= {chr(c) for c in range(ord("a"), ord("z") + 1)}
NAMED_KEYS |= {str(d) for d in range(10)}
ALIASES = {"return": "enter", "escape": "esc"}
FUNCTION_KEYS = {f"f{i}" for i in range(1, 21)} | {"pause", "scrolllock", "insert"}


class HotkeyError(ValueError):
    pass


def parse_combo(combo: str, allow_bare: bool = False) -> tuple[frozenset, str]:
    """'ctrl+shift+space' -> ({'ctrl','shift'}, 'space').
    allow_bare: Parrot's own temporary keys (Esc while listening) may be a single key."""
    parts = [p.strip().lower() for p in (combo or "").replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise HotkeyError("Empty shortcut")
    mods, key = set(), None
    for p in parts:
        if p in MODIFIERS:
            mods.add(MODIFIERS[p])
        elif p in NAMED_KEYS:
            if key is not None:
                raise HotkeyError("Use one main key plus modifiers")
            key = ALIASES.get(p, p)
        else:
            raise HotkeyError(f"Unknown key '{p}'")
    if key is None:
        raise HotkeyError("Add a main key (e.g. Space), not only modifiers")
    if not mods and key not in FUNCTION_KEYS and not allow_bare:
        keys = "Ctrl, Option, Shift…" if sys.platform == "darwin" else "Ctrl, Shift…"
        raise HotkeyError(f"Add a modifier ({keys}) so normal typing isn't affected")
    return frozenset(mods), key


_MAC_INPUT_SOURCE_KEYS = {(frozenset({"ctrl"}), "space"): ("60", "Select the previous input source"),
                          (frozenset({"ctrl", "alt"}), "space"): ("61", "Select next source in Input menu")}


def mac_input_source_shortcut(mods, key: str) -> str | None:
    """macOS keeps two shortcuts for switching keyboard languages (Ctrl+Space, Ctrl+Option+Space). While one
    is switched on, macOS takes the keys before Parrot sees them. -> its name in System Settings when this
    combination is one of them and switched on (or its state cannot be read), else None."""
    entry = _MAC_INPUT_SOURCE_KEYS.get((frozenset(mods), key))
    if entry is None:
        return None
    number, name = entry
    try:
        from Foundation import NSUserDefaults
        keys = NSUserDefaults.alloc().initWithSuiteName_("com.apple.symbolichotkeys").dictionaryForKey_(
            "AppleSymbolicHotKeys") or {}
        state = keys.get(number)
        return name if state is None or bool(state.get("enabled", True)) else None
    except Exception:
        return name                                   # unknown: the safe answer is "macOS uses it"


def check_user_shortcut(combo: str, platform: str = sys.platform, mac_taken=mac_input_source_shortcut) -> None:
    """Rules for shortcuts a user may pick. Raises HotkeyError with a friendly reason."""
    mods, key = parse_combo(combo)
    if platform == "win32":
        if "alt" in mods:
            raise HotkeyError("Shortcuts with Alt aren't allowed on Windows: Alt makes some apps jump to their menu "
                              "and the text doesn't get pasted. Try Ctrl + Space.")
        if "win" in mods or "cmd" in mods:
            raise HotkeyError("The Windows key is reserved by Windows. Try Ctrl + Space.")
    elif platform == "darwin":
        if "win" in mods:
            raise HotkeyError("There's no Windows key on a Mac. Try Option + Space.")
        if mods == {"cmd"} and key in {"space", "tab", "q", "w", "h", "m", "c", "v", "x", "z", "a"}:
            raise HotkeyError("macOS uses that shortcut already. Try Option + Space.")
        taken = mac_taken(mods, key)
        if taken:
            raise HotkeyError(f"macOS uses {format_combo(combo, 'darwin')} to switch keyboard languages. To free it, "
                              f"open System Settings, Keyboard, Keyboard Shortcuts, Input Sources and untick "
                              f"\"{taken}\". Or try Option + Space.")


_MAC_SYMBOLS = {"ctrl": "⌃", "alt": "⌥", "shift": "⇧", "cmd": "⌘"}
_ORDER = ("ctrl", "alt", "shift", "cmd", "win")


def format_combo(combo: str, platform: str = sys.platform) -> str:
    """'alt+shift+space' -> '⌥⇧Space' on macOS, 'Alt+Shift+Space' elsewhere."""
    try:
        mods, key = parse_combo(combo, allow_bare=True)
    except HotkeyError:
        return combo or ""
    k = key.upper() if len(key) == 1 or (key.startswith("f") and key[1:].isdigit()) else key.capitalize()
    k = {"Esc": "Esc", "Pageup": "Page Up", "Pagedown": "Page Down"}.get(k, k)
    ordered = [m for m in _ORDER if m in mods]
    if platform == "darwin":
        return "".join(_MAC_SYMBOLS.get(m, m) for m in ordered) + k
    names = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "cmd": "Win", "win": "Win"}
    return "+".join([names[m] for m in ordered] + [k])
