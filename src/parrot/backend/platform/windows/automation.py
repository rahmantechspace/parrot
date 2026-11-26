"""Windows app automation: @mention people pickers (UI Automation) and Excel (COM).

Both act like a person clicking, never with key presses that could have side effects: a mention is picked
with the suggestion's Invoke/Select pattern (never Enter, which would send a Teams message), and Excel cells
are read and selected through Excel's own object model (no Ctrl+C, so the clipboard stays free).
"""

from __future__ import annotations

import logging
import time

from parrot.backend.integrations.mentions import best_match, candidate_name
from parrot.backend.integrations.sheets import cell_str, to_tsv
from parrot.logs import said

log = logging.getLogger(__name__)


class UiaPicker:
    """Finds the app's people-picker suggestion with UI Automation and selects it without a key press."""

    LIST_ITEM = 50007
    TIMEOUT_S = 2.5
    STABLE_S = 0.3        # the suggestion list must stop changing before we choose

    def __init__(self, hwnd):
        from parrot.backend.platform.windows.caret import _UIA
        self.ctx = _UIA()
        self.hwnd = hwnd
        self.root = None
        if self.ctx.ok and hwnd:
            try:
                self.root = self.ctx.uia.ElementFromHandle(hwnd)
            except Exception as e:
                log.info("mentions: no UIA root (%s)", e)

    @property
    def available(self) -> bool:
        return self.root is not None

    def _items(self):
        if self.root is None:
            return []
        mod, uia = self.ctx.mod, self.ctx.uia
        cond = uia.CreatePropertyCondition(mod.UIA_ControlTypePropertyId, self.LIST_ITEM)
        found = self.root.FindAll(mod.TreeScope_Descendants, cond)
        out = []
        for i in range(found.Length if found else 0):
            el = found.GetElement(i)
            try:
                out.append((tuple(el.GetRuntimeId()), el.CurrentName or "", el))
            except Exception:
                continue
        return out

    def snapshot(self):
        try:
            return {rid for rid, _, _ in self._items()}
        except Exception:
            return set()

    def pick(self, name: str, before) -> bool:
        if self.root is None:
            return False
        end = time.time() + self.TIMEOUT_S
        last_ids, stable_since = None, 0.0
        fresh = []
        while time.time() < end:
            try:
                fresh = [(rid, nm, el) for rid, nm, el in self._items() if rid not in before and nm.strip()]
            except Exception as e:
                log.info("mentions: UIA search failed (%s)", e)
                return False
            ids = tuple(r for r, _, _ in fresh)
            if fresh and ids == last_ids:
                if time.time() - stable_since >= self.STABLE_S:
                    break
            else:
                last_ids, stable_since = ids, time.time()
            time.sleep(0.1)
        if not fresh:
            log.info("mentions: no suggestions appeared for %s", said(name))
            return False
        i = best_match(name, [nm for _, nm, _ in fresh])
        if i is None:
            log.info("mentions: %d suggestion(s), none clearly %s - left for the user to pick", len(fresh), said(name))
            return False
        rid, label, el = fresh[i]
        if not self._select(el, label):
            return False
        return self._closed(rid)

    def _closed(self, rid, wait=0.8) -> bool:
        """A picked suggestion makes the picker close - that is our proof the mention chip was made."""
        end = time.time() + wait
        while time.time() < end:
            try:
                if rid not in {r for r, _, _ in self._items()}:
                    return True
            except Exception:
                return False
            time.sleep(0.1)
        log.info("mentions: picker stayed open after selecting - not counted as tagged")
        return False

    def _select(self, el, label) -> bool:
        mod = self.ctx.mod
        for pid, iface, call in ((mod.UIA_InvokePatternId, mod.IUIAutomationInvokePattern, "Invoke"),
                                 (mod.UIA_SelectionItemPatternId, mod.IUIAutomationSelectionItemPattern, "Select")):
            try:
                pat = el.GetCurrentPattern(pid)
                if pat:
                    getattr(pat.QueryInterface(iface), call)()
                    log.info("mentions: picked %s via %s", said(candidate_name(label), 40), call)
                    return True
            except Exception:
                continue
        log.info("mentions: suggestion can't be selected without a key press - left as text")
        return False


class ExcelCom:
    """Desktop Excel through its COM automation (the running instance)."""

    MAX_ROWS = 500
    MAX_COLS = 50

    @staticmethod
    def _xl():
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        return win32com.client.GetActiveObject("Excel.Application")

    def select_data(self) -> str | None:
        """Select the active sheet's data block (UsedRange); returns its top-left ("A1") or None."""
        try:
            rng = self._xl().ActiveSheet.UsedRange
            rows, cols = rng.Rows.Count, rng.Columns.Count
            if rows * cols <= 1 or rows > self.MAX_ROWS or cols > self.MAX_COLS:
                log.info("excel: data block %s is empty or too large (%dx%d)", rng.Address, rows, cols)
                return None
            rng.Select()
            return rng.Cells(1, 1).Address.replace("$", "")
        except Exception as e:
            log.info("excel: couldn't select the data (%s)", e)
            return None

    def read_selection(self) -> tuple[str, str] | None:
        """(tsv, top_left) of the current selection, read through Excel (no clipboard)."""
        try:
            sel = self._xl().Selection
            vals = sel.Value2
            if not isinstance(vals, tuple):
                vals = ((vals,),)
            rows = [[cell_str(v) for v in r] for r in vals]
            while rows and not any(c.strip() for c in rows[-1]):
                rows.pop()
            if not rows:
                return None
            return to_tsv(rows), sel.Cells(1, 1).Address.replace("$", "")
        except Exception as e:
            log.info("excel: couldn't read the selection (%s)", e)
            return None

    def select(self, address: str) -> bool:
        try:
            self._xl().ActiveSheet.Range(address).Select()
            return True
        except Exception as e:
            log.info("excel: couldn't select %s (%s)", address, e)
            return False

    def write(self, top_left: str, rows: list) -> bool:
        """Put a block of values / formulas into the sheet starting at top_left, through Excel itself (no
        clipboard, no key events, independent of the current selection). "=..." strings become formulas."""
        import re as _re

        from parrot.backend.integrations.sheets import col_to_idx, idx_to_col
        m = _re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)", (top_left or "").strip())
        if not m or not rows or not any(rows):
            return False
        width = max(len(r) for r in rows)
        if width == 0 or len(rows) > self.MAX_ROWS or width > self.MAX_COLS:
            return False
        c0, r0 = col_to_idx(m.group(1).upper()), int(m.group(2))
        addr = f"{idx_to_col(c0)}{r0}:{idx_to_col(c0 + width - 1)}{r0 + len(rows) - 1}"
        try:
            rng = self._xl().ActiveSheet.Range(addr)
            rng.Formula = tuple(tuple("" if c is None else str(c) for c in list(r) + [""] * (width - len(r)))
                                for r in rows)
            rng.Select()
            return True
        except Exception as e:
            log.info("excel: couldn't write %s (%s)", addr, e)
            return False


# --------------------------------------------------------------------------- reading text (UI Automation)
def _uia():
    from parrot.backend.platform.windows.caret import _UIA
    ctx = _UIA()
    return ctx if ctx.ok else None


def focused_text() -> str | None:
    """Whole text of the focused edit control (ValuePattern, else TextPattern), or None."""
    ctx = _uia()
    if ctx is None:
        return None
    try:
        el = ctx.uia.GetFocusedElement()
        mod = ctx.mod
        try:
            pat = el.GetCurrentPattern(mod.UIA_ValuePatternId)
            if pat:
                v = pat.QueryInterface(mod.IUIAutomationValuePattern).CurrentValue
                if v is not None:
                    return str(v)
        except Exception:
            pass   # this control does not offer it: the next way is tried
        pat = el.GetCurrentPattern(10014)              # TextPattern
        if pat:
            tp = pat.QueryInterface(mod.IUIAutomationTextPattern)
            return str(tp.DocumentRange.GetText(20000))
    except Exception as e:
        log.debug("focused_text failed: %s", e)
    return None


def focused_field_kind() -> str | None:
    """"single" for a one-line edit box (address bar, search, form field), "multi" for a document / message
    area, None when unknown. UI Automation has no "multiline" flag, so the box's height decides: a one-line
    box is at most about two text lines tall."""
    ctx = _uia()
    if ctx is None:
        return None
    try:
        el = ctx.uia.GetFocusedElement()
        kind = int(el.CurrentControlType)
        if kind == 50004:                               # Edit
            r = el.CurrentBoundingRectangle
            height = int(r.bottom) - int(r.top)
            try:
                import ctypes
                scale = ctypes.windll.user32.GetDpiForSystem() / 96.0
            except Exception:
                scale = 1.0
            return "single" if 0 < height <= 44 * scale else "multi"
        if kind in (50003, 50026):                      # ComboBox, search-style Group edit
            return "single"
        if kind == 50030:                               # Document
            return "multi"
    except Exception as e:
        log.debug("focused_field_kind failed: %s", e)
    return None


def window_text(hwnd: int, max_chars: int = 6000) -> str:
    """Names of the text elements in the window (the email/chat on screen), best effort."""
    ctx = _uia()
    if ctx is None or not hwnd:
        return ""
    try:
        root = ctx.uia.ElementFromHandle(hwnd)
        mod = ctx.mod
        cond = ctx.uia.CreatePropertyCondition(mod.UIA_ControlTypePropertyId, 50020)   # Text
        found = root.FindAll(mod.TreeScope_Descendants, cond)
        out, total = [], 0
        for i in range(found.Length if found else 0):
            name = (found.GetElement(i).CurrentName or "").strip()
            if name and (not out or out[-1] != name):
                out.append(name)
                total += len(name)
                if total >= max_chars:
                    break
        return "\n".join(out)[:max_chars]
    except Exception as e:
        log.debug("window_text failed: %s", e)
        return ""


# --------------------------------------------------------------------------- apps
URI_APPS = {"teams": "msteams:", "outlook": "ms-outlook:", "slack": "slack://open", "spotify": "spotify:",
            "settings": "ms-settings:", "calculator": "calculator:", "mail": "mailto:", "store": "ms-windows-store:",
            "whatsapp": "whatsapp:", "zoom": "zoommtg:"}
APP_ALIASES = {"word": "Word", "excel": "Excel", "powerpoint": "PowerPoint", "vs code": "Visual Studio Code",
               "vscode": "Visual Studio Code", "code": "Visual Studio Code", "chrome": "Google Chrome",
               "edge": "Microsoft Edge", "terminal": "Terminal", "file explorer": "File Explorer",
               "explorer": "File Explorer", "notepad": "Notepad"}


def _start_menu_dirs():
    import os
    return [os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")]


def find_app(name: str) -> str | None:
    """Start-menu shortcut (.lnk) whose name best matches the spoken name, or None."""
    import os
    from difflib import SequenceMatcher
    want = APP_ALIASES.get(name.strip().lower(), name).strip().lower()
    best, score = None, 0.0
    for root in _start_menu_dirs():
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if not f.lower().endswith(".lnk"):
                    continue
                n = f[:-4].lower()
                if "uninstall" in n or "help" in n:
                    continue
                s = 1.0 if n == want else 0.92 if n.startswith(want) or want in n.split() else \
                    SequenceMatcher(None, want, n).ratio()
                if s > score:
                    best, score = os.path.join(dirpath, f), s
    return best if score >= 0.8 else None


def open_app(name: str) -> bool:
    import os
    lnk = find_app(name)
    if lnk:
        os.startfile(lnk)
        return True
    uri = URI_APPS.get(name.strip().lower())
    if uri:
        try:
            os.startfile(uri)
            return True
        except OSError:
            return False
    return False
