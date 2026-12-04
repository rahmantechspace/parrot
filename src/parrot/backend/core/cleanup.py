"""Tidying dictated text without the AI: fillers, short phrases typed as they are, dashes, text fitted to
the field it goes into."""

import difflib
import re

from parrot.backend.core import lang as _lang

# Word characters incl. the combining vowel signs of Indic / Arabic scripts (not matched by \w).
_WCH = r"\ẁ-ͯؐ-ًؚ-ٰٟۖ-ۭऀ-෿"
_B1, _B2 = rf"(?<![{_WCH}])", rf"(?![{_WCH}])"
_FILLER_TAIL = r"[,.，、،]?\s*"
# Hesitation sounds per language that are never real words ("eh", "este", "o sea", "मतलब", "يعني"...
# are left to the AI polish because they can also be meaningful).
_LANG_FILLERS = {
    "en": r"um+|uh+|erm+|er|ah+|hmm+|mm+",
    "es": r"um+|uh+|ehm+|hmm+|mm+|eeh+",
    "fr": r"euh+|heu+|hum+|hmm+|mm+|um+",
    "ru": r"э+(?:-э+)*м*|е(?:-е)+|м{2,}|хм+",
    "uk": r"е{2,}|е(?:-е)+|ем+|м{2,}|хм+",
    "pl": r"y{2,}|e{3,}|yyy+m*|hmm+|mm+",
    "hu": r"ö{2,}|öh+m*|hmm+|mm+",
    "ro": r"ă{2,}|ăă+m*|îî+|hmm+|mm+",
    "de": r"äh+m*|öh+m*|ähm+|hmm+|mm+|hm",
    "hi": r"um+|uh+|hmm+|mm+|उम्म+|अम्म+|हम्म+",
    "te": r"um+|uh+|hmm+|mm+|అ{2,}|ఆ{2,}|హ్మ్+|మ్మ్+",
    "ta": r"um+|uh+|hmm+|mm+|அ{2,}|ஆ{2,}|ஹ்ம்+|ம்ம்+",
    "zh": r"呃+|嗯{2,}",
}
# Unsupported languages (Portuguese, Urdu, Bengali): only sounds that are no word there ("um" = "a" in pt).
_SAFE_FILLERS = r"uh+|hmm+|mm+"


# "new line" / "new paragraph" as things, not commands: "a new line of products", "the new paragraph reads well"
_OWNED = r"(?<!\ba )(?<!\ban )(?<!\bthe )(?<!\bthis )(?<!\bthat )(?<!\bour )(?<!\byour )(?<!\btheir )" \
         r"(?<!\banother )(?<!\bevery )(?<!\beach )(?<!\bone )(?<!\bbrand )"
_NEW_PARAGRAPH = re.compile(_OWNED + r"\bnew paragraph\b(?! of\b)[,.]?\s*", re.IGNORECASE)
_NEW_LINE = re.compile(_OWNED + r"\bnew line\b(?! (?:of|items?)\b)[,.]?\s*", re.IGNORECASE)


def _drop_filler(m: re.Match[str]) -> str:
    """A hesitation sound goes; the same letters as an abbreviation or a unit stay: "the ER", "5 mm"."""
    word = m.group(1)
    if len(word) > 1 and word.isupper():
        return m.group(0)
    if re.search(r"\d\s*$", m.string[:m.start()]):
        return m.group(0)
    return ""


def basic_cleanup(text, remove_fillers=True, language=None):
    """Offline tidy-up: hesitation sounds, spacing before punctuation, spoken new line/paragraph.

    Language-aware (detected when not given), so other languages' words survive (Portuguese "um").
    """
    text = text or ""
    if remove_fillers:
        code = language or _lang.detect(text, include_unsupported=True) or "en"
        pat = _LANG_FILLERS.get(code, _SAFE_FILLERS)
        text = re.sub(_B1 + "(" + pat + ")" + _B2 + _FILLER_TAIL, _drop_filler, text, flags=re.IGNORECASE)
    text = re.sub(r"\s+([,.!?;:،؛؟。，！？、।۔])", r"\1", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = _NEW_PARAGRAPH.sub("\n\n", text)
    text = _NEW_LINE.sub("\n", text)
    text = re.sub(r"[ \t]+\n", "\n", text)               # no space left hanging before a spoken line break
    return text.strip()


_NEEDS_AI = re.compile(
    r"\b(no wait|scratch that|actually|i mean|new line|new paragraph|bullet|comma|period|question mark|"
    r"quote|all caps|camel case|snake case|um+|uh+|like)\b", re.IGNORECASE)
# Self-corrections, fillers and spoken formatting commands in the other languages: anything the AI
# polish has to resolve. Deliberately broad - a false hit only costs one LLM round trip.
_NEEDS_AI_LANG = re.compile(
    _B1 + r"(?:"
    # es
    r"no,? espera|espera|perd[oó]n|mejor dicho|o sea|digo|quiero decir|bueno|este|eh+|pues|nueva l[ií]nea|"
    r"punto y aparte|coma|punto|"
    # fr
    r"non,? attends|attends|pardon|enfin|je veux dire|plut[oô]t|euh+|ben|bah|genre|nouvelle ligne|virgule|"
    # de
    r"nein,? warte|warte|ich meine|also|äh+m*|ähm|halt|sozusagen|besser gesagt|neue zeile|komma|punkt|"
    # pl
    r"nie,? czekaj|czekaj|to znaczy|znaczy|właściwie|raczej|y{2,}|no|nowa linia|przecinek|kropka|"
    # hu
    r"nem,? várj|várj|vagyis|azaz|illetve|helyesebben|hát|ö{2,}|izé|új sor|vessző|pont|"
    # ro
    r"nu,? stai|stai|adică|de fapt|mai bine zis|ă{2,}|păi|rând nou|virgulă|punct|"
    # uk
    r"ні|зачекай|стривай|тобто|точніше|вірніше|ну|коротше|типу|новий рядок|кома|крапка|"
    # ru
    r"нет|подожди|то есть|вернее|точнее|ну|это самое|короче|типа|значит|новая строка|запятая|точка|"
    # hi
    r"नहीं|रुको|मतलब|यानी|वो|अरे|सॉरी|नई लाइन|कॉमा|"
    # romanized Hindi / Telugu / Tamil (Hinglish, Tenglish, Tanglish)
    r"nahi|nahin|ruko|matlab|yaani|kaadu|aagu|illa|iru|athavathu|sorry|"
    # te
    r"కాదు|ఆగు|ఆగండి|అంటే|అదే|ఏంటంటే|మరి|సారీ|కొత్త లైన్|"
    # ta
    r"இல்லை|இல்ல|இரு|இருங்க|அதாவது|வந்து|அப்புறம்|சரி|சாரி|புது லைன்"
    r")" + _B2 + r"|"
    # zh (no spaces between words)
    r"不对|不是|等一下|等等|我是说|应该是|那个|就是说|然后|嗯|呃|换行|逗号|句号|算了",
    re.IGNORECASE)
_ENDS = set(".!?。！？।۔؟…\"'”’)")
_ADDRESS = re.compile(
    r"^(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:/\S*)?$"          # google.com, docs.site.io/page
    r"|^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$"                                 # name@company.com
    r"|^[\w\-]+\.(?:py|js|ts|tsx|json|md|txt|pdf|docx?|xlsx?|pptx?|csv|png|jpe?g|gif|html?|css|ya?ml|toml|sh|"
    r"zip|mp[34]|wav)$", re.I)                                        # report.pdf, main.py


def is_address(text: str) -> bool:
    """A web address, an email address or a file name on its own: something to type exactly, not a sentence."""
    t = (text or "").strip().rstrip(".。")
    return bool(t) and " " not in t and bool(_ADDRESS.match(t))


def fit_field(text: str, field: str | None) -> str:
    """One-line boxes (address bar, search field, a form's text field) hold a phrase, not prose: drop the full
    stop at the end of a single sentence there. Question and exclamation marks stay; so does every stop in
    longer, multi-sentence text."""
    if field != "single" or not text or "\n" in text:
        return text
    t = text.rstrip()
    if t[-1:] in ".。।۔" and not t.endswith("..") and not re.search(r"[.!?。！？।]\s+\S", t[:-1]):
        return t[:-1]
    return text


CLEAN_MAX_WORDS = 40
_STUTTER = re.compile(r"\b(\w+)\s+\1\b", re.IGNORECASE)
_BIG_NUMBER_WORDS = re.compile(r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|"
                               r"billion|percent)\b", re.IGNORECASE)
_EVERYDAY_CAPITALS = frozenset("""i i'm i'll i've i'd monday tuesday wednesday thursday friday saturday sunday january
february march april may june july august september october november december""".split())


def _near_miss_of_a_term(text: str, terms) -> bool:
    """Does the text contain something that is almost, but not exactly, one of the user's dictionary words?
    (Then the AI should fix the spelling.)"""
    names = [str(t.get("term") if isinstance(t, dict) else t or "").strip().lower() for t in (terms or [])[:200]]
    names = [t for t in names if t]
    if not names:
        return False
    # an unfamiliar name in the middle of a sentence may be one of the user's names misheard ("Shivon"/"Siobhan")
    known = {w for t in names for w in t.split()} | _EVERYDAY_CAPITALS
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for w in sentence.split()[1:]:
            bare = w.strip(".,!?;:\"'()")
            if bare[:1].isupper() and bare.lower() not in known:
                return True
    words = [w.strip(".,!?;:\"'()").lower() for w in text.split()]
    for t in names:
        n = len(t.split())
        for i in range(len(words) - n + 1):
            gram = " ".join(words[i:i + n])
            if gram and gram != t and gram[0] == t[0] and difflib.SequenceMatcher(None, gram, t).ratio() >= 0.72:
                return True
    return False


def already_clean(text: str, persona=None, terms=None) -> bool:
    """Is this transcript already what the user wants typed? Modern speech models return punctuated,
    capitalised sentences; when nothing in it needs fixing, a second AI pass only adds a wait."""
    words = text.split()
    if not (0 < len(words) <= CLEAN_MAX_WORDS):
        return False
    if persona and persona.get("id") in ("chat", "code"):
        return False                                    # those styles rewrite the text (casual / identifiers)
    if _lang.script_of(text) != "Latin" or text[-1] not in ".!?":
        return False
    sentences = re.split(r"(?<=[.!?])\s+", text)
    if len(sentences) > 3 or any(not (s[:1].isupper() or s[:1].isdigit() or s[:1] in "\"'“(") for s in sentences):
        return False                                    # run-on or unpunctuated speech: let the AI shape it
    if _STUTTER.search(text) or _BIG_NUMBER_WORDS.search(text) or "  " in text:
        return False
    return not _near_miss_of_a_term(text, terms)


def quick_format(text, persona=None, max_words=6, language=None, terms=None):
    """Type simple utterances without the AI step (skips an LLM round trip).

    Short phrases are formatted locally; longer text passes only when it is already clean (see
    already_clean). Returns None when the text needs real AI polish. Language-aware: self-corrections/
    fillers of the supported languages go to the AI, Hindi ends with "।" (Chinese: measured in characters,
    ends with "。"), caseless scripts are left as they are.
    """
    text = (text or "").strip()
    words = text.split()
    if is_address(text):
        return text.rstrip(".。")                       # "google.com": exactly as said, no capital, no stop
    if not words or _NEEDS_AI.search(text) or _NEEDS_AI_LANG.search(text):
        return None
    if persona and persona.get("id") == "code":
        return None
    code = language or _lang.detect(text)
    n_cjk = len(_lang.CJK_RE.findall(text))
    if len(words) > max_words or n_cjk > max_words * 2:
        return no_dashes(text) if already_clean(text, persona, terms) else None
    out = basic_cleanup(text, language=code)
    if not out:
        return None
    if persona and persona.get("id") == "chat":
        return out.rstrip(".。।۔")
    out = out[:1].upper() + out[1:]                   # no-op for scripts without letter case
    if out[-1] not in _ENDS and re.match(rf"[{_WCH}]", out[-1]):
        # romanized Hinglish etc. ends like English, not with the danda
        latin = _lang.script_of(out) == "Latin"
        out += "." if latin else _lang.end_punct(code or ("zh" if n_cjk else None))
    return out


_DASH_SPACED = re.compile(r"\s*[—–]\s*")
_NUM_RANGE = re.compile(r"(?<=\d)\s*[—–]\s*(?=\d)")


def no_dashes(text: str) -> str:
    """Replace em/en dashes used as punctuation: "a — b" -> "a, b"; number ranges "3–5" -> "3-5"."""
    if not text or ("—" not in text and "–" not in text):
        return text
    text = _NUM_RANGE.sub("-", text)
    out = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped[:1] in ("—", "–"):                       # a dash used as a list bullet
            line = line[:len(line) - len(stripped)] + "- " + stripped[1:].lstrip()
        line = _DASH_SPACED.sub(", ", line)
        line = re.sub(r",\s*([.,;:!?])", r"\1", line)        # "end —." -> "end."
        line = re.sub(r",\s*$", "", line)
        out.append(line)
    return "\n".join(out)
