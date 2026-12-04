"""@mentions by voice: "tag Ravi Kumar, can you review this?" in Teams or Outlook.

Only an explicit "tag <name>" / "mention <name>" makes a mention - a name on its own never pings anyone.

Flow:
  extract()  "tag Ravi Kumar can you check" -> "{{M1}} can you check", ["Ravi Kumar"]
             (the polish prompt keeps the {{M1}} tokens where they are)
  insert()   pastes the text around each token and types "@Ravi" for the token, so the app's people
             picker opens; then picks the matching suggestion through the OS accessibility API (like a click:
             UI Automation on Windows, AX on macOS - see the platform backends).

Safety: the suggestion must be a list item that appeared only after "@" was typed (so the chat list
on the left never counts) and match every word of the name. Parrot never presses Enter to pick (in
Teams Enter would send the message): if no suggestion can be picked, "@Ravi Kumar" stays plain text
and the caller tells the user.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from difflib import SequenceMatcher

log = logging.getLogger(__name__)

TOKEN = "{{{{M{}}}}}"                       # TOKEN.format(1) -> "{{M1}}"
_TOKEN_RE = re.compile(r"\{\{M(\d+)\}\}")

_APPS = {"teams", "outlook"}
_TITLES = re.compile(r"microsoft teams|\bteams\b|outlook", re.I)


def supported(ctx) -> bool:
    return ctx.key in _APPS or (ctx.is_browser() and bool(_TITLES.search(ctx.title or "")))


# ----------------------------------------------------------------------------- parsing
_TRIGGER = re.compile(r"(?:^|(?<=[\s,.;:!?\x00]))(?:please\s+)?(?:tag|mention)(?:\s+(?:to|in))?\s+", re.I)
_STOP = set("""and or but for to with about on in at of from by so then also please can could would will
should is are was were be been the a an this that these those it its here there now today tomorrow
yesterday who what when where why how if because as than regarding re ki ni ko ku ke ka ke liye kosam
tho and also i we you he she they me us him her them my our your their along everyone everybody all
team cheyyi cheyandi chey karo kar karna kardo kar do pannu pannunga maadi madi""".split())
_JOIN = re.compile(r"^(?:,|and|&|aur|mariyu|matrum)$", re.I)
# What may come right before "tag" / "mention" when it is an order to Parrot: the start of the sentence, or a
# word that only links to it. After anything else it is part of what the user is saying: "Did she mention Ravi
# yesterday?", "Don't mention Priya in the email", "the price tag Rs 500".
_ORDER = "\x00"
_LEADS_IN = re.compile(r"(?:^|[,.;:!?…\x00]|\b(?:and|also|then|plus|please|ok|okay|hi|hello|hey|aur|mariyu|matrum))\s*$",
                       re.I)


def _name_words(words: list, start: int, need_capital: bool = True) -> tuple[list, int]:
    """Up to 3 name words from words[start:], stopping at punctuation or a function word.
    need_capital: the first word must be capitalised (speech models capitalise names)."""
    out, i = [], start
    if need_capital and start < len(words) and not words[start].strip(",.;:!?\"'")[:1].isupper():
        return [], start
    while i < len(words) and len(out) < 3:
        w = words[i]
        core = w.strip(",.;:!?\"'")
        if not core or core.lower() in _STOP or not re.match(r"^[^\W\d_][\w'.-]*$", core):
            break
        out.append(core)
        i += 1
        if core != w:               # punctuation after the word ends the name
            break
    return out, i


# "Ravi Kumar ni tag cheyyi" / "Ravi ko tag karo" / "Ravi-ku tag pannu": the name comes first
_NAME_FIRST = re.compile(
    r"\b((?:[A-Z][\w'.-]*\s+){0,2}[A-Z][\w'.-]*)[\s-]+(?:ni|nu|ni kuda|ko|ku|ki|ka|ge|nannu)\s+"
    r"(?:tag|mention)(?:\s+(?:cheyyi|cheyandi|chey|chesko|karo|kar\s+do|kardo|kar|karna|pannu|pannunga|"
    r"maadi|madi|do|kar\s+dena))?\b")


def extract(text: str) -> tuple[str, list[str]]:
    """Replace every "tag <name>" with a {{Mn}} token. Returns (text, names); names empty = no mentions."""
    if text:
        # the name-first forms are orders wherever they stand: mark them, so the check below lets them through
        text = _NAME_FIRST.sub(lambda m: _ORDER + "tag " + m.group(1), text)
    if not text or not _TRIGGER.search(text):
        return (text or "").replace(_ORDER, ""), []
    names: list[str] = []
    out = []
    pos = 0
    for m in _TRIGGER.finditer(text):
        if m.start() < pos or not _LEADS_IN.search(text[:m.start()]):
            continue
        rest = text[m.end():]
        words = rest.split(" ")
        got, used = _name_words(words, 0, need_capital=any(c.isupper() for c in text))
        if not got:
            continue
        group = [" ".join(got)]
        # "tag Ravi and Priya Sharma" / "tag Ravi, Priya"
        while used < len(words):
            j = used
            if _JOIN.match(words[j].strip()) or words[used - 1].endswith(","):
                by_and = bool(_JOIN.match(words[j].strip()))
                if by_and:
                    j += 1
                more, k = _name_words(words, j)
                # after a bare comma, only a list continues ("Anil, Sunita and Mohan"): the name must be
                # followed by "and" or another comma - "tag Meera, Kaise ho dost?" is not a list
                listed = by_and or (more and (words[k - 1].endswith(",") or
                                              (k < len(words) and _JOIN.match(words[k].strip()))))
                if more and more[0][:1].isupper() and listed:
                    group.append(" ".join(more))
                    used = k
                    continue
            break
        consumed = len(" ".join(words[:used]))
        tokens = []
        for name in group:
            names.append(name)
            tokens.append(TOKEN.format(len(names)))
        out.append(text[pos:m.start()])
        out.append(" ".join(tokens))
        # keep punctuation that ended the name ("tag Ravi, can you" -> "{{M1}}, can you")
        last = words[used - 1] if used else ""
        trail = last[len(last.rstrip(",.;:!?")):]
        out.append(trail)
        pos = m.end() + consumed
    out.append(text[pos:])
    result = re.sub(r"[ \t]{2,}", " ", "".join(out).replace(_ORDER, "")).strip()
    return result, names


def prompt_rule(n: int) -> str:
    toks = ", ".join(TOKEN.format(i) for i in range(1, n + 1))
    return (f"PEOPLE MENTIONS: the transcript contains the placeholder(s) {toks}. Each stands for a person the "
            "user is tagging. Keep every placeholder exactly as written (same braces, same number), once, in "
            "the same place in the sentence; don't add words like 'tag' around it.")


def repair(text: str, n: int) -> str:
    """Make sure every token is in the text exactly once (a model may drop or repeat one)."""
    seen = set()

    def once(m):
        i = int(m.group(1))
        if i in seen or i > n:
            return ""
        seen.add(i)
        return m.group(0)
    text = _TOKEN_RE.sub(once, text)
    missing = [TOKEN.format(i) for i in range(1, n + 1) if i not in seen]
    if missing:
        text = " ".join(missing) + " " + text.lstrip()
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def display(text: str, names: list[str]) -> str:
    """Text with tokens shown as @Name (for history / previews)."""
    return _TOKEN_RE.sub(lambda m: "@" + names[int(m.group(1)) - 1] if int(m.group(1)) <= len(names) else "",
                         text)


# ----------------------------------------------------------------------------- insertion
def query_for(name: str) -> str:
    """What to type after "@": the start of the first name only, so a misheard surname or a slightly
    wrong ending ("Nagendraa") still brings up the right people ("Nagendr" -> Nagendra Pallakonda)."""
    first = name.split()[0] if name.split() else name
    return first if len(first) <= 4 else first[:max(4, len(first) - 2)]


def join_segments(segments: list[str]) -> str:
    """Join streamed phrases, marking a phrase end with a comma when it has no punctuation, so
    "Tag Meera Agarwal" + "Kaise ho dost?" never becomes the name "Meera Agarwal Kaise"."""
    out = ""
    for seg in (s.strip() for s in segments if s and s.strip()):
        if out and not out.rstrip().endswith((".", ",", "?", "!", ":", ";")):
            # a phrase end is a sentence end: "tag Meera Agarwal" + "Haan dost, batao" must never read as
            # a list of names ("Meera Agarwal, Haan dost, ...")
            out = out.rstrip() + "."
        out = (out + " " + seg).strip()
    return out


def insert(text: str, names: list[str], paste: Callable[[str], object], type_text: Callable[[str], object],
           picker, settle: float = 0.25) -> tuple[list[str], list[str]]:
    """Insert `text`, turning each {{Mn}} into a real mention. Returns (tagged, not_tagged) names.

    paste(chunk)      - pastes plain text at the cursor
    type_text(s)      - types s key by key (so the app sees "@" and opens its people picker)
    picker            - object with .snapshot() and .pick(name, before) -> bool (see UiaPicker)
    A name that can't be picked is completed as plain "@Full Name" text, with the list left open.
    """
    tagged, missed = [], []
    parts = _TOKEN_RE.split(text)
    # parts: [text, idx, text, idx, text ...]
    for n, part in enumerate(parts):
        if n % 2 == 0:
            if n and part[:1] in (" ", "\t"):
                # right after a mention chip: apps drop a pasted leading space ("Meera Agarwalkaise"),
                # so type the space for real, then paste the rest
                type_text(" ")
                part = part.lstrip(" \t")
            elif n and part[:1].isalnum():
                type_text(" ")
            if part:
                paste(part)
                time.sleep(0.05)
            continue
        name = names[int(part) - 1] if int(part) <= len(names) else ""
        if not name:
            continue
        before = picker.snapshot()
        query = query_for(name)
        type_text("@" + query)
        time.sleep(settle)
        if picker.pick(name, before):
            tagged.append(name)
            time.sleep(0.15)
        else:
            missed.append(name)
            if len(name) > len(query):
                type_text(name[len(query):])       # leave "@Full Name" for the user to pick
    return tagged, missed


def candidate_name(label: str) -> str:
    """'Nagendra Pallakonda (External) ...' / 'Meera Agarwal anjali@example.com' -> the person's name."""
    label = re.split(r"\s*\(|\s+\S+@\S+|\n|,", label or "", maxsplit=1)[0]
    return " ".join(label.split()[:4])


def similarity(spoken: str, label: str) -> float:
    """How well a suggestion matches the spoken name (0..1): each spoken word vs its best-matching word."""
    cand = [w.lower() for w in candidate_name(label).split()]
    said = [w.lower() for w in spoken.split()]
    if not cand or not said:
        return 0.0
    def best(w, pool):
        return max(SequenceMatcher(None, w, c).ratio() for c in pool)
    forward = sum(best(w, cand) for w in said) / len(said)       # every spoken word is in the suggestion
    backward = sum(best(c, said) for c in cand) / len(cand)      # ...and the suggestion has no extra words
    return (forward + backward) / 2


MATCH_MIN = 0.75       # a suggestion must be at least this close to the spoken name
MATCH_MARGIN = 0.08    # ...and clearly better than the runner-up, else we don't guess


def best_match(spoken: str, labels: list[str]) -> int | None:
    """Index of the one suggestion that clearly matches `spoken`, or None (no match / ambiguous)."""
    scored = sorted(((similarity(spoken, lb), -i) for i, lb in enumerate(labels)), reverse=True)
    if not scored or scored[0][0] < MATCH_MIN:
        return None
    if len(scored) > 1 and scored[1][0] >= MATCH_MIN and scored[0][0] - scored[1][0] < MATCH_MARGIN:
        return None                                    # two people fit about equally well
    return -scored[0][1]
