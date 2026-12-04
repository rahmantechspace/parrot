"""Command-mode routing and the "ask Parrot" assistant.

`classify_command` decides what a spoken command-mode instruction wants:

    "edit"   - transform the selected text and paste the replacement
    "write"  - produce new text at the cursor (draft a reply, compose ...)
    "answer" - the user asked a question: show the answer in the AnswerCard,
               do NOT type it into their document
    "sheet"  - a spreadsheet operation in Excel / Google Sheets

Clear cases are decided by cheap, deterministic heuristics. Only when nothing
matches and an AI client is supplied is the model asked for a one-word label
(hard 4 s budget, heuristics fallback on any error).

`AssistantSession` holds a short Q&A conversation so follow-up questions
("and the lowest?") keep their context.
"""

from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as _FutTimeout

from parrot import logs
from parrot.backend.core import lang as _lang
from parrot.backend.prompts.answers import answer_system_prompt
from parrot.backend.prompts.commands import CLASSIFY_SYSTEM

log = logging.getLogger(__name__)

LABELS = ("edit", "write", "answer", "sheet")

# --------------------------------------------------------------------------- classification

_FILLER = re.compile(
    r"^(?:(?:hey|hi|ok|okay|yo)\s+)?(?:parrot\b[\s,.:!-]*)?(?:(?:um+|uh+|so|okay|ok|alright|right)\b[\s,.]*)*",
    re.I)
_POLITE = re.compile(
    r"^(?:(?:please|kindly|just|now|also|and)\s+|(?:can|could|would|will|shall)\s+(?:you|u|we)\s+(?:please\s+)?|"
    r"let'?s\s+(?:please\s+)?|"
    r"i\s+(?:want|need|would\s+like)\s+you\s+to\s+|i'?d\s+like\s+you\s+to\s+|help\s+me\s+(?:to\s+)?)+",
    re.I)

_QWORD = re.compile(
    r"^(?:what|what's|whats|which|who|who's|whom|whose|when|when's|where|where's|why|why's|how|how's|"
    r"is|are|was|were|am|does|do|did|doesn't|don't|isn't|aren't|should|shall|has|have|had|"
    r"can|could|would|will|may|might)\b", re.I)
_AUX = re.compile(r"^(?:is|are|was|were|am|does|do|did|doesn't|don't|isn't|aren't|should|shall|has|have|had|"
                  r"can|could|would|will|may|might)\b", re.I)
# aux-verb + subject: reads as a question even without "?" ("is this correct", "do we need a visa").
_AUX_Q = re.compile(
    r"^(?:(?:is|are|was|were|isn't|aren't|wasn't|has|have|hasn't|should|shall|would|could|can|will|may|might)\s+"
    r"(?:this|that|it|there|these|those|i|we|you|he|she|they|my|our|your)|"
    r"(?:do|don't)\s+(?:i|we|you|they|people)|"
    r"(?:does|did|doesn't|didn't)\s+(?:this|that|it|he|she|there|the|my|our|your|i|we|you|they))\b", re.I)
_ANSWER_VERBS = re.compile(
    r"^(?:summari[sz]e|sum\s+up|give\s+me\s+(?:a\s+)?(?:summary|tl;?dr|gist|overview|the\s+gist|an?\s+explanation)|"
    r"tl;?dr|explain|tell\s+me|describe|define|analy[sz]e|compare|interpret|clarify|"
    r"find\s+(?:out|me)?|look\s+up|search|list\s+(?:the|all|some)|what\s+about|remind\s+me|"
    r"brainstorm|suggest|recommend|give\s+me\s+(?:some\s+)?(?:ideas|suggestions|tips|examples|options)|"
    r"help\s+me\s+understand|walk\s+me\s+through|calculate\s+(?:the|how|what)|"
    r"i\s+(?:want|need)\s+to\s+know|i\s+wonder|i'?m\s+wondering|any\s+idea)\b", re.I)
_TRANSLATE_FOR_ME = re.compile(r"^translate\b.*\b(?:for\s+me|what\s+(?:it|this)\s+(?:says|means))\b", re.I)
_WRITE_VERBS = re.compile(
    r"^(?:write|draft|compose|reply|respond|answer\s+(?:him|her|them|this\s+(?:email|message|mail))|"
    r"create|generate|type|put|insert|say|tell\s+(?:him|her|them|the\s+team|everyone|my|our|\w+\s+that)|"
    r"ask\s+(?:him|her|them)|let\s+(?:him|her|them)\s+know|email|message|text|sign\s+off|thank)\b", re.I)
_EDIT_VERBS = re.compile(
    r"^(?:make|rewrite|re-write|reword|rephrase|paraphrase|shorten|lengthen|expand|condense|trim|tighten|"
    r"fix|correct|proofread|polish|improve|clean(?:\s+it|\s+this)?\s+up|edit|revise|simplify|"
    r"translate|turn|convert|change|format|reformat|restructure|bulletize|bullet|number|capitali[sz]e|"
    r"uppercase|lowercase|title\s*case|replace|remove|delete|drop|cut|add|append|prepend|insert|"
    r"split|merge|combine|sort|reorder|order|swap|rename|refactor|comment|document|optimi[sz]e|"
    r"tone|soften|strengthen|punch|spice|translate|summari[sz]e\s+(?:this|it)\s+(?:in|into|as|to))\b", re.I)
_SHEET_WORDS = re.compile(
    r"\b(?:add|fill|multiply|divide|subtract|sum|total|totals|average|avg|count|sort|filter|column|columns|"
    r"row|rows|cell|cells|formula|formulas|pivot|chart|freeze|highlight|conditional|vlookup|xlookup|"
    r"percentage|percent|autofill|round|increment|header|headers)\b", re.I)
_SHEET_APP = re.compile(r"excel|google\s*sheets|\bsheets\b|scalc|soffice.*calc|numbers|smartsheet|airtable", re.I)
_QUESTION_CUES = re.compile(r"\b(?:what's|what\s+is|what\s+are|which|who|why|how\s+(?:many|much|do|does|can|to|long|"
                            r"often)|is\s+there|are\s+there|meaning\s+of|difference\s+between)\b", re.I)


# --- other languages (lean: clear cases only; everything else goes to the AI tie-break) ------------
# Polite openers to skip ("can you ...", "please ...").
_ML_POLITE = re.compile(
    r"^(?:(?:por favor|puedes|podrías|s'il te plaît|s'il vous plaît|peux-tu|pourrais-tu|pouvez-vous|bitte|"
    r"kannst du|könntest du|czy możesz|czy mógłbyś|możesz|proszę|kérlek|tudnád|te rog|poți|ai putea|"
    r"пожалуйста|можешь|не мог бы ты|будь ласка|можеш|请|請|帮我|幫我|能不能|可以|कृपया|प्लीज़|प्लीज|"
    r"దయచేసి|ప్లీజ్|தயவுசெய்து|ப்ளீஸ்)[\s,，¿¡]*)+", re.I)
_ML_EDIT = re.compile(
    r"^(?:hazlo|hazla|haz|reescribe|corrige|traduce|acorta|mejora|cambia|convierte|reformula|simplifica|formatea|"
    r"rends|réécris|corrige|traduis|raccourcis|améliore|reformule|transforme|simplifie|"
    r"mach|formuliere|korrigiere|übersetze|kürze|verbessere|ändere|verwandle|"
    r"zrób|przepisz|popraw|przetłumacz|skróć|ulepsz|zmień|przerób|sformułuj|"
    r"tedd|írd át|javítsd|fordítsd|rövidítsd|változtasd|alakítsd|fogalmazd át|"
    r"fă|rescrie|corectează|tradu|scurtează|îmbunătățește|schimbă|transformă|reformulează|"
    r"сделай|перепиши|исправь|переведи|сократи|улучши|измени|преврати|оформи|перефразируй|"
    r"зроби|виправ|переклади|скороти|покращ|зміни|перетвори|перефразуй|"
    # infinitives after "can you ..." (es, fr, pl, ru, uk)
    r"hacer|hacerlo|hacerla|reescribir|corregir|traducir|acortar|mejorar|cambiar|convertir|"
    r"rendre|réécrire|corriger|traduire|raccourcir|améliorer|reformuler|"
    r"poprawić|przepisać|przetłumaczyć|skrócić|zmienić|zrobić|"
    r"сделать|переписать|исправить|перевести|сократить|улучшить|изменить|"
    r"зробити|переписати|виправити|перекласти|скоротити|змінити)(?!\w)"
    # German verb-final after a modal ("kannst du das kürzen")
    r"|(?:kürzen|umschreiben|umformulieren|korrigieren|übersetzen|verbessern|ändern|machen)[\s.!?]*$"
    r"|^[把将將]|改成|改为|改為|改得|翻译|翻譯|润色|潤色|缩短|縮短|改写|改寫|重写|重寫|修改|改正"             # zh
    r"|(?:बना|ठीक कर|सुधार|अनुवाद कर|ट्रांसलेट कर|छोटा कर|बदल)(?:\s*(?:दो|दीजिए|दें|ो|ें)?)?[\s।?]*$"    # hi
    r"|(?:bana do|bana dijiye|bana de|theek karo|thik karo|sudhar do|translate karo|chhota karo|"
    r"badal do|change karo|maarchu|cheyyi|chey|maathu|pannu|pannunga)[\s.?!]*$"   # romanized hi / te / ta
    r"|(?:మార్చు|మార్చండి|సరిచేయి|సరి చెయ్యి|అనువదించు|తగ్గించు|చెయ్యి|చేయి|చేయండి)[\s.?]*$"          # te
    r"|(?:மாற்று|மாத்து|திருத்து|சரி பண்ணு|மொழிபெயர்|சுருக்கு|பண்ணு|பண்ணுங்க|ஆக்கு)[\s.?]*$",       # ta
    re.I)
_ML_WRITE = re.compile(
    r"^(?:escribe|redacta|responde|contesta|écris|rédige|réponds|schreib|schreibe|verfasse|antworte|entwirf|"
    r"napisz|odpowiedz|zredaguj|írj|írd meg|válaszolj|scrie|redactează|răspunde|compune|"
    r"напиши|составь|ответь|сочини|склади|відповідай|створи)(?!\w)"
    r"|^(?:写|寫|起草|回复|回覆)"                                                                          # zh
    r"|(?:लिखो|लिख दो|लिखिए|लिख दीजिए)[\s।]*$"                                                          # hi
    r"|(?:likh do|likho|likhiye|likh dijiye|raasi pettu|raayi|ezhudhu|ezhuthu)[\s.!]*$"  # romanized hi/te/ta
    r"|(?:రాయి|రాసి పెట్టు|రాయండి|రాసివ్వు|రాసి ఇవ్వు)[\s.]*$"                                          # te
    r"|(?:எழுது|எழுதித் தா|எழுதுங்க|எழுதிக் கொடு)[\s.]*$", re.I)                                         # ta
_ML_QUESTION = re.compile(
    r"[?？]\s*$|^¿"
    r"|^(?:qué|cómo|por qué|cuál|cuáles|cuándo|dónde|quién|quiénes|cuánto|cuánta|cuántos|cuántas|dime|explica|"
    r"explícame|resume|resúmeme|"
    r"qu'est-ce|quoi|comment|pourquoi|quel|quelle|quels|quelles|quand|où|qui|combien|est-ce que|explique|"
    r"dis-moi|résume|"
    r"was|wie|warum|wieso|weshalb|welche|welcher|welches|wann|wo|wer|gibt es|erkläre|erklär|sag mir|fasse|"
    r"co|jak|dlaczego|czemu|który|która|które|kiedy|gdzie|kto|ile|czy|wyjaśnij|powiedz mi|streść|"
    r"mi|mit|mik|hogyan|miért|melyik|mikor|hol|ki|kik|mennyi|hány|magyarázd|mondd meg|"
    r"ce|cum|de ce|care|când|unde|cine|cât|câte|câți|explică|spune-mi|"
    r"что|как|почему|зачем|какой|какая|какое|какие|когда|где|кто|сколько|объясни|расскажи|скажи|"
    r"що|як|чому|навіщо|який|яка|яке|які|коли|де|хто|скільки|чи|поясни|розкажи)(?!\w)"
    r"|什么|什麼|怎么|怎麼|为什么|為什麼|哪|谁|誰|多少|几|幾|吗|嗎|呢\s*$|是不是|解释|解釋|告诉我|告訴我"   # zh
    r"|क्या|कैसे|क्यों|कौन|कब|कहाँ|कहां|कितना|कितने|कितनी|बताओ|बताइए|समझाओ"                          # hi
    r"|\b(?:kya|kaise|kyun|kyon|kaun|kab|kahan|kitna|kitne|batao|samjhao|enti|emiti|ela|enduku|ekkada|"
    r"evaru|eppudu|enna|eppadi|yen|enga|yaaru|eppo|edhu)\b"                           # romanized hi / te / ta
    r"|ఏమిటి|ఏంటి|ఎలా|ఎందుకు|ఎక్కడ|ఎవరు|ఎప్పుడు|ఏది|ఎంత|ఎన్ని|వివరించు"                           # te
    r"|என்ன|எப்படி|ஏன்|எங்கே|எங்க|யார்|எப்போது|எப்ப|எது|எவ்வளவு|எத்தனை|விளக்கு",                       # ta
    re.I)


def _heuristic_other_language(t: str, has_selection: bool) -> str | None:
    body = _ML_POLITE.sub("", t.lstrip("¿¡ "), count=1).strip(" ,，،¿¡")
    if _ML_EDIT.search(body):
        return "edit" if has_selection else "write"
    if _ML_WRITE.search(body):
        return "write"
    if _ML_QUESTION.search(body):
        return "answer"
    return None


def _clean(instruction: str) -> str:
    t = (instruction or "").strip().strip("\"'“”‘’").strip()
    t = _FILLER.sub("", t, count=1).strip()
    return t


def is_spreadsheet_app(app_proc: str) -> bool:
    """`app_proc` may be a process name ("EXCEL.EXE") or "process | window title"."""
    return bool(app_proc and _SHEET_APP.search(app_proc))


_TO_PARROT = re.compile(
    r"^(?:(?:can|could|would|will|shall)\s+(?:you|we)\s+(?:please\s+)?|let'?s\s+|please\s+)?(?:"
    r"summari[sz]e|sum\s+up|explain|describe|define|analy[sz]e|interpret|clarify|translate|look\s+up|"
    r"brainstorm|proofread|rephrase|reword|rewrite|shorten|tell\s+me|give\s+me\s+(?:a|an|some|the)\b|"
    r"suggest|recommend|"
    r"(?:write|draft|compose)\s+(?:a|an|the|some|me|him|her|them|this|that|it|back)\b|"
    r"(?:reply|respond)\s+(?:to|with)\b|"
    r"(?:make|fix|correct|improve|format|polish|convert)\s+(?:this|it|that|the\s+(?:text|message|email|selection))\b"
    r")", re.I)


def addressed_to_parrot(text: str) -> bool:
    """After the wake word: is this an instruction/question FOR Parrot ("explain the highlighted text",
    "summarize this") rather than words to type ("what time bro? inni gantalaku bayalderdam?")?
    Plain questions are typed - in a chat they are almost always meant for the other person."""
    t = _clean(text)
    if not t:
        return False
    if _ABOUT_SCREEN.search(t):
        return True                                   # "what do you see on my screen?" is only ever for Parrot
    # any sentence may carry the request: "What's this page? Can you explain?"
    for sentence in [t] + [s for s in re.split(r"(?<=[.!?])\s+", t)[1:] if s]:
        if _TO_PARROT.match(_clean(sentence)):
            return True
    return bool(_QWORD.match(t) and _THIS_REF.search(t) and not re.search(r"\b(?:bro|man|dude|guys)\b", t, re.I))


# the instruction talks about the text the user selected ("make it formal", "action items from this")
_SELECTION_REF = re.compile(
    r"\b(?:this|these|that|those|it|here|above|below|selection|selected|highlighted|the\s+(?:text|email|mail|message|"
    r"paragraph|note|notes|following|draft|thread|list|points|content))\b|"
    r"\b(?:action\s+items?|bullet\s+points?|bullets|checklist|summary|takeaways|key\s+points|next\s+steps|"
    r"to-?do\s+list|table|headings?)\b", re.I)


def selection_request(text: str) -> bool:
    """With text selected in the app: is this an instruction about that text ("can you create action items
    here?", "make it formal", "summarize this") rather than words to type over it? Plain sentences and
    messages for other people ("please send the invoice today") are typed, as always."""
    t = _clean(text)
    if not t:
        return False
    if addressed_to_parrot(t):
        return True
    body = _POLITE.sub("", t, count=1).strip(" ,").lower()
    verb = _EDIT_VERBS.match(body) or _WRITE_VERBS.match(body) or _ANSWER_VERBS.match(body)
    return bool(verb and _SELECTION_REF.search(body))


# --- "change it": an instruction about the text Parrot typed a moment ago, with nothing selected ---------
_LEAD_IN = re.compile(r"^(?:(?:no|ok|okay|actually|hmm|sorry|wait|well)[,.\s]+)+", re.I)
_REVISE_VERBS = (r"(?:make|rewrite|re-write|reword|rephrase|paraphrase|shorten|lengthen|expand|condense|trim|"
                 r"tighten|fix|correct|proofread|polish|improve|edit|revise|simplify|translate|turn|convert|"
                 r"change|format|reformat|soften|clean\s+up)")
_IT = (r"(?:it|that|this(?=\s+(?:to|into|in|more|less|a\s+(?:bit|little)|shorter|longer|sound|be|so|as)\b"
       r"|[\s.!?]*$))")
# said on its own it is about the text: "change it to Friday", "make that more formal", "shorten it"
_REVISE_IT = re.compile(rf"^{_REVISE_VERBS}\s+{_IT}(?!\w)", re.I)
# ...but these are things people say to each other: "make it happen", "make it work by Friday"
_NOT_ABOUT_TEXT = re.compile(
    r"^make\s+(?:it|that|this)\s+(?:happen|work|count|rain|up|big|there|home|back|through|out|on\s+time|"
    r"to\s+the|a\s+priority|clear\s+that|easy\s+for)\b|"
    r"\b(?:asap|before|after|until|later|when\s+you|if\s+you|and\s+(?:let|send|get|tell)\s+(?:me|us|him|her|them))\b",
    re.I)
_RETRY = re.compile(r"^(?:(?:try|do|say|write)\s+(?:it|that)\s+again|try\s+again|redo\s+(?:it|that)|"
                    r"(?:another|a\s+different)\s+(?:version|way)|(?:rephrase|reword|rewrite))\b", re.I)
_EARLIER_TEXT = re.compile(
    r"\b(?:it|that|this)\b|"
    r"\bthe\s+(?:last|previous|first|second|third|final|opening|closing)\s+\w+|"
    r"\bthe\s+(?:text|email|mail|message|draft|reply|note|paragraph|sentence|wording|tone|greeting|ending|"
    r"sign-?off|subject|opening|intro)\b|"
    r"\bwhat\s+(?:i|you)\s+(?:just\s+)?(?:said|wrote|typed|dictated)\b", re.I)
_SWAP_WORDS = re.compile(r"^(?:replace|change|swap)\s+\S.*\s(?:with|to|for|into)\s+\S", re.I)


def _instruction_body(text: str) -> str:
    t = _LEAD_IN.sub("", _clean(text)).strip()
    return _POLITE.sub("", t, count=1).strip(" ,").lower()


def is_retry(text: str) -> bool:
    """ "Try again" / "redo that": the same text once more, worded differently."""
    body = _instruction_body(text)
    return bool(_RETRY.match(body)) and len(body.split()) <= 6 and not _NOT_ABOUT_TEXT.search(body)


def revision_request(text: str, strict: bool = True) -> bool:
    """Right after Parrot typed something: is this an instruction to change that text?

    `strict` is for plain dictation, where the same words could be meant for another person, so only the
    clear forms count ("change it to Friday", "make it shorter", "try again"). After "Hey Parrot" or the
    command shortcut the user is talking to Parrot, and any edit that points at the earlier text counts
    ("fix the last sentence", "replace Tuesday with Friday")."""
    body = _instruction_body(text)
    if not body:
        return False
    if is_retry(text):
        return True
    if strict:
        return bool(_REVISE_IT.match(body)) and not _NOT_ABOUT_TEXT.search(body)
    if _SWAP_WORDS.match(body):
        return True
    return bool(_EDIT_VERBS.match(body) and _EARLIER_TEXT.search(body))


RETRY_INSTRUCTION = "Write this again in a different way. Keep the meaning, the language and the tone."


# a screen question that asks Parrot to DO something with what it sees (so it is for Parrot even in a chat)
_SCREEN_TASK = re.compile(
    r"\b(?:summari[sz]e|sum\s+up|explain|describe|read\s+(?:it|this|that|me)|tell\s+me|translate|"
    r"what\s+(?:is|does|are)\s+(?:this|that|it|these)|what'?s\s+(?:this|that|wrong|the\s+error)|"
    r"(?:fix|solve|help\s+(?:me\s+)?with)\s+(?:this|that|it)|"
    r"(?:extract|list|find|copy|pull)\s+(?:the|all|every|any)\b)", re.I)

_ABOUT_SCREEN = re.compile(
    r"\b(?:what|can|do|could)\s+(?:do\s+)?you\s+see\b|\b(?:on|at)\s+(?:my|the|this)\s+screen\b|"
    r"\b(?:look|read)\s+(?:at\s+)?(?:my|the|this)\s+screen\b|\bsee\s+my\s+screen\b", re.I)


# Parrot is asked to look: "what do you see?", "look at my screen", "can you see my screen"
_ASKED_TO_LOOK = re.compile(
    r"\b(?:what|can|do|could)\s+(?:do\s+)?you\s+see\b|\b(?:look|read)\s+(?:at\s+)?(?:my|the|this)\s+screen\b|"
    r"\bsee\s+my\s+screen\b", re.I)


def asks_about_screen(text: str) -> bool:
    """In a plain dictation: is this a question for Parrot about the screen? The words "on my screen" alone are
    not enough, they are in ordinary sentences too ("Click the button on the screen to continue.", "The error on
    my screen says access denied."). It takes a request to look, or a question or task about what is there."""
    t = _clean(text)
    if not t or not _ABOUT_SCREEN.search(t):
        return False
    return bool(_ASKED_TO_LOOK.search(t) or _QWORD.match(t) or _SCREEN_TASK.search(t)
                or (text or "").rstrip().endswith("?"))


def screen_task(text: str) -> bool:
    """The screen question asks Parrot to do something with what it sees (summarize, explain, find ...)."""
    return bool(_SCREEN_TASK.search(text or ""))


def heuristic_classify(instruction: str, has_selection: bool, app_proc: str = "") -> str | None:
    """Deterministic label, or None when the heuristics can't tell."""
    t = _clean(instruction)
    if not t:
        return "edit" if has_selection else "write"
    code = _lang.detect(t)
    if code not in (None, "en"):
        if is_spreadsheet_app(app_proc):
            return None                    # sheet vs edit in another language: let the model decide
        return _heuristic_other_language(t, has_selection)
    label = _heuristic_english(t, has_selection, app_proc)
    if label is None and code is None and not is_spreadsheet_app(app_proc):
        label = _heuristic_other_language(t, has_selection)   # short phrase in another language
    return label


def _heuristic_english(t: str, has_selection: bool, app_proc: str = "") -> str | None:
    ends_q = t.rstrip().endswith(("?", "？", "؟"))
    body = _POLITE.sub("", t, count=1).strip(" ,")
    polite = body != t
    low = body.lower()
    sheet_app = is_spreadsheet_app(app_proc)

    # "tell me ..." / "summarize ..." / "explain ..." - wants information back.
    if _ANSWER_VERBS.match(low) or _TRANSLATE_FOR_ME.match(low):
        if re.match(r"^summari[sz]e\s+(?:this|it)\s+(?:in|into|as|to)\b", low) and has_selection:
            return "edit"      # "summarize this into three bullets" rewrites the selection
        return "answer"
    # A bare question ("which month had the highest sales", "is this correct?").
    if not polite and _QWORD.match(low):
        if _AUX.match(low) and not ends_q and not _QUESTION_CUES.search(low) and not _AUX_Q.match(low):
            pass               # e.g. "do the same for the rest" - imperative; keep looking
        else:
            return "answer"
    if sheet_app and _SHEET_WORDS.search(low) and not ends_q:
        return "sheet"
    if _WRITE_VERBS.match(low):
        # "insert/add ..." on a selection is an edit of it; otherwise new text.
        if has_selection and re.match(r"^(?:insert|add|put|type)\b", low):
            return "edit"
        return "write"
    if _EDIT_VERBS.match(low):
        return "edit" if has_selection else "write"
    if polite and _QWORD.match(low):             # "can you tell ..." already handled; "could you what..." rare
        return "answer"
    if ends_q:
        # "can you make it shorter?" was caught above as an edit; a trailing ? on
        # anything else is a question.
        return "answer"
    if _QUESTION_CUES.search(low):
        return "answer"
    return None


_classify_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="classify")


def classify_command(instruction: str, has_selection: bool, app_proc: str = "", ai=None, model=None,
                     timeout: float = 4.0) -> str:
    """Return "edit" | "write" | "answer" | "sheet" for a spoken command.

    Heuristics decide clear cases without any I/O. For ambiguous ones, if `ai`
    (anything with `chat(model, system, user, ...)`) and `model` are given, the model is asked for a single
    word within `timeout` seconds; any failure falls back to the default ("edit" with a selection, else
    "write").
    """
    label = heuristic_classify(instruction, has_selection, app_proc)
    if label:
        return label
    fallback = "edit" if has_selection else "write"
    if ai is None or not model:
        return fallback
    user = (f"App: {app_proc or 'unknown'}\nText selected: {'yes' if has_selection else 'no'}\n"
            f"Command: {instruction.strip()[:500]}")
    try:
        fut = _classify_pool.submit(logs.carry(ai.chat), model, CLASSIFY_SYSTEM, user, 5, timeout)
        raw = (fut.result(timeout=timeout + 0.5) or "").strip().lower()
    except _FutTimeout:
        log.info("classify_command: model timed out, using %s", fallback)
        return fallback
    except Exception as e:
        log.info("classify_command: model failed (%s), using %s", e, fallback)
        return fallback
    m = re.search(r"\b(edit|write|answer|sheet)\b", raw)
    label = m.group(1) if m else fallback
    if label == "sheet" and not is_spreadsheet_app(app_proc):
        label = fallback
    if label == "edit" and not has_selection:
        label = "write"
    return label


# --------------------------------------------------------------------------- assistant

NEED_SELECTION = ("I can't see your screen. Select the content you mean (for example the text of the page "
                  "or the cells), then ask again and I'll answer from it.")

_THIS_REF = re.compile(
    r"\b(?:this|these|that|the\s+current|the\s+selected)\s+(?:page|article|text|e-?mail|mail|message|document|doc|"
    r"paragraph|post|thread|site|website|web\s*page|table|sheet|spreadsheet|data|code|function|pdf|recipe|list|"
    r"chart|video|story|report|essay|section|passage|paper|conversation|chat|selection|file|screen|tab)\b|"
    r"\b(?:summari[sz]e|explain|translate|analy[sz]e|review|proofread|describe)\s+(?:this|it|that)\b|"
    r"\b(?:the\s+selection|selected\s+text|what\s+i\s+(?:selected|highlighted))\b|"
    r"\b(?:for|about|of|in|from)\s+(?:this|it)\s*[?.!]*$",
    re.I)


# "this page / this text / this email ..." in the other supported languages.
_ML_THIS_REF = re.compile(
    r"\b(?:esta|este) (?:página|texto|correo|documento|artículo|mensaje|tabla)\b|"
    r"\b(?:cette|ce) (?:page|texte|mail|e-mail|courriel|document|article|message|tableau)\b|"
    r"\b(?:diese[rsnm]?) (?:seite|text|mail|e-mail|dokument|artikel|nachricht|tabelle)\b|"
    r"\b(?:ta|ten|tej|tego|tę|tym) (?:strona|stronę|stronie|tekst|tekstu|tekście|mail|maila|dokument|artykuł|"
    r"wiadomość|wiadomości|tabela|tabelę|tabeli)\b|"
    r"\b(?:ez|ezt|ezen|ebben|erről) (?:az? )?(?:oldal\w*|szöveg\w*|e-mail\w*|dokumentum\w*|cikk\w*|üzenet\w*|"
    r"táblázat\w*)|"
    r"\b(?:pagina|textul|emailul|documentul|articolul|mesajul|tabelul) (?:asta|acesta|aceasta)\b|"
    r"\b(?:această|acest) (?:pagină|text|email|document|articol|mesaj|tabel)\b|"
    r"(?<!\w)(?:эта|этот|этой|эту|этого|этом) (?:страниц\w*|текст\w*|письм\w*|документ\w*|стать\w*|"
    r"сообщени\w*|таблиц\w*)|"
    r"(?<!\w)(?:ця|цей|цієї|цю|цього|цій|цьому) (?:сторінк\w*|текст\w*|лист\w*|документ\w*|статт\w*|"
    r"повідомленн\w*|таблиц\w*)|"
    r"这个页面|这页|这段文字|这篇|这封邮件|这个文档|这个表格|這個頁面|這段文字|這封郵件|"
    r"(?:इस|यह|ये) (?:पेज|पन्ने|टेक्स्ट|ईमेल|मेल|डॉक्यूमेंट|लेख|मैसेज|संदेश|टेबल)|"
    r"ఈ (?:పేజీ|టెక్స్ట్|ఇమెయిల్|మెయిల్|డాక్యుమెంట్|వ్యాసం|సందేశం)|"
    r"இந்தப்? (?:பக்க\S*|டெக்ஸ்ட்\S*|மின்னஞ்சல்\S*|மெயில்\S*|ஆவண\S*|கட்டுரை\S*|செய்தி\S*)",
    re.I)


def needs_selection(question: str) -> bool:
    """True when the question points at on-screen content ("this page") that we weren't given."""
    q = question or ""
    return bool(_THIS_REF.search(q) or _ML_THIS_REF.search(q))


class AssistantSession:
    """A short Q&A conversation. Safe to call from a worker thread.

    `ask` starts a fresh conversation (optionally with selected text as context);
    `follow_up` continues it. AI errors (parrot.backend.ai.AIError) propagate to the caller.
    """

    MAX_MESSAGES = 10
    MAX_TOKENS = 700
    TIMEOUT = 30.0

    def __init__(self, ai=None, model: str | None = None, max_messages: int = MAX_MESSAGES):
        self.ai, self.model = ai, model
        self.max_messages = max_messages
        self.selection = ""
        self.app_label = ""
        self._messages: list[dict] = []
        self._lock = threading.RLock()
        self._gen = 0

    # state -------------------------------------------------------------------
    @property
    def messages(self) -> list[dict]:
        with self._lock:
            return [dict(m) for m in self._messages]

    @property
    def active(self) -> bool:
        with self._lock:
            return bool(self._messages)

    def reset(self) -> None:
        with self._lock:
            self._messages.clear()
            self.selection = ""
            self.app_label = ""
            self._gen += 1

    def _trim(self):
        if len(self._messages) > self.max_messages:
            self._messages[:] = self._messages[-self.max_messages:]
        while self._messages and self._messages[0]["role"] != "user":
            self._messages.pop(0)

    def remember_exchange(self, question: str, answer: str, app_label: str = "") -> None:
        """Record a turn answered elsewhere (e.g. from a screenshot) so follow-ups keep the context."""
        with self._lock:
            if app_label:
                self.app_label = app_label
            self._messages.append({"role": "user", "content": question})
            self._messages.append({"role": "assistant", "content": answer})
            self._trim()

    # asking -------------------------------------------------------------------
    def ask(self, question: str, selection: str = "", app_label: str = "", ai=None, model=None,
            on_text=None) -> str:
        """Start a new conversation and answer `question`. `on_text(answer so far)` follows the writing."""
        with self._lock:
            self.reset()
            self.selection = (selection or "").strip()
            self.app_label = app_label or ""
            if ai is not None:
                self.ai = ai
            if model:
                self.model = model
        return self._turn(question, first=True, on_text=on_text)

    def follow_up(self, question: str, selection: str | None = None, on_text=None) -> str:
        """Continue the conversation. A non-empty `selection` replaces the context."""
        with self._lock:
            if selection:
                self.selection = selection.strip()
        return self._turn(question, first=False, on_text=on_text)

    def _turn(self, question: str, first: bool, on_text=None) -> str:
        question = (question or "").strip()
        with self._lock:
            gen = self._gen
            history = [dict(m) for m in self._messages]
            selection, app_label, ai, model = self.selection, self.app_label, self.ai, self.model
        if not question:
            return "I didn't catch a question - try again."
        if not selection and not history and needs_selection(question):
            answer = NEED_SELECTION
        else:
            if ai is None or not model:
                raise ValueError("AssistantSession needs an ai client and a model")
            system = answer_system_prompt(app_label, selection)
            asked_in = _question_language(question)
            if asked_in:
                system += f"\nThe question is in {asked_in}: answer in {asked_in}."
            if history:
                convo = "\n\n".join(("User: " if m["role"] == "user" else "Parrot: ") + m["content"]
                                    for m in history)
                user = f"Conversation so far:\n{convo}\n\nUser's follow-up question: {question}"
            else:
                user = question
            more = {"on_text": lambda text: on_text(presentable(text))} if on_text else {}
            answer = (ai.chat(model, system, user, max_tokens=self.MAX_TOKENS, timeout=self.TIMEOUT, **more)
                      or "").strip()
            answer = presentable(answer) or "Sorry, I couldn't come up with an answer."
        with self._lock:
            if gen == self._gen:           # not reset while we were waiting
                self._messages.append({"role": "user", "content": question})
                self._messages.append({"role": "assistant", "content": answer})
                self._trim()
        return answer


def _question_language(question: str) -> str | None:
    """The question's language name when we can tell ("English", "Hindi (romanized, Latin letters)"), else None."""
    try:
        code = _lang.detect(question)
        if not code:
            return None
        name = _lang.LANGS[code][0]
        if code in ("hi", "te", "ta") and _lang.script_of(question) == "Latin":
            name += " (romanized, in Latin letters)"
        return name
    except Exception:
        return None


def presentable(text: str) -> str:
    """An answer (or the part written so far) as the card shows it: no headings, no code-fence wrapper, no
    dashes. The same clean-up for the finished answer and for every step on the way, so the text never jumps."""
    from parrot.backend.core.cleanup import no_dashes
    return no_dashes(_tidy(text))


def _tidy(text: str) -> str:
    text = re.sub(r"^```(?:markdown|md)?\s*\n(.*?)\n```\s*$", r"\1", text.strip(), flags=re.S)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)          # the card has no headings
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:6000].strip()


def plain_text(markdown: str) -> str:
    """Markdown-light -> plain text for pasting/copying (keeps '- ' bullets)."""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", markdown or "", flags=re.S)
    t = re.sub(r"__(.+?)__", r"\1", t, flags=re.S)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)
    t = re.sub(r"`([^`\n]+)`", r"\1", t)
    t = re.sub(r"^(\s*)[*•]\s+", r"\1- ", t, flags=re.M)
    return t.strip()
