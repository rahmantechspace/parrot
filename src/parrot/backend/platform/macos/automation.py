"""macOS app automation: Excel (AppleScript), @mention people pickers (Accessibility), window capture.

Same safety rules as on Windows: Excel is read and selected through its own scripting interface (no ⌘C),
a mention suggestion is picked with AXPress like a click (never Return, which would send a Teams message),
and only ONE window is captured, only when the user asks about their screen.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import time

from parrot import logs
from parrot.backend.integrations.mentions import best_match, candidate_name
from parrot.backend.integrations.sheets import col_to_idx, idx_to_col, to_tsv
from parrot.backend.platform.macos import ax
from parrot.logs import said

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- AppleScript
def osascript(script: str, timeout: float = 6.0) -> str | None:
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        log.info("osascript failed: %s", e)
        return None
    if r.returncode != 0:
        # AppleScript quotes the value it choked on, and that can be the user's cells: "Can't set item 5 of
        # {...} to {{"Q3 revenue", ...}}". The log gets the error number; the words only in a debugging run.
        err = (r.stderr or "").strip()
        number = re.search(r"\((-?\d+)\)\s*$", err)
        log.info("osascript error %s%s", number.group(1) if number else "(no number)",
                 ": " + err[:200] if logs.verbose() else "")
        return None
    return r.stdout.rstrip("\n")


# A cell may hold a line break (Alt+Enter) or a tab, so cells and rows are not separated by those: cells by the
# "unit separator" character (31), rows by the "record separator" (30), which no cell contains.
_CELL_END, _ROW_END = "\x1f", "\x1e"
_READ_VALUES = r'''
set cellEnd to (ASCII character 31)
set rowEnd to (ASCII character 30)
set AppleScript's text item delimiters to ""
set out to addr & rowEnd
if class of v is list then
    repeat with r in v
        set cells to {}
        if class of r is list then
            repeat with c in r
                set end of cells to (c as text)
            end repeat
        else
            set end of cells to (r as text)
        end if
        set AppleScript's text item delimiters to cellEnd
        set out to out & (cells as text) & rowEnd
    end repeat
else
    set out to out & (v as text) & rowEnd
end if
return out
'''
_READ_SELECTION = r'''
tell application "Microsoft Excel"
    set sel to selection
    set addr to get address sel
    set v to value of sel
end tell
''' + _READ_VALUES


def parse_selection(out: str) -> tuple[list[list[str]], str]:
    """What `_READ_SELECTION` returned -> (rows of cells, the address of the top-left cell)."""
    records = out.split(_ROW_END)
    addr = records[0].split(":")[0].replace("$", "").strip()
    rows = [[_norm_cell(c) for c in rec.split(_CELL_END)] for rec in records[1:]]
    while rows and not any(c.strip() for c in rows[-1]):
        rows.pop()
    return rows, addr


def _norm_cell(s: str) -> str:
    s = s.replace("\r", " ").replace("\n", " ").replace("\t", " ")    # one cell stays one cell in the table
    m = re.fullmatch(r"(-?\d+)\.0", s)
    return m.group(1) if m else s


class ExcelScript:
    """Microsoft Excel for Mac through AppleScript (macOS asks once for Automation permission)."""

    MAX_ROWS = 500
    MAX_COLS = 50

    def select_data(self) -> str | None:
        out = osascript('tell application "Microsoft Excel"\n'
                        'set r to used range of active sheet\n'
                        'set n to (count rows of r) * (count columns of r)\n'
                        'if (count rows of r) > 500 or (count columns of r) > 50 or n < 2 then return ""\n'
                        'select r\n'
                        'return get address r\n'
                        'end tell')
        if not out:
            return None
        return out.split(":")[0].replace("$", "")

    def read_selection(self) -> tuple[str, str] | None:
        out = osascript(_READ_SELECTION, timeout=10)
        if not out:
            return None
        rows, addr = parse_selection(out)
        return (to_tsv(rows), addr) if rows else None

    def select(self, address: str) -> bool:
        if not re.fullmatch(r"\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?", address or ""):
            return False
        return osascript(f'tell application "Microsoft Excel" to select range "{address}" of active sheet') \
            is not None

    def write(self, top_left: str, rows: list) -> bool:
        """Put a block of values / formulas into the sheet starting at top_left, through Excel itself: no
        clipboard, no key events, and it lands in exactly those cells whatever is selected at the time.
        Strings that start with "=" become live formulas; numbers become numbers."""
        addr = block_address(top_left, rows)
        if addr is None:
            return False
        lit = "{" + ", ".join("{" + ", ".join(_as_literal(c) for c in r) + "}" for r in rows) + "}"
        out = osascript('tell application "Microsoft Excel"\n'
                        f'set formula of range "{addr}" of active sheet to {lit}\n'
                        f'select range "{addr}" of active sheet\n'
                        'return "ok"\nend tell', timeout=20)
        return out == "ok"


def block_address(top_left: str, rows: list) -> str | None:
    """"B3" + a 2-D block -> "B3:D7" (None for an empty block or a bad address)."""
    m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)", (top_left or "").strip())
    if not m or not rows or not any(rows):
        return None
    width = max(len(r) for r in rows)
    if width == 0 or len(rows) > ExcelScript.MAX_ROWS or width > ExcelScript.MAX_COLS:
        return None
    c0, r0 = col_to_idx(m.group(1).upper()), int(m.group(2))
    return f"{idx_to_col(c0)}{r0}:{idx_to_col(c0 + width - 1)}{r0 + len(rows) - 1}"


def _as_literal(cell) -> str:
    s = "" if cell is None else str(cell)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# --------------------------------------------------------------------------- mentions
_ITEM_ROLES = {"AXRow", "AXMenuItem", "AXCell", "AXStaticText", "AXGroup", "AXButton", "AXListItem"}


class AxPicker:
    """Finds a people-picker suggestion that appeared after "@" was typed and presses it (like a click)."""

    TIMEOUT_S = 2.5
    STABLE_S = 0.3
    MAX_NODES = 5000
    MAX_DEPTH = 45

    def __init__(self, pid: int):
        self.pid = pid
        self.root = ax.attr(ax.app_element(pid), "AXFocusedWindow") if pid else None

    @property
    def available(self) -> bool:
        return self.root is not None

    def _items(self):
        out, stack, seen = [], [(self.root, 0)], 0
        deadline = time.time() + 1.2
        while stack and seen < self.MAX_NODES and time.time() < deadline:
            el, depth = stack.pop()
            seen += 1
            r = ax.role(el)
            desc = str(ax.attr(el, "AXRoleDescription") or "").lower()
            if r in _ITEM_ROLES and ("option" in desc or "menu item" in desc or r in ("AXRow", "AXMenuItem")):
                name = ax.label(el)
                if name:
                    out.append((hash(el), name, el))
                    continue
            if depth < self.MAX_DEPTH:
                stack.extend((c, depth + 1) for c in ax.children(el))
        return out

    def snapshot(self):
        try:
            return {(rid, nm) for rid, nm, _ in self._items()}
        except Exception:
            return set()

    def pick(self, name: str, before) -> bool:
        if self.root is None:
            return False
        end = time.time() + self.TIMEOUT_S
        last, stable_since, fresh = None, 0.0, []
        while time.time() < end:
            fresh = [(rid, nm, el) for rid, nm, el in self._items() if (rid, nm) not in before]
            ids = tuple(nm for _, nm, _ in fresh)
            if fresh and ids == last:
                if time.time() - stable_since >= self.STABLE_S:
                    break
            else:
                last, stable_since = ids, time.time()
            time.sleep(0.1)
        if not fresh:
            log.info("mentions: no suggestions appeared for %s", said(name))
            return False
        i = best_match(name, [nm for _, nm, _ in fresh])
        if i is None:
            log.info("mentions: no suggestion clearly matches %s", said(name))
            return False
        _, label, el = fresh[i]
        for action in ("AXPress", "AXPick", "AXConfirm"):
            if action in ax.actions(el) and ax.press(el, action):
                log.info("mentions: picked %s via %s", said(candidate_name(label), 40), action)
                time.sleep(0.15)
                return True
        log.info("mentions: suggestion can't be pressed - left as text")
        return False


# --------------------------------------------------------------------------- capture
def capture_window(window_id: int, max_side: int = 1600):
    """One window as a PIL image (needs the Screen Recording permission), or None."""
    if not window_id:
        return None
    from PIL import Image

    from parrot.backend.vision.imaging import downscale, is_blank
    fd, path = tempfile.mkstemp(suffix=".png", prefix="parrot-")
    os.close(fd)
    try:
        r = subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-l", str(window_id), path],
                           capture_output=True, timeout=8)
        if r.returncode != 0 or os.path.getsize(path) == 0:
            return None
        img = Image.open(path)
        img.load()
        img = img.convert("RGB")
        if is_blank(img):
            return None
        return downscale(img, max_side)
    except Exception as e:
        log.info("capture failed: %s", e)
        return None
    finally:
        try:
            os.remove(path)          # the screenshot never stays on disk
        except OSError:
            pass


# --------------------------------------------------------------------------- reading text
_TEXT_ROLES = {"AXStaticText", "AXTextArea", "AXTextField", "AXHeading", "AXLink", "AXCell"}


def window_text(pid: int, max_chars: int = 6000, time_budget: float = 0.8) -> str:
    """Visible text of the app's focused window, top to bottom (best effort, bounded in time and size)."""
    root = ax.attr(ax.app_element(pid), "AXFocusedWindow") if pid else None
    if root is None:
        return ""
    out, total, stack = [], 0, [root]
    deadline = time.time() + time_budget
    seen = 0
    while stack and total < max_chars and time.time() < deadline and seen < 6000:
        el = stack.pop(0)
        seen += 1
        r = ax.role(el)
        if r in _TEXT_ROLES:
            v = ax.attr(el, "AXValue")
            if not isinstance(v, str) or not v.strip():
                v = ax.attr(el, "AXTitle") or ax.attr(el, "AXDescription")
            if isinstance(v, str) and v.strip() and (not out or out[-1] != v.strip()):
                out.append(v.strip())
                total += len(v)
            if r == "AXStaticText":
                continue
        stack.extend(ax.children(el))
    return "\n".join(out)[:max_chars]


# --------------------------------------------------------------------------- apps
APP_ALIASES = {
    "teams": "Microsoft Teams", "outlook": "Microsoft Outlook", "word": "Microsoft Word", "excel": "Microsoft Excel",
    "powerpoint": "Microsoft PowerPoint", "onenote": "Microsoft OneNote", "chrome": "Google Chrome",
    "edge": "Microsoft Edge", "vs code": "Visual Studio Code", "vscode": "Visual Studio Code",
    "code": "Visual Studio Code", "settings": "System Settings", "system preferences": "System Settings",
    "terminal": "Terminal", "iterm": "iTerm", "whatsapp": "WhatsApp", "calendar": "Calendar", "mail": "Mail",
    "notes": "Notes", "music": "Music", "spotify": "Spotify", "zoom": "zoom.us", "finder": "Finder",
}
_APP_DIRS = ("/Applications", "/System/Applications", "/System/Applications/Utilities",
             os.path.expanduser("~/Applications"), "/Applications/Utilities")


def find_app(name: str) -> str | None:
    """Path of the installed .app whose name best matches the spoken name, or None."""
    from difflib import SequenceMatcher
    want = APP_ALIASES.get(name.strip().lower(), name).strip().lower()
    best, score = None, 0.0
    for d in _APP_DIRS:
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        for e in entries:
            if not e.endswith(".app"):
                continue
            n = e[:-4].lower()
            s = 1.0 if n == want else 0.92 if n.startswith(want) or want in n.split() else \
                SequenceMatcher(None, want, n).ratio()
            if s > score:
                best, score = os.path.join(d, e), s
    return best if score >= 0.8 else None
