"""Spreadsheet actions by voice ("add random values in column C, multiply B and C into D", ...).

Flow (driven by the caller): the user selects cells and speaks an instruction; the caller copies the
selection (copy -> TSV on the clipboard, or Excel's automation), calls `plan_sheet_action`, then pastes `to_tsv(plan.rows)`
over the selection (same top-left anchor). Excel, Google Sheets and LibreOffice Calc all split pasted
TSV into cells, and accept formulas such as `=B2*C2`.

Values vs formulas - the safety rule
------------------------------------
From the clipboard we only get the cell *contents*, never the cells' addresses, so we do not know
where the block lives on the sheet. A formula like `=B2*C2` is only correct if the block starts at A1.
Therefore:

* The model never does arithmetic itself. It writes computed cells as formulas in BLOCK coordinates
  (the block's top-left cell is A1, i.e. the first selected column is "A" and the first selected row
  is row 1). Arithmetic is then done here, in code, which is exact.
* Anchor unknown (default): every formula is evaluated locally and pasted as a plain VALUE.
  Values are always correct wherever the block sits. If a formula can't be evaluated by the small
  built-in evaluator, the plan fails (ok=False) instead of pasting a wrong result.
* Anchor known - the caller passes `anchor="C5"`, or the user says where the data starts
  ("my table starts at A1") - formulas are kept live and their references are shifted from block
  coordinates to real sheet coordinates. Random numbers are always pasted as values.
"""

from __future__ import annotations

import json
import logging
import math
import random
import re
from dataclasses import dataclass, field

from parrot.logs import said

log = logging.getLogger(__name__)

MAX_ROWS = 500
MAX_COLS = 50

# --- detection ---------------------------------------------------------------

_SHEET_REF = re.compile(r"\b(?:columns?|cols?|rows?|cells?|spreadsheet|sheet|table)\b", re.I)
_SHEET_VERB = re.compile(r"\b(?:sum\w*|total\w*|multipl\w*|product\w*|averag\w*|mean|add\w*|calculat\w*|"
                         r"comput\w*|fill\w*|sort\w*|filter\w*|renam\w*|divid\w*|subtract\w*|minus|"
                         r"percentage\w*|count\w*|differen\w*|plus|times|round\w*|max\w*|min|minimum|"
                         r"formula\w*)\b", re.I)


def looks_like_request(text: str) -> bool:
    """A spoken sentence that is clearly an instruction about the sheet ("multiply column A by column C
    into F") rather than words to type into a cell ("Total revenue"): 6+ words, a column/row/cell
    reference and an operation."""
    t = text or ""
    return len(t.split()) >= 6 and bool(_SHEET_REF.search(t)) and bool(_SHEET_VERB.search(t))


def is_spreadsheet(ctx) -> bool:
    """Excel, Numbers, LibreOffice Calc, Google Sheets or Excel for the web in front."""
    low = (ctx.title or "").lower()
    if "sheet" in ctx.categories:
        return True
    if ctx.key == "libreoffice" and ("calc" in low or ctx.process in ("scalc.exe",)):
        return True
    if ctx.is_browser():
        if "google sheets" in low:
            return True
        if re.search(r"\.(xlsx|xlsm|xls|csv)\b.*\bexcel\b", low):
            return True                 # Excel for the web: "Budget.xlsx - Excel"
    return False


def is_excel(ctx) -> bool:
    """Desktop Excel: cells can be read and selected through its automation interface."""
    return ctx.key == "excel"


# --- TSV ------------------------------------------------------------------------

def parse_tsv(text: str) -> list[list[str]]:
    """Parse clipboard TSV (Excel/Sheets style: CRLF rows, quoted cells for embedded tabs/newlines)."""
    if not text:
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.endswith("\n"):
        text = text[:-1]                # Excel appends one trailing line break
    rows: list[list[str]] = []
    row: list[str] = []
    i, n = 0, len(text)
    while True:
        # start of a field
        if i < n and text[i] == '"':
            j = i + 1
            buf = []
            closed = False
            while j < n:
                ch = text[j]
                if ch == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    closed = True
                    j += 1
                    break
                buf.append(ch)
                j += 1
            if closed and (j >= n or text[j] in "\t\n"):
                row.append("".join(buf))
                i = j
            else:                        # not a well-formed quoted field: take it literally
                k = i
                while k < n and text[k] not in "\t\n":
                    k += 1
                row.append(text[i:k])
                i = k
        else:
            k = i
            while k < n and text[k] not in "\t\n":
                k += 1
            row.append(text[i:k])
            i = k
        if i >= n:
            rows.append(row)
            break
        if text[i] == "\t":
            i += 1
            continue
        rows.append(row)                 # newline
        row = []
        i += 1
    return rows


def _quote(cell: str) -> str:
    if any(c in cell for c in "\t\r\n") or cell.startswith('"'):
        return '"' + cell.replace('"', '""') + '"'
    return cell


def to_tsv(rows: list[list[str]], trailing_newline: bool = False) -> str:
    out = "\r\n".join("\t".join(_quote(str(c)) for c in r) for r in rows)
    return out + "\r\n" if trailing_newline and rows else out


# --- A1 helpers -------------------------------------------------------------

def col_to_idx(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def idx_to_col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def parse_anchor(anchor: str | None) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*\$?([A-Za-z]{1,3})\$?(\d+)\s*", anchor or "")
    if not m or int(m.group(2)) < 1:
        return None
    return int(m.group(2)) - 1, col_to_idx(m.group(1))


_ANCHOR_IN_TEXT = re.compile(
    r"\b(?:start|starts|starting|begin|begins|beginning|located|anchored|is)\s+(?:at|in|from)\s+"
    r"(?:cell\s+)?([A-Za-z]{1,3}\d+)\b", re.I)


def anchor_from_instruction(instruction: str) -> str | None:
    """'my table starts at A1' -> 'A1' (the user told us where the selection sits)."""
    m = _ANCHOR_IN_TEXT.search(instruction or "")
    return m.group(1).upper() if m else None


# references outside string literals, not function names like LOG10(
_REF = re.compile(r'"[^"]*"|(?<![A-Za-z_\d.])(\$?)([A-Za-z]{1,3})(\$?)(\d+)(?![\d(A-Za-z_])')


def shift_formula(formula: str, drow: int, dcol: int) -> str:
    def rep(m):
        if m.group(0).startswith('"'):
            return m.group(0)
        c = col_to_idx(m.group(2)) + dcol
        r = int(m.group(4)) + drow
        return f"{m.group(1)}{idx_to_col(c)}{m.group(3)}{r}"
    return _REF.sub(rep, formula)


# --- tiny formula evaluator ----------------------------------------------------

class FormulaError(Exception):
    pass


_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)(?![A-Za-z_\d(])"
                    r"|([A-Za-z_][A-Za-z_0-9.]*)(?=\s*\()|(<>|<=|>=|[-+*/^%(),:<>=&]))")


def _to_number(text):
    """Cell text -> float, None for blank, or the original string if it's not numeric."""
    t = (text or "").strip()
    if not t:
        return None
    s = t.replace(",", "").replace(" ", "")
    for sym in "$€£₹¥":
        s = s.replace(sym, "")
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        v = float(s)
    except ValueError:
        return t
    if not math.isfinite(v):
        return t
    return v / 100 if pct else v


def _agg_values(args):
    out = []
    for a in args:
        if isinstance(a, list):
            out.extend(v for v in a if isinstance(v, float))       # ranges skip text/blank, like Excel
        elif isinstance(a, float):
            out.append(a)
        elif a is None:
            out.append(0.0)
        else:
            raise FormulaError("text in numeric function")
    return out


def _round(x, digits=0.0):
    d = int(digits)
    q = 10.0 ** d
    return math.floor(abs(x) * q + 0.5) / q * (1 if x >= 0 else -1)   # Excel rounds half away from zero


_FUNCS = {
    "SUM": lambda a: sum(_agg_values(a)),
    "AVERAGE": lambda a: (lambda v: sum(v) / len(v) if v else _err("AVERAGE of nothing"))(_agg_values(a)),
    "MIN": lambda a: min(_agg_values(a), default=0.0),
    "MAX": lambda a: max(_agg_values(a), default=0.0),
    "COUNT": lambda a: float(sum(len([v for v in x if isinstance(v, float)]) if isinstance(x, list)
                                 else isinstance(x, float) for x in a)),
    "PRODUCT": lambda a: math.prod(_agg_values(a)),
    "ROUND": lambda a: _round(_num(a[0]), _num(a[1]) if len(a) > 1 else 0.0),
    "ABS": lambda a: abs(_num(a[0])),
    "SQRT": lambda a: math.sqrt(_num(a[0])) if _num(a[0]) >= 0 else _err("SQRT of negative"),
    "RANDBETWEEN": lambda a: float(random.randint(math.ceil(_num(a[0])), math.floor(_num(a[1])))),
    "RAND": lambda a: random.random(),
}
_FUNCS["AVG"] = _FUNCS["AVERAGE"]


def _err(msg):
    raise FormulaError(msg)


def _num(v):
    if isinstance(v, list):
        if len(v) != 1:
            raise FormulaError("range used as a number")
        v = v[0]
    if v is None:
        return 0.0
    if isinstance(v, float):
        return v
    raise FormulaError(f"not a number: {v!r}")


class _Grid:
    """Evaluates block-coordinate formulas over a grid of cell strings."""

    def __init__(self, rows):
        self.rows = rows
        self.cache: dict[tuple[int, int], object] = {}
        self.active: set[tuple[int, int]] = set()

    def cell(self, r, c):
        if r < 0 or c < 0:
            raise FormulaError("reference outside the block")
        if r >= len(self.rows) or c >= len(self.rows[r]):
            return None                  # empty cell outside the returned block
        key = (r, c)
        if key in self.cache:
            return self.cache[key]
        text = self.rows[r][c]
        if text.startswith("="):
            if key in self.active:
                raise FormulaError("circular reference")
            self.active.add(key)
            try:
                val = self.eval(text)
            finally:
                self.active.discard(key)
        else:
            val = _to_number(text)
        self.cache[key] = val
        return val

    def eval(self, formula):
        toks = []
        s = formula[1:] if formula.startswith("=") else formula
        pos = 0
        while pos < len(s):
            m = _TOKEN.match(s, pos)
            if not m or m.end() == pos:
                if s[pos:].strip() == "":
                    break
                raise FormulaError(f"can't read {s[pos:pos + 12]!r}")
            pos = m.end()
            if m.group(1):
                toks.append(("num", float(m.group(1))))
            elif m.group(2):
                toks.append(("ref", m.group(2).replace("$", "").upper()))
            elif m.group(3):
                toks.append(("fn", m.group(3).upper()))
            else:
                toks.append(("op", m.group(4)))
        self.toks, self.i = toks, 0
        v = self._expr()
        if self.i != len(self.toks):
            raise FormulaError("unexpected " + str(self.toks[self.i][1]))
        v = _num(v)
        if not math.isfinite(v):
            raise FormulaError("not finite")
        return v

    # recursive descent -------------------------------------------------
    def _peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def _take(self):
        t = self._peek()
        self.i += 1
        return t

    def _expr(self):
        v = self._term()
        while self._peek() in (("op", "+"), ("op", "-")):
            op = self._take()[1]
            rhs = self._term()
            v = _num(v) + _num(rhs) if op == "+" else _num(v) - _num(rhs)
        return v

    def _term(self):
        v = self._power()
        while self._peek() in (("op", "*"), ("op", "/")):
            op = self._take()[1]
            rhs = _num(self._power())
            if op == "*":
                v = _num(v) * rhs
            else:
                if rhs == 0:
                    raise FormulaError("division by zero")
                v = _num(v) / rhs
        return v

    def _power(self):
        v = self._unary()
        while self._peek() == ("op", "^"):
            self._take()
            try:
                v = float(_num(v) ** _num(self._unary()))
            except (OverflowError, ZeroDivisionError, TypeError):
                raise FormulaError("bad power") from None
            if isinstance(v, complex):
                raise FormulaError("bad power")
        return v

    def _unary(self):
        if self._peek() in (("op", "-"), ("op", "+")):
            op = self._take()[1]
            v = _num(self._unary())
            return -v if op == "-" else v
        v = self._primary()
        while self._peek() == ("op", "%"):
            self._take()
            v = _num(v) / 100
        return v

    def _primary(self):
        kind, val = self._take()
        if kind == "num":
            return val
        if kind == "ref":
            if ":" in val:
                a, b = val.split(":")
                (r1, c1), (r2, c2) = self._rc(a), self._rc(b)
                return [self.cell(r, c) for r in range(min(r1, r2), max(r1, r2) + 1)
                        for c in range(min(c1, c2), max(c1, c2) + 1)]
            return self.cell(*self._rc(val))
        if kind == "fn":
            if val not in _FUNCS:
                raise FormulaError(f"unsupported function {val}")
            if self._take() != ("op", "("):
                raise FormulaError("expected (")
            args = []
            if self._peek() != ("op", ")"):
                while True:
                    args.append(self._expr())
                    if self._peek() == ("op", ","):
                        self._take()
                        continue
                    break
            if self._take() != ("op", ")"):
                raise FormulaError("expected )")
            try:
                return float(_FUNCS[val](args))
            except (IndexError, ValueError, OverflowError):
                raise FormulaError(f"bad arguments to {val}") from None
        if (kind, val) == ("op", "("):
            v = self._expr()
            if self._take() != ("op", ")"):
                raise FormulaError("expected )")
            return v
        raise FormulaError(f"unexpected {val!r}")

    @staticmethod
    def _rc(ref):
        m = re.fullmatch(r"([A-Z]{1,3})(\d+)", ref)
        if not m or int(m.group(2)) < 1:
            raise FormulaError(f"bad reference {ref}")
        return int(m.group(2)) - 1, col_to_idx(m.group(1))


def format_number(v: float) -> str:
    if abs(v - round(v)) < 1e-9 and abs(v) < 1e15:
        return str(int(round(v)))
    return format(round(v, 6), ".15g")


# --- planning ---------------------------------------------------------------

@dataclass
class SheetPlan:
    rows: list = field(default_factory=list)   # full replacement block (strings), pasted at the selection's top-left
    summary: str = ""
    ok: bool = False
    error: str = ""
    formulas: bool = False                      # True if live formulas were kept (anchor known)
    patches: list = field(default_factory=list)  # changes-only plans: Patch blocks to write (big sheets)


SHEET_PROMPT = """You edit a block of spreadsheet cells for a voice assistant. The user selected a block and spoke an instruction.
You get the block as JSON rows (row 1 first). In BLOCK COORDINATES the block's top-left cell is A1: the first selected column is A, the second B, ...; the first selected row is row 1 (often a header row).
Column letters or row numbers in the instruction refer to these block coordinates.

Return ONLY strict JSON: {"rows": [[...], ...], "summary": "..."}
- "rows": the COMPLETE new block (every row, every column, including unchanged cells), all cells as strings. It is pasted over the selection from the same top-left cell, so it may be wider or taller (new columns go to the right, new rows below). Use "" for empty cells. Keep every existing value exactly as given unless the instruction changes it.
- Any cell whose value is COMPUTED from other cells (products, sums, totals, averages, differences, percentages, ...) must be a formula in block coordinates, e.g. "=B2*C2", "=SUM(B2:B5)", "=ROUND(B2/C2,2)". Never compute numbers yourself. Formulas may only reference cells of the new block. Allowed: numbers, cell refs, ranges, + - * / ^ % ( ), SUM, AVERAGE, MIN, MAX, COUNT, PRODUCT, ROUND, ABS, SQRT.
- Random values: write literal numbers you pick (integers 1-100 unless the user says otherwise), not RAND().
- When sorting/filtering/reordering, move whole rows and keep the header row first.
- If you add a column or a total row and there is a header row, give it a short header/label (e.g. "Random", "Total").
- "summary": one short line for the UI in past tense, e.g. "Added columns C (Random) and D (Total)". Don't mention formulas.
- If the instruction is impossible or unrelated to the cells, return {"rows": [], "summary": "", "error": "short reason"}."""


def _cell_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return format_number(v) if math.isfinite(v) else ""
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return v
    try:
        return json.dumps(v, ensure_ascii=False)
    except TypeError:
        return str(v)                  # e.g. a date object


def _extract_json(text: str):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    for opener, closer in (("{", "}"), ("[", "]")):
        a, b = text.find(opener), text.rfind(closer)
        if a != -1 and b > a:
            try:
                return json.loads(text[a:b + 1])
            except Exception:
                continue
    return None


def validate_rows(raw, min_rows: int = 0, min_cols: int = 0):
    """Normalize model output into a rectangular grid of strings. Returns (rows, error)."""
    if not isinstance(raw, list) or not raw:
        return None, "The AI didn't return any cells"
    rows = []
    for r in raw:
        if isinstance(r, list):
            rows.append([_cell_str(c) for c in r])
        elif isinstance(r, dict):
            rows.append([_cell_str(c) for c in r.values()])
        else:
            rows.append([_cell_str(r)])        # a flat list -> one column
        if len(rows) > MAX_ROWS:
            return None, f"Result is too large (over {MAX_ROWS} rows)"
    width = max(max((len(r) for r in rows), default=0), min_cols)
    if width == 0:
        return None, "The AI didn't return any cells"
    if width > MAX_COLS:
        return None, f"Result is too large (over {MAX_COLS} columns)"
    while len(rows) < min_rows:                # clear leftover cells when the block shrinks
        rows.append([])
    rows = [r + [""] * (width - len(r)) for r in rows]
    return rows, ""


def resolve_formulas(rows, anchor: tuple[int, int] | None = None):
    """Evaluate block-coordinate formulas. Without an anchor every formula becomes a value;
    with one, formulas are shifted to sheet coordinates (random ones are still frozen)."""
    grid = _Grid(rows)
    out = []
    for r, row in enumerate(rows):
        new = []
        for c, cell in enumerate(row):
            if not cell.startswith("=") or len(cell) < 2:
                new.append(cell)
                continue
            volatile = "RAND" in cell.upper()
            try:
                val = grid.cell(r, c)
            except FormulaError as e:
                if anchor is None or volatile:
                    raise FormulaError(f"{cell}: {e}") from e
                new.append(shift_formula(cell, anchor[0], anchor[1]))   # the spreadsheet will compute it
                continue
            if anchor is None or volatile:
                new.append(format_number(val) if isinstance(val, float) else _cell_str(val))
            else:
                new.append(shift_formula(cell, anchor[0], anchor[1]))
        out.append(new)
    return out


def plan_sheet_action(instruction: str, selection_tsv: str, ai, model: str,
                      anchor: str | None = None, timeout: float = 45) -> SheetPlan:
    """Ask the model for a replacement block. Never raises."""
    try:
        if not selection_tsv:
            return SheetPlan(error="Select the cells first")
        sel = parse_tsv(selection_tsv)
        if not sel:
            return SheetPlan(error="Select the cells first")
        if len(sel) > MAX_ROWS or max(len(r) for r in sel) > MAX_COLS:
            return SheetPlan(error=f"Selection is too large (max {MAX_ROWS} rows x {MAX_COLS} columns)")
        width = max(len(r) for r in sel)
        sel = [r + [""] * (width - len(r)) for r in sel]
        if not (instruction or "").strip():
            return SheetPlan(error="No instruction heard")

        pos = parse_anchor(anchor) or parse_anchor(anchor_from_instruction(instruction))
        user = (f"Instruction: {instruction.strip()}\n"
                f"Block ({len(sel)} rows x {width} columns, columns A-{idx_to_col(width - 1)}):\n"
                + json.dumps(sel, ensure_ascii=False))
        budget = min(16000, 800 + len(json.dumps(sel)) * 2)
        prompt = SHEET_PROMPT
        if pos is not None:
            # we know where the block sits, so formulas stay live in the sheet: any normal function works
            prompt = prompt.replace(
                "Formulas may only reference cells of the new block. Allowed: numbers, cell refs, ranges, "
                "+ - * / ^ % ( ), SUM, AVERAGE, MIN, MAX, COUNT, PRODUCT, ROUND, ABS, SQRT.",
                "Formulas may only reference cells of the new block. Any standard spreadsheet function is fine "
                "(IF, SUMIF, COUNTIF, AVERAGEIF, IFERROR, XLOOKUP, VLOOKUP, TEXT, LEFT, CONCAT, date functions, "
                "...) except ones that reach outside the workbook.")
        reply = ai.chat(model, prompt, user, max_tokens=budget, timeout=timeout)
        data = _extract_json(reply)
        if isinstance(data, list):
            data = {"rows": data}
        if not isinstance(data, dict):
            return SheetPlan(error="The AI returned something that isn't a table")
        if data.get("error") and not data.get("rows"):
            return SheetPlan(error=str(data["error"])[:160])
        rows, err = validate_rows(data.get("rows"), min_rows=len(sel), min_cols=width)
        if err:
            return SheetPlan(error=err)
        if any(c.startswith("=") and _UNSAFE_FORMULA.search(c) for r in rows for c in r):
            return SheetPlan(error="That formula isn't allowed")
        try:
            rows = resolve_formulas(rows, pos)
        except FormulaError as e:
            return SheetPlan(error=f"Couldn't compute {str(e)[:120]}")
        summary = re.sub(r"\s*\b(?:with|using|via) (?:a |the )?formulas?\b", "", str(data.get("summary") or ""), flags=re.I)
        summary = " ".join(summary.split())[:120] or "Updated the selected cells"
        has_formulas = pos is not None and any(c.startswith("=") for r in rows for c in r)
        return SheetPlan(rows=rows, summary=summary, ok=True, formulas=has_formulas)
    except Exception as e:  # never raise to the caller (network errors, bad JSON, ...)
        log.warning("sheet action failed: %s", e)
        return SheetPlan(error=str(e)[:160] or "Spreadsheet action failed")


# --- changes-only planning (big sheets) ------------------------------------------
# For a big block, asking the model to send back every cell is slow and one copying slip silently
# changes data. Instead it returns only what changes ("F1 = Product; fill F2:F108 with =A2*C2"),
# and Parrot writes just those cells - everything else is never touched.

LARGE_BLOCK_CELLS = 150          # above this many cells, plan changes only
SAMPLE_HEAD, SAMPLE_TAIL = 12, 3  # rows shown to the model from a big block (plus the row count)

CHANGES_PROMPT = """You edit a spreadsheet for a voice assistant. You see the sheet's data block in BLOCK COORDINATES: the block's top-left cell is A1 (first column A, first row 1 - often headers). Column letters or row numbers in the instruction refer to these coordinates. Big blocks are shown as a sample: the first rows, the last rows, and the total row count.

Return ONLY strict JSON: {"changes": [...], "summary": "..."}
Each change is one of:
  {"cell": "F1", "value": "Product"}          - set one cell (text, number or formula)
  {"fill": "F2:F108", "formula": "=A2*C2"}    - the formula for the FIRST cell of the range; Parrot fills it across the range like Excel's fill handle (relative references move, $-absolute ones stay)
  {"fill": "G2:G108", "value": "0"}           - the same value in every cell of the range
Rules:
- Only list cells that change. Never rewrite existing data.
- Anything COMPUTED from other cells (products, sums, totals, averages, differences, percentages) must be a formula, e.g. "=A2*C2", "=SUM(F2:F108)". Never compute numbers yourself.
- Use the real last data row from the row count (e.g. 108 rows with a header -> data rows 2-108).
- A new column or total row gets a short header/label if the block has a header row. Never put two changes on the same cell: if column A of a total row gets a formula, put the row's label in the first empty column to the right of the block instead.
- New cells may be to the right of or below the block.
- If the instruction needs rows moved or removed (sort, filter, delete rows), return {"changes": [], "error": "needs_full"}.
- If it is impossible or unrelated to the sheet, return {"changes": [], "error": "short reason"}.
- "summary": one short past-tense line for the UI, e.g. "Added Product in column F (A x C)". Don't mention formulas."""

# Formulas that could reach outside the workbook are never written.
_UNSAFE_FORMULA = re.compile(r"\b(?:WEBSERVICE|FILTERXML|HYPERLINK|CALL|REGISTER(?:\.ID)?|EXEC|RTD|DDE|IMPORT\w*|"
                             r"INDIRECT)\s*\(|\|", re.I)


@dataclass
class Patch:
    top: int                   # sheet row (0-based)
    left: int                  # sheet column (0-based)
    rows: list                 # 2-D list of strings

    @property
    def address(self) -> str:
        bottom = self.top + len(self.rows) - 1
        right = self.left + max(len(r) for r in self.rows) - 1
        a = f"{idx_to_col(self.left)}{self.top + 1}"
        b = f"{idx_to_col(right)}{bottom + 1}"
        return a if a == b else f"{a}:{b}"


def _parse_range(text: str) -> tuple[int, int, int, int] | None:
    """'F2:F108' / 'F1' -> (top, left, bottom, right), 0-based."""
    parts = [p.strip() for p in (text or "").split(":")]
    if not 1 <= len(parts) <= 2:
        return None
    a = parse_anchor(parts[0])
    b = parse_anchor(parts[-1])
    if a is None or b is None:
        return None
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


_FILL_REF = re.compile(r'"[^"]*"|(?<![A-Za-z_\d.])(\$?)([A-Za-z]{1,3})(\$?)(\d+)(?![\d(A-Za-z_])')


def fill_formula(formula: str, drow: int, dcol: int) -> str:
    """Like Excel's fill handle: move relative references by (drow, dcol); $-absolute parts stay."""
    def rep(m):
        if m.group(0).startswith('"'):
            return m.group(0)
        col = m.group(2) if m.group(1) else idx_to_col(col_to_idx(m.group(2)) + dcol)
        row = int(m.group(4)) if m.group(3) else int(m.group(4)) + drow
        return f"{m.group(1)}{col}{m.group(3)}{row}"
    return _FILL_REF.sub(rep, formula)


def _sample(sel: list) -> list:
    if len(sel) <= SAMPLE_HEAD + SAMPLE_TAIL + 2:
        return [{"row": i + 1, "cells": r} for i, r in enumerate(sel)]
    head = [{"row": i + 1, "cells": r} for i, r in enumerate(sel[:SAMPLE_HEAD])]
    tail = [{"row": len(sel) - SAMPLE_TAIL + i + 1, "cells": r} for i, r in enumerate(sel[-SAMPLE_TAIL:])]
    return head + [{"row": "...", "cells": []}] + tail


def changes_to_patches(changes, anchor: tuple[int, int], max_cells: int = 20000, block_cols: int = 0):
    """Model changes (block coordinates) -> sheet Patches. Returns (patches, error)."""
    if not isinstance(changes, list) or not changes:
        return None, "The AI didn't say what to change"
    patches, total = [], 0
    for ch in changes:
        if not isinstance(ch, dict):
            return None, "The AI returned a change I don't understand"
        if "cell" in ch:
            rng = _parse_range(str(ch.get("cell")))
            value = _cell_str(ch.get("value", ch.get("formula", "")))
            if rng is None:
                return None, f"Bad cell {ch.get('cell')!r}"
            cells = [[value]]
            rng = (rng[0], rng[1], rng[0], rng[1])
        elif "fill" in ch:
            rng = _parse_range(str(ch.get("fill")))
            if rng is None:
                return None, f"Bad range {ch.get('fill')!r}"
            top, left, bottom, right = rng
            if (bottom - top + 1) * (right - left + 1) > max_cells:
                return None, "That would change too many cells"
            if ch.get("formula"):
                f = _cell_str(ch["formula"])
                if not f.startswith("="):
                    f = "=" + f
                cells = [[fill_formula(f, r - top, c - left) for c in range(left, right + 1)]
                         for r in range(top, bottom + 1)]
            else:
                v = _cell_str(ch.get("value", ""))
                cells = [[v] * (right - left + 1) for _ in range(bottom - top + 1)]
        else:
            return None, "The AI returned a change I don't understand"
        top, left = rng[0], rng[1]
        # block coordinates -> sheet coordinates (formulas move with the block, absolute refs too)
        sheet_rows = [[shift_formula(v, anchor[0], anchor[1]) if v.startswith("=") else v for v in row]
                      for row in cells]
        if any(v.startswith("=") and _UNSAFE_FORMULA.search(v) for row in sheet_rows for v in row):
            return None, "That formula isn't allowed"
        if top + anchor[0] + len(sheet_rows) > 100000 or left + anchor[1] + len(sheet_rows[0]) > MAX_COLS * 4:
            return None, "That's outside the sheet"
        total += sum(len(r) for r in sheet_rows)
        if total > max_cells:
            return None, "That would change too many cells"
        patches.append(Patch(top + anchor[0], left + anchor[1], sheet_rows))
    return resolve_collisions(patches, anchor[1] + block_cols), ""


def resolve_collisions(patches: list, free_col: int) -> list:
    """Two changes on one cell (the model put the label "Total" AND =SUM(A2:A108) in A109): the formula
    keeps the cell and the text label moves to the first free column right of the block, same row.
    Then rebuild the fewest rectangular pastes."""
    cells, order = {}, []
    for p in patches:
        for dr, row in enumerate(p.rows):
            for dc, v in enumerate(row):
                key = (p.top + dr, p.left + dc)
                old = cells.get(key)
                if old is not None and old != v:
                    formula, label = (v, old) if v.startswith("=") else (old, v)
                    cells[key] = formula
                    if not label.startswith("="):
                        c = max(free_col, key[1] + 1)
                        while (key[0], c) in cells:
                            c += 1
                        cells[(key[0], c)] = label
                        order.append((key[0], c))
                        log.info("sheets: moved label %s off %s%d", said(label, 20), idx_to_col(key[1]), key[0] + 1)
                    continue
                if old is None:
                    order.append(key)
                cells[key] = v
    # vertical runs per column, then join side-by-side runs with the same rows
    runs = []
    for col in sorted({c for _, c in cells}):
        rows_ = sorted(r for r, c in cells if c == col)
        start = prev = rows_[0]
        for r in rows_[1:] + [None]:
            if r is not None and r == prev + 1:
                prev = r
                continue
            runs.append([start, prev, col, col])
            if r is not None:
                start = prev = r
    runs.sort(key=lambda x: (x[0], x[1], x[2]))
    merged = []
    for run in runs:
        last = merged[-1] if merged else None
        if last and last[0] == run[0] and last[1] == run[1] and last[3] + 1 == run[2]:
            last[3] = run[2]
        else:
            merged.append(run)
    return [Patch(t, left, [[cells[(r, c)] for c in range(left, rt + 1)] for r in range(t, b + 1)])
            for t, b, left, rt in merged]


def merge_patches(patches: list) -> list:
    """F1 + F2:F108 -> one F1:F108 paste (same columns, touching rows)."""
    out = []
    for p in sorted(patches, key=lambda p: (p.left, p.top)):
        if out:
            q = out[-1]
            same_cols = q.left == p.left and len(q.rows[0]) == len(p.rows[0])
            if same_cols and q.top + len(q.rows) == p.top:
                out[-1] = Patch(q.top, q.left, q.rows + p.rows)
                continue
        out.append(p)
    return out


def plan_sheet_changes(instruction: str, selection_tsv: str, ai, model: str, anchor: str | None,
                       timeout: float = 45) -> SheetPlan:
    """Changes-only plan for a big block (see CHANGES_PROMPT). Never raises. plan.patches holds the edits;
    plan.error == "needs_full" means the instruction needs the whole block rewritten."""
    try:
        sel = parse_tsv(selection_tsv or "")
        pos = parse_anchor(anchor) or (0, 0)
        if not sel:
            return SheetPlan(error="Select the cells first")
        width = max(len(r) for r in sel)
        user = (f"Instruction: {instruction.strip()}\n"
                f"Block: {len(sel)} rows x {width} columns (columns A-{idx_to_col(width - 1)}); rows:\n"
                + json.dumps(_sample(sel), ensure_ascii=False))
        reply = ai.chat(model, CHANGES_PROMPT, user, max_tokens=2000, timeout=timeout)
        data = _extract_json(reply)
        if not isinstance(data, dict):
            return SheetPlan(error="The AI returned something I can't use")
        if data.get("error") and not data.get("changes"):
            return SheetPlan(error=str(data["error"])[:160])
        patches, err = changes_to_patches(data.get("changes"), pos, block_cols=width)
        if err:
            return SheetPlan(error=err)
        summary = " ".join(str(data.get("summary") or "").split())[:120] or "Updated the sheet"
        plan = SheetPlan(summary=summary, ok=True, formulas=True)
        plan.patches = patches
        return plan
    except Exception as e:
        log.warning("sheet changes failed: %s", e)
        return SheetPlan(error=str(e)[:160] or "Spreadsheet action failed")


cell_str = _cell_str
