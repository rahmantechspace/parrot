"""Voice actions: short spoken commands that control the app instead of being typed.

`parse_action` only fires when the WHOLE utterance is a command ("send it",
"scratch that", "select all"), so ordinary dictation that merely contains
these words ("please send the report to John") is never hijacked. Matching
ignores case and punctuation; leading hesitations ("um", "uh") are dropped
and a trailing "please" is accepted for the non-sending commands. The caller
strips "Hey Parrot" first (core.split_wake_phrase).

Grammar (after normalisation):

    send          send | send it | send that | send message | send the message |
                  press/hit enter | press/hit return                          -> Enter
    newline       new line | newline | next line | line break                  -> Enter, or Shift+Enter in chat apps
    paragraph     new paragraph | next paragraph                               -> the newline twice
    undo          undo | undo that | undo it                                   -> Ctrl+Z
    undo_last     scratch that | scratch it | strike that | delete that |
                  remove that                                                  -> undo (Parrot's last paste)
    redo          redo | redo that                                             -> Ctrl+Y
    select_all    select all | select everything                               -> Ctrl+A
    copy          copy | copy that | copy it                                   -> Ctrl+C
    paste         paste | paste it | paste that                                -> Ctrl+V
    cut           cut | cut that | cut it                                      -> Ctrl+X
    delete_word   delete (the) last word | delete (the) previous word          -> Ctrl+Backspace
    tab           tab | press tab | hit tab                                    -> Tab
    escape        press escape | hit escape | press esc                        -> Esc  (bare "cancel"/"escape" are
                                                                                  plausible dictation, so not matched)
    go_end        go to the end | go to end | go to the bottom | jump to the end   -> Ctrl+End
    go_start      go to the start/beginning/top | go to start | jump to the start  -> Ctrl+Home
    cancel        stop | never mind | nevermind | cancel that                  -> nothing sent; the integrator
                                                                                  discards the recording

"Delete the last sentence" is deliberately not supported: no OS has a
reliable sentence-wise delete, so only the last word is offered.

"Scratch that" limitation: Parrot inserts text with one Ctrl+V, and most
editors undo a paste in a single step, so one Ctrl+Z removes it. Apps that
merge the paste with earlier typing into one undo step, or that have no undo
(some terminals and web forms), may undo more or nothing.

Keys are logical actions mapped per OS (Ctrl+Z on Windows, Cmd+Z on macOS); none
uses Alt/Option or the Windows key.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

# Keys are logical actions (see platform.base.KEY_ACTIONS); each OS maps them to its own shortcut
# (undo = Ctrl+Z on Windows, Cmd+Z on macOS). None of them uses Alt/Option or the Windows key.


@dataclass(frozen=True)
class Action:
    kind: str                      # "keys" | "newline" | "paragraph" | "undo_last" | "cancel"
    name: str                      # canonical command id, e.g. "send", "select_all"
    keys: tuple = ()               # logical key actions for kind == "keys" (and "undo_last")
    phrase: str = field(default="", compare=False)   # the normalised utterance that matched

    def describe(self) -> str:
        """Short feedback text for the overlay / parrot bubble."""
        return _DESCRIPTIONS.get(self.name, self.name.replace("_", " ").capitalize())


_DESCRIPTIONS = {
    "send": "Sent ⏎",
    "newline": "New line ↵",
    "paragraph": "New paragraph ¶",
    "undo": "Undone",
    "undo_last": "Scratched that",
    "redo": "Redone",
    "select_all": "Selected all",
    "copy": "Copied",
    "paste": "Pasted",
    "cut": "Cut",
    "delete_word": "Deleted last word",
    "tab": "Tab ⇥",
    "escape": "Escape",
    "go_end": "Jumped to the end",
    "go_start": "Jumped to the start",
    "cancel": "Cancelled",
    "delete_selection": "Removed",
}

# name -> (kind, chords, phrases, polite: allow trailing "please")
_GRAMMAR = {
    "send": ("keys", ("enter",), (
        "send", "send it", "send that", "send this", "send message", "send the message", "send now",
        "press enter", "hit enter", "press return", "hit return"), False),
    "newline": ("newline", (), ("new line", "newline", "next line", "line break"), True),
    "paragraph": ("paragraph", (), ("new paragraph", "next paragraph"), True),
    "undo": ("keys", ("undo",), ("undo", "undo that", "undo it", "undo this"), True),
    "undo_last": ("undo_last", ("undo",), (
        "scratch that", "scratch it", "scratch this", "strike that", "delete that", "remove that",
        "remove it", "delete it", "erase that", "clear that", "remove the text", "remove the text here",
        "delete the text", "delete the text here", "remove this text", "delete this text", "remove that text",
        "delete that text", "erase the text"), True),
    "redo": ("keys", ("redo",), ("redo", "re do", "redo that", "redo it"), True),
    "select_all": ("keys", ("select_all",), ("select all", "select everything", "select all text"), True),
    "copy": ("keys", ("copy",), ("copy", "copy that", "copy it", "copy this"), True),
    "paste": ("keys", ("paste",), ("paste", "paste it", "paste that", "paste this"), True),
    "cut": ("keys", ("cut",), ("cut", "cut that", "cut it", "cut this"), True),
    "delete_word": ("keys", ("delete_word",), (
        "delete the last word", "delete last word", "delete the previous word", "delete previous word",
        "delete that word"), True),
    "tab": ("keys", ("tab",), ("tab", "press tab", "hit tab"), True),
    "escape": ("keys", ("escape",), ("press escape", "hit escape", "press esc", "hit esc"), True),
    "go_end": ("keys", ("doc_end",), (
        "go to the end", "go to end", "go to the bottom", "go to bottom", "jump to the end",
        "jump to end", "move to the end"), True),
    "go_start": ("keys", ("doc_start",), (
        "go to the start", "go to start", "go to the beginning", "go to beginning", "go to the top",
        "go to top", "jump to the start", "jump to start", "jump to the beginning", "jump to the top",
        "move to the start", "move to the beginning"), True),
    "cancel": ("cancel", (), ("stop", "never mind", "nevermind", "cancel that"), False),
}

# The same commands in the other supported languages (whole utterance only, like the English ones).
# Matching is accent-/diacritic-insensitive (see normalize), and Chinese is listed in Simplified and
# Traditional because Whisper writes either.
_ML_PHRASES = {
    "send": (
        "envía", "envíalo", "envíala", "enviar", "envía el mensaje", "mándalo", "mándala", "manda", "envíalo ya",
        "envoie", "envoyer", "envoie le", "envoie la", "envoie ça", "envoie le message", "envoyez",
        "senden", "absenden", "abschicken", "schick es ab", "schick ab", "sende", "schicken", "schick es",
        "wyślij", "wyślij to", "wysłać", "wyślij wiadomość",
        "küldd", "küldd el", "elküld", "küldés", "küldd el az üzenetet",
        "trimite", "trimite l", "trimite o", "trimite mesajul", "trimite asta",
        "отправь", "отправить", "отправляй", "отправь сообщение", "отправь это", "отсылай",
        "надішли", "надійшли", "надішліть", "відправ", "надіслати", "відправити", "надішли повідомлення",
        "发送", "發送", "发出去", "發出去", "发送消息", "發送訊息", "发吧", "發吧",
        "भेजो", "भेज", "भेज दो", "भेजें", "भेज दीजिए", "सेंड करो", "सेंड कर दो", "सेंड",
        "bhejo", "bhej do", "send karo", "send kar do",                        # Hinglish (romanized)
        "పంపు", "పంపించు", "పంపండి", "పంపేయ్", "సెండ్ చెయ్యి", "సెండ్ చేయి", "send చెయ్యి", "send చేయి", "send cheyyi", "pampu",
        "அனுப்பு", "அனுப்புங்க", "அனுப்பவும்", "அனுப்பிடு", "சென்ட் பண்ணு", "send பண்ணு", "send pannu", "anuppu"),
    "newline": (
        "nueva línea", "línea nueva", "salto de línea", "siguiente línea",
        "nouvelle ligne", "à la ligne", "retour à la ligne", "ligne suivante",
        "neue zeile", "nächste zeile", "zeilenumbruch",
        "nowa linia", "nowy wiersz", "następna linia",
        "új sor", "következő sor", "sortörés",
        "rând nou", "linie nouă", "rândul următor",
        "новая строка", "новую строку", "с новой строки", "перенос строки", "следующая строка",
        "новий рядок", "з нового рядка", "наступний рядок",
        "换行", "換行", "另起一行", "下一行",
        "नई लाइन", "नयी लाइन", "अगली लाइन", "न्यू लाइन", "nayi line", "nai line", "agli line",
        "కొత్త లైన్", "కొత్త లైను", "తర్వాతి లైన్", "న్యూ లైన్",
        "புது லைன்", "புதிய வரி", "அடுத்த வரி", "நியூ லைன்", "அடுத்த லைன்"),
    "paragraph": (
        "nuevo párrafo", "punto y aparte", "nouveau paragraphe", "neuer absatz", "nowy akapit", "új bekezdés",
        "paragraf nou", "новый абзац", "новий абзац", "新段落", "另起一段", "नया पैराग्राफ", "కొత్త పేరా", "புதிய பத்தி"),
    "undo": (
        "deshacer", "deshaz", "deshazlo", "annule", "annuler", "défais", "rückgängig", "rückgängig machen",
        "mach das rückgängig", "cofnij", "cofnij to", "cofnąć", "visszavonás", "vond vissza", "visszavon",
        "anulează", "anulează asta", "отмени", "отменить", "скасуй", "скасувати", "відміни",
        "撤销", "撤銷", "撤回", "अनडू", "अनडू करो", "पूर्ववत करो", "undo karo", "అన్‌డు చెయ్యి", "అన్డు చెయ్యి", "undo చెయ్యి",
        "అన్‌డు", "அன்டூ பண்ணு", "undo பண்ணு", "அன்டூ"),
    "undo_last": (
        "borra eso", "bórralo", "bórrala", "elimina eso", "quita eso",
        "efface ça", "efface", "supprime ça", "efface le",
        "lösch das", "lösche das", "streich das", "weg damit",
        "usuń to", "skasuj to", "wymaż to",
        "töröld", "töröld ezt", "töröld azt", "ezt töröld",
        "șterge asta", "șterge", "șterge l", "elimină asta",
        "удали это", "сотри это", "удали", "сотри",
        "видали це", "зітри це", "видали", "зітри",
        "删掉", "刪掉", "删除", "刪除", "删了", "刪了",
        "मिटा दो", "हटा दो", "डिलीट करो", "मिटाओ", "इसे मिटा दो", "इसे हटा दो", "mita do", "hata do",
        "delete karo",
        "తీసేయ్", "అది తీసేయ్", "తొలగించు", "డిలీట్ చెయ్యి", "delete చెయ్యి",
        "அதை நீக்கு", "நீக்கு", "அழி", "அழிச்சிடு", "டெலீட் பண்ணு", "delete பண்ணு"),
    "select_all": (
        "selecciona todo", "seleccionar todo", "sélectionne tout", "tout sélectionner", "sélectionner tout",
        "alles auswählen", "alles markieren", "wähle alles aus", "markiere alles",
        "zaznacz wszystko", "wybierz wszystko",
        "jelöld ki az egészet", "mindent kijelöl", "jelölj ki mindent", "összes kijelölése",
        "selectează tot", "selectează totul",
        "выдели всё", "выделить всё", "выдели весь текст", "виділи все", "виділити все",
        "全选", "全選", "选择全部", "選擇全部",
        "सब सेलेक्ट करो", "सब सिलेक्ट करो", "सब कुछ सेलेक्ट करो", "सेलेक्ट ऑल", "सिलेक्ट ऑल", "sab select karo", "sab select kar do", "select all karo",
        "అన్నీ సెలెక్ట్ చెయ్యి", "అన్నీ ఎంచుకో", "సెలెక్ట్ ఆల్", "select all చెయ్యి",
        "எல்லாம் செலக்ட் பண்ணு", "அனைத்தையும் தேர்ந்தெடு", "செலக்ட் ஆல்", "select all பண்ணு"),
    "cancel": (
        "olvídalo", "déjalo", "cancela", "cancelar", "no importa",
        "laisse tomber", "oublie", "oublie ça", "peu importe",
        "vergiss es", "egal", "abbrechen", "lass es", "schon gut",
        "nieważne", "nie ważne", "anuluj", "zapomnij", "daj spokój",
        "mindegy", "hagyd", "felejtsd el", "mégse", "hagyjuk",
        "las o baltă", "nu contează", "renunță", "uită",
        "неважно", "не важно", "забудь", "отмена", "стоп",
        "неважливо", "не важливо", "облиш", "забудь про це",
        "算了", "取消", "不用了", "算了吧",
        "रहने दो", "छोड़ो", "कैंसल करो", "कैंसल", "जाने दो", "rehne do", "rahne do", "chhodo", "cancel karo", "jaane do",
        "vaddu", "vadileyi", "venam", "vendam", "cancel pannu",
        "వద్దు", "వదిలేయ్", "క్యాన్సిల్", "క్యాన్సిల్ చెయ్యి", "పర్లేదు వదిలేయ్",
        "வேண்டாம்", "விடு", "விடுங்க", "கேன்சல்", "கேன்சல் பண்ணு"),
}
_POLITE_TAIL = re.compile(r" (?:please|por favor|s il te plait|s il vous plait|bitte|prosze|kerlek|te rog|va rog|"
                          r"пожалуйста|будь ласка|कृपया|దయచేసి|தயவுசெய்து)$")
_POLITE_HEAD = re.compile(r"^(?:please|por favor|bitte|prosze|kerlek|te rog|пожалуйста|будь ласка|请|請|कृपया|"
                          r"దయచేసి|తయవుచేసి|தயவுசெய்து) ?")

_LEADING_FILLER = re.compile(r"^(?:(?:um+|uh+|uhm+|erm+|er|ah+|ahm+|hmm+|mm+|euh+|eh+|ehm+|oh+|y{2,}|a{2,}|o{3,}|"
                             r"э+|эм+|е+|ем+|ну|嗯|呃|अम्म|उम्म)\s*)+")
_MAX_WORDS = 6

# Diacritics that don't change which command was meant: Latin accents, Devanagari nukta (and danda);
# plus a few letter variants Whisper uses interchangeably.
_DROP_MARKS = re.compile("[̀-़ًͯ-ٰٟ।॥]")
_LETTER_MAP = str.maketrans({"ё": "е", "ँ": "ं", "\u200c": None, "\u200d": None})


def normalize(transcript: str) -> str:
    """'  Send it! ' -> 'send it'; 'New-line.' -> 'new line'; '¡Envíalo!' -> 'envialo'."""
    import unicodedata
    t = unicodedata.normalize("NFD", (transcript or "").lower().replace("’", "'"))
    t = unicodedata.normalize("NFC", _DROP_MARKS.sub("", t)).translate(_LETTER_MAP)
    t = re.sub(r"[-_/']", " ", t)
    t = re.sub(r"[^\w\sऀ-෿]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return _LEADING_FILLER.sub("", t).strip()


_PHRASES: dict = {}
for _name, (_kind, _keys, _phrases, _polite) in _GRAMMAR.items():
    for _p in _phrases + _ML_PHRASES.get(_name, ()):
        _PHRASES.setdefault(normalize(_p), (_name, _kind, _keys, _polite))


_LITERAL = re.compile(r"^(?:please\s+)?(?:type|type in|type out|enter)\s*[:,]?\s+(.+?)(?:[,\s]+please)?[\s.!]*$",
                      re.I)
_NOT_LITERAL = re.compile(r"^(?:a|an|the|some|me|my|our|your|this|that|it|up|out|reply|response|email|e-mail|"
                          r"message|note|summary|paragraph|letter)\b", re.I)


_REMOVAL = re.compile(
    r"^(?:(?:can|could|would|will) you\s+|please\s+)?(?:remove|delete|clear|erase)"
    r"(?:\s+(?:the|this|that|all|all the|all of the|these|those))?"
    r"(?:\s+(?:text|selection|selected text|highlighted text|highlighted part|words?|lines?|it|them))?"
    r"(?:\s+(?:here|there|please|for me))*[\s?.!]*$", re.I)

DELETE_SELECTION = Action(kind="keys", name="delete_selection", keys=("delete",))


def is_removal(instruction: str) -> bool:
    """ "Can you remove the text here?" / "delete this" / "clear it" - nothing to write, just remove."""
    return bool(_REMOVAL.match((instruction or "").strip()))


def literal_text(transcript: str) -> str | None:
    """ "Type learn.com please" -> "learn.com": short things to type exactly as said.
    Longer or descriptive requests ("type a reply to John") are not literal - the assistant writes those."""
    m = _LITERAL.match((transcript or "").strip())
    if not m:
        return None
    text = m.group(1).strip().strip('"\'“”')
    if not text or _NOT_LITERAL.match(text) or len(text.split()) > 6:
        return None
    return text


def parse_action(transcript: str) -> Action | None:
    """Return the Action if the whole utterance is a voice command, else None."""
    t = normalize(transcript)
    if not t or t.count(" ") >= _MAX_WORDS + 1:
        return None
    hit = _PHRASES.get(t)
    if hit is None:
        bare = _POLITE_HEAD.sub("", _POLITE_TAIL.sub("", t)).strip()
        if bare != t:
            hit = _PHRASES.get(bare)
            if hit is not None and not hit[3]:
                hit = None                  # "send please" / "stop please" read like dictation
    if hit is None:
        return None
    name, kind, keys, _ = hit
    return Action(kind=kind, name=name, keys=keys, phrase=t)


# --------------------------------------------------------------------------- per-app behaviour

def is_chat_app(ctx) -> bool:
    """Chat apps (and chat web apps in a browser) take Shift+Enter for a new line."""
    from parrot.apps import is_chat
    return ctx is not None and is_chat(ctx)


def chords_for(action: Action, ctx=None) -> list:
    """The logical key actions `perform` would press."""
    if action.kind == "cancel":
        return []
    if action.kind in ("newline", "paragraph"):
        nl = "shift_enter" if is_chat_app(ctx) else "enter"
        return [nl] * (2 if action.kind == "paragraph" else 1)
    return list(action.keys)


def unavailable(action: Action, ctx=None) -> tuple | None:
    """(title, hint) when this command must not be pressed in the app in front, else None.

    A terminal has no "new line": Enter runs whatever is typed, so only the explicit "send" / "press enter"
    may press it. It has no undo either, so "scratch that" would claim a removal that never happened."""
    if ctx is None or "terminal" not in (getattr(ctx, "categories", None) or ()):
        return None
    if action.kind in ("newline", "paragraph"):
        return "Enter would run this", "Say “press enter” when you want to run it"
    if action.kind == "undo_last" or action.name in ("undo", "redo"):
        return "Terminals can't undo", "Delete it with the keyboard"
    return None


# --------------------------------------------------------------------------- last insertion

_last_lock = threading.Lock()
_last_insertion: tuple | None = None      # (text, monotonic time)


def remember_insertion(text: str) -> None:
    """Record the text Parrot just pasted (call after every successful insert)."""
    global _last_insertion
    with _last_lock:
        _last_insertion = (text, time.monotonic()) if text else None


def last_insertion() -> str | None:
    with _last_lock:
        return _last_insertion[0] if _last_insertion else None


def forget_insertion() -> None:
    remember_insertion("")


# --------------------------------------------------------------------------- perform

def perform(action: Action, send: Callable[[str], object] | None = None, ctx=None) -> bool:
    """Execute `action` by pressing its keys through `send(key_action)` (default: the platform backend).

    Returns True when every key was delivered (a sender returning None counts as success). "cancel" sends
    nothing and returns True: the caller discards the recording. "undo_last" undoes once and forgets the
    remembered insertion.
    """
    keys = chords_for(action, ctx)
    if send is None:
        from parrot.backend import platform
        send = platform.get().send_key_action
    ok = True
    for i, key in enumerate(keys):
        if i:
            time.sleep(0.02)
        result = send(key)
        ok = ok and (result is None or bool(result))
    if action.kind == "undo_last":
        forget_insertion()
    return ok
