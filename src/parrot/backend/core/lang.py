"""Language helpers: fast offline language detection, per-language conventions, wake phrase.

Supported languages: en + hi (Hindi), es (Spanish), fr (French), ru (Russian), zh (Mandarin, Simplified),
uk (Ukrainian), pl (Polish), hu (Hungarian), ro (Romanian), de (German), te (Telugu), ta (Tamil).

    detect(text)            -> "en" | "hi" | ... | None   (script + stopword heuristics, no I/O, ~µs);
                               romanized Hinglish / Tenglish / Tanglish is "hi" / "te" / "ta" too
    resolve(text, settings) -> detect(), corrected by settings["spoken_languages"] (e.g. Ukrainian that
                               Whisper wrote as Russian, Hindi that it wrote in Urdu script)
    name(code)              -> "Spanish"
    script(code)            -> "Latin" | "Devanagari" | "Cyrillic" | "Han" | "Telugu" | "Tamil"
    script_of(text)         -> dominant script of a text (or None)
    end_punct(code)         -> sentence-final full stop ("।" hi, "。" zh, "." otherwise)
    split_wake_phrase(text) -> the command after "Hey Parrot" in any supported language, else None
    lcid_matches(code, sapi_language_attr) -> does a SAPI voice token speak this language?

Text in other languages is never labelled as a supported one on purpose: Portuguese, Arabic, Urdu
and Bengali are recognised just enough to return None (so e.g. Portuguese isn't "polished" as Spanish). Everything here is pure Python and never raises on odd input.
"""

from __future__ import annotations

import re

LANGS = {
    "en": ("English", "English"),
    "hi": ("Hindi", "हिन्दी"),
    "es": ("Spanish", "Español"),
    "fr": ("French", "Français"),
    "ru": ("Russian", "Русский"),
    "zh": ("Chinese", "中文"),
    "uk": ("Ukrainian", "Українська"),
    "pl": ("Polish", "Polski"),
    "hu": ("Hungarian", "Magyar"),
    "ro": ("Romanian", "Română"),
    "de": ("German", "Deutsch"),
    "te": ("Telugu", "తెలుగు"),
    "ta": ("Tamil", "தமிழ்"),
}
SUPPORTED = tuple(LANGS)

_SCRIPT_OF_LANG = {"en": "Latin", "es": "Latin", "fr": "Latin", "pl": "Latin", "hu": "Latin", "ro": "Latin",
                   "de": "Latin", "hi": "Devanagari", "ru": "Cyrillic", "uk": "Cyrillic", "zh": "Han",
                   "te": "Telugu", "ta": "Tamil"}

# Windows primary language ids (low 10 bits of an LCID) -> our codes; SAPI tokens list hex LCIDs ("409;9").
_PRIMARY_LANGID = {0x09: "en", 0x39: "hi", 0x0A: "es", 0x0C: "fr", 0x19: "ru", 0x04: "zh",
                   0x22: "uk", 0x15: "pl", 0x0E: "hu", 0x18: "ro", 0x07: "de", 0x4A: "te", 0x49: "ta"}


def stt_hint(settings) -> str | None:
    """Language hint for speech-to-text from the user's chosen languages, e.g. "Hindi and English"."""
    codes = [c for c in spoken_languages(settings) if c in LANGS]
    if not codes:
        return None
    names = [LANGS[c][0] for c in codes]
    text = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    if len(names) > 1:
        text += " (sometimes mixed in one sentence)"
    return text


def name(code: str | None) -> str:
    """English name of a language code ("es" -> "Spanish"); unknown codes are returned unchanged."""
    return LANGS.get(code or "", (code or "", ""))[0]


def script(code: str | None) -> str | None:
    return _SCRIPT_OF_LANG.get(code or "")


def end_punct(code: str | None) -> str:
    return {"hi": "।", "zh": "。"}.get(code or "", ".")


# --------------------------------------------------------------------------- scripts

_SCRIPT_RANGES = (
    ("Han", re.compile(r"[㐀-䶿一-鿿豈-﫿]")),
    ("Kana", re.compile(r"[぀-ヿ]")),
    ("Hangul", re.compile(r"[ᄀ-ᇿ㄰-㆏가-힯]")),
    ("Devanagari", re.compile(r"[ऀ-ॿ]")),
    ("Bengali", re.compile(r"[ঀ-৿]")),
    ("Gurmukhi", re.compile(r"[\u0a00-\u0a7f]")),
    ("Gujarati", re.compile(r"[\u0a80-\u0aff]")),
    ("Odia", re.compile(r"[\u0b00-\u0b7f]")),
    ("Tamil", re.compile(r"[\u0b80-\u0bff]")),
    ("Telugu", re.compile(r"[\u0c00-\u0c7f]")),
    ("Kannada", re.compile(r"[\u0c80-\u0cff]")),
    ("Malayalam", re.compile(r"[\u0d00-\u0d7f]")),
    ("Cyrillic", re.compile(r"[Ѐ-ӿ]")),
    ("Arabic", re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")),
    ("Latin", re.compile(r"[A-Za-zÀ-ɏȘ-ț]")),
)
# One CJK character carries about as much as a short word; weigh it up against Latin letters.
_WEIGHT = {"Han": 3.0, "Kana": 3.0, "Hangul": 2.0}
CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]")


# The scripts of India's languages. Speakers of these type them in English letters in chat, and Parrot writes
# them that way unless "Native script" is chosen, whether or not the language is one Parrot has a name for
# (Kannada, Gujarati, Marathi, Malayalam, Punjabi, Bengali, Odia).
INDIC = frozenset({"Devanagari", "Bengali", "Gurmukhi", "Gujarati", "Odia", "Tamil", "Telugu", "Kannada",
                   "Malayalam"})
_NO_LANGUAGE_OF_OURS = frozenset({"Gurmukhi", "Gujarati", "Odia", "Kannada", "Malayalam"})


def has_indic(text: str) -> bool:
    """Is any of the text written in an Indian script?"""
    return any(sc in INDIC for sc in script_counts(text))


def script_counts(text: str) -> dict:
    counts = {}
    for sc, rx in _SCRIPT_RANGES:
        n = len(rx.findall(text or ""))
        if n:
            counts[sc] = n
    return counts


def script_of(text: str) -> str | None:
    """Dominant script. A non-Latin script wins when it is a real part of the text (code-switching)."""
    counts = script_counts(text)
    if not counts:
        return None
    latin = counts.get("Latin", 0)
    others = {k: v * _WEIGHT.get(k, 1.0) for k, v in counts.items() if k != "Latin"}
    if others:
        best = max(others, key=lambda code: others[code])
        if others[best] >= 0.25 * latin:
            return best
    return "Latin" if latin else None


# --------------------------------------------------------------------------- detection

_UNSUPPORTED = {"pt", "ar", "ur", "bn"}

# Arabic script (unsupported: Arabic, Urdu) - told apart only so callers that ask can protect the text.
_URDU_LETTERS = set("ٹڈڑںےھۓہ")
_URDU_WORDS = {"ہے", "ہیں", "کے", "کی", "کا", "میں", "نہیں", "یہ", "وہ", "کیا", "کو", "سے", "بھی", "ہوں"}

# Cyrillic: Ukrainian vs Russian letters and very common words.
_UK_LETTERS, _RU_LETTERS = set("іїєґ"), set("ыэъё")
_UK_WORDS = set("що це і й та як з для ви ми вони він вона буде було дуже також привіт дякую так ні "
                "мені тобі його її чи коли де чому який яка зараз сьогодні завтра будь ласка".split())
_RU_WORDS = set("что это и как с для вы мы они он она будет было очень тоже привет спасибо да нет мне тебе "
                "его её ли когда где почему какой какая сейчас сегодня завтра пожалуйста".split())

_STOPWORDS = {
    "en": set("the a an and or but is are was were be been to of in on at for with this that it i you we they he she "
              "my your our not do does did have has had will would can could should what how why when where which "
              "who please there here just so if from as by about me him her them".split()),
    "es": set("el la los las un una unos unas y o pero es son era fue está están estoy de del al en con por para "
              "que qué como cómo cuando cuándo donde dónde este esta esto eso ese mi mis tu tus su sus nos no sí "
              "muy más también ya lo le les se me te yo tú él ella nosotros hay pues porque entonces hola "
              "gracias bueno vale uno tres ahora hoy mañana usted ustedes tengo tiene puedo quiero".split()),
    "fr": set("le la les un une des et ou mais est sont était été être de du au aux en dans avec pour par que "
              "qui quoi comment pourquoi quand où ce cette ces cet mon ma mes ton ta tes son sa ses nous vous "
              "ils elles je tu il elle ne pas plus très aussi oui non c'est j'ai il y a bonjour merci alors "
              "donc euh ben voilà à se sur vers ça cela demain fait faire va vais peux veux leur lui".split()),
    "de": set("der die das den dem des ein eine einen einem und oder aber ist sind war waren sein bin bist zu "
              "von mit für auf im in an nicht ich du er sie es wir ihr mein dein kein auch noch schon sehr "
              "was wie warum wann wo wer welche welcher bitte danke ja nein heute morgen hallo also dass "
              "habe hast hat haben wird werden kann können".split()),
    "pl": set("i w z na do nie to jest są był była się że ale jak co czy dla od po przez ja ty on ona my wy "
              "oni jego jej mój moja twój bardzo też jeszcze już tak dziękuję proszę dzisiaj jutro cześć "
              "gdzie kiedy dlaczego który która mam masz ma możesz".split()),
    "hu": set("a az és vagy de hogy nem is egy van volt lesz én te ő mi ti ők ez ezt azt ebben meg "
              "már még csak nagyon mert ha mint mit miért hogyan hol mikor ki melyik köszönöm kérlek "
              "igen holnap ma szia vagyok vagyunk kell lehet".split()),
    "ro": set("și sau dar este sunt era fost fi de la în pe cu pentru din nu da eu tu el ea noi voi ei ele "
              "meu mea tău ta foarte deja încă ce cum când unde cine care mulțumesc vă rog azi "
              "mâine bună salut am ai are avem pot poți".split()),
    # unsupported, only so Portuguese is not mistaken for Spanish:
    "pt": set("os as um uma uns umas é são foi estão estou do da dos das no na nos nas em isto isso essa "
              "você vocês ele ela não sim muito também já eu obrigado obrigada então né vou dois três "
              "agora hoje amanhã tenho tem posso quero".split()),
}
# Romanized Hindi / Telugu / Tamil (Hinglish, Tenglish, Tanglish): frequent words that are not English.
_ROMANIZED = {
    "hi": set("hai hain kya nahi nahin acha accha achha matlab kar karo kardo karna karke ho gaya gayi mein aur "
              "ki ka ke bhi toh yaar bas abhi kal aaj raha rahi rahe hoon hun tha thi ko baje wala wali mujhe "
              "tum aap hum kaise kyun kyon kahan kitna kitne bahut bhai haan bana banao batao bata samjhao "
              "chalo dekho likho likh isko usko yeh woh ruko thoda jaldi".split()),
    "te": set("enti ela cheppu chey cheyyi ledu undi nenu nuvvu meeru repu ninna kaadu avunu chala baagundi "
              "ekkada enduku vastanu vellu andi emiti evaru eppudu pampu raasi maarchu cheyandi unnanu "
              "unnaru aagu manam lo ga kaludam cheddam chustanu pampandi eeroju ivvala adi idi "
              # everyday chat Tenglish (from real dictations)
              "sare sar mari veldama veldam podham podam poddam inni gantalaku gantlaku bayalderdam "
              "kanipistundi kanipistunnadi unnaava unnava sangathi em emi vastunnava vastava vachava "
              "cheppandi chesthe chesthanu chestha pothadi ayindi aindi kada ra enduku emaindi".split()),
    "ta": set("enna eppadi pannu pannunga illa iruku irukku naan nee naalaikku inniki romba vaa ponga sollu "
              "enga yaaru eppo edhu venam venum iruken panren varen anuppu maathu ezhudhu iru athavathu "
              "sari seri naama naalai indru paarkkiren varuven sandhippom anuppungal ungal enakku".split()),
}
# Letters / endings that point at one Latin-script language.
_LATIN_HINTS = {
    "es": re.compile(r"[ñ¿¡]|\b\w+ción\b", re.I),
    "fr": re.compile(r"[èêëœùûï]|\b(?:qu'|l'|d'|j'|n'|c')\w", re.I),
    "de": re.compile(r"ß|\b\w*[äü]\w*|\b\w+(?:ung|lich|keit|heit)\b", re.I),
    "pl": re.compile(r"[ąćęłńśźż]", re.I),
    "hu": re.compile(r"[őű]|\b\w+(?:ság|ség|ban|ben|nak|nek)\b", re.I),
    "ro": re.compile(r"[ășşțţ]|\b\w{3,}(?:ește|ului|ție|ția|iei|lor)\b|\b\w{3,}(?<!f)ul\b", re.I),
    "pt": re.compile(r"[ãõ]|\b\w+ção\b|\b\w+ções\b", re.I),
}


def _detect_arabic_script(text: str) -> str:
    ur = sum(2 for ch in text if ch in _URDU_LETTERS)
    ur += sum(2 for w in re.findall(r"[؀-ۿ]+", text) if w in _URDU_WORDS)
    ar = sum(1.2 for ch in text if ch in "ةكيىأإؤئ") + 2 * len(re.findall(r"(?<!\S)ال\S{2,}", text))
    return "ur" if ur > ar else "ar"


def _detect_cyrillic(text: str) -> str:
    low = text.lower()
    uk = 2 * sum(ch in _UK_LETTERS for ch in low)
    ru = 2 * sum(ch in _RU_LETTERS for ch in low)
    for w in re.findall(r"[Ѐ-ӿ']+", low):
        uk += w in _UK_WORDS
        ru += w in _RU_WORDS
    return "uk" if uk > ru else "ru"


_TE_ENDINGS = re.compile(r"(?:stundi|tunnadi|nnava|naava|derdam|ddama|thanu|stanu|chindi)$")


def _detect_romanized(words: list, en_score: float) -> str | None:
    """'meeting kal 3 baje hai, nahi nahi, 4 baje' -> "hi" (romanized): >= 2 such words, not fewer than English."""
    scores = {c: sum(w in ws for w in words) for c, ws in _ROMANIZED.items()}
    scores["te"] += sum(1 for w in words if w not in _ROMANIZED["te"] and len(w) >= 6 and _TE_ENDINGS.search(w))
    best = max(scores, key=lambda code: scores[code])
    if scores[best] >= 2 and scores[best] >= en_score and list(scores.values()).count(scores[best]) == 1:
        return best
    return None


def _detect_latin(text: str) -> str | None:
    words = re.findall(r"[a-zà-ÿăâîșşțţąćęłńśźżőű']+", text.lower())
    if not words:
        return None
    roman = _detect_romanized(words, sum(w in _STOPWORDS["en"] for w in words))
    if roman:
        return roman
    scores = {code: 0.0 for code in _STOPWORDS}
    for w in words:
        for code, sw in _STOPWORDS.items():
            if w in sw:
                scores[code] += 1
    for code, rx in _LATIN_HINTS.items():
        scores[code] += 1.5 * len(rx.findall(text))
    best = max(scores, key=lambda code: scores[code])
    top = scores[best]
    if top <= 0:
        return None
    ties = [c for c, s in scores.items() if s == top]
    if len(ties) > 1:
        return "en" if "en" in ties else None
    return best


def detect(text: str, include_unsupported: bool = False) -> str | None:
    """Best-guess language code of `text` (one of SUPPORTED), or None when unsure / unsupported.

    With include_unsupported=True, "pt", "ar", "ur", "bn" are returned for Portuguese, Arabic, Urdu, Bengali
    (only used by callers that must not damage those, e.g. Portuguese "um" is a word, not a filler).
    """
    try:
        t = text or ""
        sc = script_of(t)
        code = None
        if sc == "Han":
            code = None if script_counts(t).get("Kana") else "zh"
        elif sc == "Devanagari":
            code = "hi"
        elif sc == "Bengali":
            code = "bn"
        elif sc == "Telugu":
            code = "te"
        elif sc == "Tamil":
            code = "ta"
        elif sc == "Cyrillic":
            code = _detect_cyrillic(t)
        elif sc == "Arabic":
            code = _detect_arabic_script(t)
        elif sc == "Latin":
            code = _detect_latin(t)
        if code in _UNSUPPORTED and not include_unsupported:
            return None
        return code
    except Exception:
        return None


def spoken_languages(settings) -> list:
    """The user's dictation languages from settings["spoken_languages"] (list or "en, uk"); [] = automatic."""
    try:
        raw = settings.get("spoken_languages") if settings is not None else None
    except Exception:
        raw = None
    if isinstance(raw, str):
        raw = re.split(r"[,;\s]+", raw)
    return [c.strip().lower() for c in raw or [] if isinstance(c, str) and c.strip().lower() in LANGS]


def resolve(text: str, settings=None) -> str | None:
    """detect(text), corrected with the user's configured spoken languages (settings["spoken_languages"]).

    Some speech models take no language hint and sometimes write speech in the wrong script
    (Hindi in Urdu script) or as a neighbouring language (Ukrainian speech written as Russian). If the
    detected language isn't one the user speaks, but exactly one of their languages uses the text's
    script - or, for a non-Latin text, exactly one of them is non-Latin - that one is meant; the polish
    prompt then puts the text back into that language/script.
    """
    code = detect(text)
    prefs = spoken_languages(settings)
    if not prefs or code in prefs:
        return code
    sc = script_of(text)
    if sc in ("Latin", None) or sc in _NO_LANGUAGE_OF_OURS:      # Kannada is not "the user's Hindi, misheard"
        return code
    same = [c for c in prefs if script(c) == sc]
    if len(same) == 1:
        return same[0]
    non_latin = [c for c in prefs if script(c) != "Latin"]
    return non_latin[0] if len(non_latin) == 1 else code


def lcid_matches(code: str | None, language_attr: str) -> bool:
    """SAPI token "Language" attribute (hex LCIDs, ';'-separated, e.g. "409;9") speaks `code`?"""
    if not code:
        return False
    for part in (language_attr or "").split(";"):
        try:
            lcid = int(part.strip(), 16)
        except ValueError:
            continue
        if _PRIMARY_LANGID.get(lcid & 0x3FF) == code:
            return True
    return False


# --------------------------------------------------------------------------- wake phrase

# "Hey" as Whisper writes it in the supported languages.
_HEY_LATIN = (r"hey|hei|hej|ei|hi|hello|hallo|halo|ok|okay|yo|oye|ey|eh|hé|hola|salut|allô|allo|oh|szia|"
              r"cześć|czesc|servus")
_HEY_OTHER = (r"эй|хей|хэй|привет|ей|гей|агов|привіт|хай|"              # ru, uk
              r"अरे|हे|हेय|हेलो|हाय|ओए|ओय|"                               # hi
              r"హే|హాయ్|హలో|హేయ్|ఏయ్|ఓయ్|"                                # te
              r"ஹே|ஹாய்|ஹலோ|ஹேய்|ஏய்|டேய்|"                              # ta
              r"嘿|嗨|喂|哎")                                              # zh
# "Parrot" written, transliterated or translated: names that mean nothing else, so they are safe to act on in
# any dictation.
_PARROT_LATIN = r"parot|parrot[a-z]*|loro|perroquet|papagayo|papagei|papuga|papagáj|papagal"
_PARROT_OTHER = (r"паррот[а-яёії]*|пэррот[а-яё]*|перрот[а-яёії]*|парот[а-яёії]*|пэрот[а-яё]*|"
                 r"перот[а-яёії]*|паррет[а-яё]*|пиррот[а-яё]*|попуга[а-яё]*|папуг[а-яії]*|"               # ru, uk
                 r"पैरट|पैरेट|पैरोट|पेरट|पेरेट|पेरोट|पैरट्ट|पॅरट|पैरिट|पारट|तोते|तोता|"   # hi
                 r"పారట్|పేరట్|ప్యారట్|పెరట్|పారెట్|పేరెట్|పారోట్|పరట్|చిలుక|"          # te
                 r"பேரட்|பாரட்|பேரெட்|பாரெட்|பாரோட்|பரட்|பெரட்|பேரட்டு|கிளி|"            # ta
                 r"帕罗特|帕洛特|派洛特|派罗特|佩罗特|帕若特|帕罗|佩罗|鹦鹉|派瑞特|帕瑞特")   # zh
# "Parrot" as speech-to-text mishears it (seen in real Whisper output). These are also ordinary words and
# people's names ("Hi Barrett", "Hello parents"), so they count only when Parrot knows it was called: a
# recording the wake word started.
_MISHEARD_LATIN = r"[pb](?:a|e|ie|é|è|ai|ae|æ)r{1,2}(?:o|ô|ó|e|a|ö)t{1,2}e?s?|pirate|par{1,2}od|parents?"
_MISHEARD_OTHER = r"пород|парад"
# Whisper sometimes glues the two words together: "Heparrot", and misheard "Éparote".
_MERGED_LATIN = r"(?:h?[eé]|hey|oye|hej)-?parr?ot{1,2}e?s?"
_MERGED_MISHEARD = r"(?:h?[eé]|hey|oye|hej)-?[pb][ae]rr?o?t{1,2}e?s?"
_NOT_LATIN_LETTER = r"(?![a-zà-ÿăâîșşțţąćęłńśźżőű])"
_TAIL_SEP = r"[\s,.:;!?\-–—…\"'“”„«»،؛，。！？、।]*"


def _wake_re(latin: str, other: str, merged: str) -> re.Pattern[str]:
    return re.compile(
        r"^[\W_]*(?:"
        r"(?:(?:" + _HEY_LATIN + r")" + _NOT_LATIN_LETTER + r"|(?:" + _HEY_OTHER + r"))"
        r"[\s\W_]*"
        r"(?:(?:" + latin + r")" + _NOT_LATIN_LETTER + r"|(?:" + other + r"))"
        r"|(?:" + merged + r")" + _NOT_LATIN_LETTER +
        r")" + _TAIL_SEP + r"(.*)$",
        re.IGNORECASE | re.DOTALL)


WAKE_RE = _wake_re(_PARROT_LATIN, _PARROT_OTHER, _MERGED_LATIN)
WAKE_CALLED_RE = _wake_re(_PARROT_LATIN + "|" + _MISHEARD_LATIN, _PARROT_OTHER + "|" + _MISHEARD_OTHER,
                          _MERGED_MISHEARD)


def split_wake_phrase(text: str, called: bool = False) -> str | None:
    """'Hey Parrot, make this formal' / 'Oye Parrot, ...' / 'Привіт, Parrot, ...' -> the command; None if absent.
    "" means the wake phrase alone.

    `called`: the wake word started this recording, so the phrase is known to be there and its mishearings
    ("Hey parents", "Hi pirate") are accepted too. In a plain dictation those are just what the user said.
    """
    m = (WAKE_CALLED_RE if called else WAKE_RE).match(text or "")
    if not m:
        return None
    return m.group(1).strip()
