"""The personal dictionary: replacements, voice snippets, and learning from the corrections the user makes."""

import difflib
import re

from parrot.backend.core import lang as _lang
from parrot.backend.core.cleanup import _B1, _B2, _WCH


def apply_replacements(text, replacements):
    for r in replacements or []:
        src, dst = (r.get("from") or "").strip(), (r.get("to") or "")
        if not src:
            continue
        if _lang.CJK_RE.search(src):          # Chinese has no spaces between words: no boundaries
            pattern = re.escape(src)
        else:
            pattern = _B1 + re.escape(src) + _B2
        text = re.sub(pattern, dst.replace("\\", r"\\"), text, flags=re.IGNORECASE)   # typed as written
    return text


def _norm(s):
    """Lowercase, drop punctuation, collapse spaces - keeping the letters of every script."""
    s = re.sub(rf"[^{_WCH}\s]|_", "", (s or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def match_snippet(text, snippets):
    t = _norm(text)
    for s in snippets or []:
        trig = _norm(s.get("trigger", ""))
        if trig and (t == trig or t == "insert " + trig or t == "paste " + trig):
            return s.get("text", "")
    return None


def is_remember_command(instruction):
    return bool(re.match(r"^\s*(please\s+)?(remember|learn|add (the )?(word|name|term))\b", instruction, re.I))


_HAN = r"぀-ヿ㐀-䶿一-鿿豈-﫿"
_TOKEN_RE = re.compile(
    rf"[{_HAN}]|(?:(?![{_HAN}])[{_WCH}@#+'’\-])+(?:\.(?:(?![{_HAN}])[{_WCH}@#+'’\-])+)*|[^\w\s]")


def _tokens(s):
    """Words (incl. Indic/Arabic vowel signs), single Chinese characters, punctuation."""
    return _TOKEN_RE.findall(s)


def _join(tokens):
    return "".join(tokens) if all(_lang.CJK_RE.match(t) for t in tokens) else " ".join(tokens)


def learn_from_edit(original, corrected, max_len=4):
    """Diff original vs corrected text and return a list of {'from','to'} word-level fixes."""
    a, b = _tokens(original), _tokens(corrected)
    sm = difflib.SequenceMatcher(a=[t.lower() for t in a], b=[t.lower() for t in b], autojunk=False)
    fixes = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace":
            if op == "equal":
                # case-only changes worth learning (e.g. 'github' -> 'GitHub'),
                # ignoring plain sentence-start capitalization.
                for x, y in zip(a[i1:i2], b[j1:j2]):
                    if x != y and len(y) > 1 and y not in (x.capitalize(), x.lower()) \
                            and x != y.capitalize():
                        fixes.append({"from": x, "to": y})
            continue
        src = [t for t in a[i1:i2] if re.match(r"\w", t)]
        dst = [t for t in b[j1:j2] if re.match(r"\w", t)]
        if src and dst and len(src) + len(dst) < 4 and _lang.CJK_RE.match(src[0]) and i1 and j1 \
                and _lang.CJK_RE.match(a[i1 - 1]):
            # one Chinese character alone is far too ambiguous to learn: keep its left neighbour ("北经"->"北京")
            src, dst = [a[i1 - 1]] + src, [b[j1 - 1]] + dst
        if not src or not dst or len(src) > max_len or len(dst) > max_len:
            continue
        s, d = _join(src), _join(dst)
        if s.lower() != d.lower():
            fixes.append({"from": s, "to": d})
    # de-dup
    seen, out = set(), []
    for f in fixes:
        k = (f["from"].lower(), f["to"])
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


_TOO_COMMON = frozenset("""a an the and or but if so to of in on at by for from with as is are was were be been am do does
did have has had i you he she it we they me my your his her its our their this that these those not no yes ok okay
will would can could should may might just very really there here then than when what which who how why""".split())


def plausible_correction(frm: str, to: str) -> bool:
    """Is {from -> to} something a person would mean as "you misheard this word"? Used for automatic learning,
    where a wrong rule would silently damage every later dictation: when in doubt, don't learn."""
    f, t = (frm or "").strip(), (to or "").strip()
    if not f or not t or f.lower() == t.lower() and f == t:
        return False
    fw = f.lower().split()
    if len(fw) == 1 and (len(f) < 3 or fw[0] in _TOO_COMMON):
        return False                                   # "the", "to", "is": never rewrite everyday words
    if re.search(r"\w[.!?;:,]\w", t) and not re.search(r"\w[.!?;:,]\w", f):
        return False                                   # "line.The": text glued together, not a word
    if re.search(r"[\n\t]", t) or len(t) > 40:
        return False
    if f.lower() in t.lower() and len(t) > len(f) + 3 and not t.lower().startswith(f.lower()):
        return False                                   # the old word with something stuck in front of it
    return difflib.SequenceMatcher(None, f.lower(), t.lower()).ratio() >= 0.4


def merge_memory(memory, terms=None, replacements=None):
    """Merge new entries into memory dict in place; returns count added."""
    added = 0
    # drop useless spelled-out entries like "S I O B H A N"
    # what a model sent: keep only entries of the right shape
    terms = [t for t in terms or [] if isinstance(t, str)] if isinstance(terms, list) else []
    replacements = [r for r in replacements or [] if isinstance(r, dict) and isinstance(r.get("from"), str)
                    and isinstance(r.get("to"), str)] if isinstance(replacements, list) else []
    replacements = [r for r in replacements if not re.fullmatch(r"(\w[\s\-.]+)+\w", r["from"].strip())]
    existing_terms = {t.lower() for t in memory.setdefault("terms", [])}
    for t in terms:
        t = t.strip()
        if t and t.lower() not in existing_terms:
            memory["terms"].append(t)
            existing_terms.add(t.lower())
            added += 1
    reps = memory.setdefault("replacements", [])
    for r in replacements or []:
        src, dst = (r.get("from") or "").strip(), (r.get("to") or "").strip()
        if not src or not dst or src == dst:
            continue
        for e in reps:
            if e.get("from", "").lower() == src.lower():
                if e.get("to") != dst:
                    e["to"] = dst
                    added += 1
                break
        else:
            reps.append({"from": src, "to": dst})
            added += 1
    return added
