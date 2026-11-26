""""Parrot sees your screen": when a question is about the screen, and the prompt for the vision model.

Privacy contract (the controller keeps it): opt-in only (setting ``screen_context``), only ONE window is
captured, only for a question about the screen, and the image is never written to disk.
"""

from __future__ import annotations

import re

SETTING_KEY = "screen_context"
SCREEN_UNAVAILABLE = ("I couldn't capture that window (it may be minimized, hidden or protected). "
                      "Select the content you mean and ask again.")

_SCREEN_NOUNS = (
    r"page|web\s*page|site|website|article|post|thread|tab|screen|window|app|program|dialog|dialogue|pop-?up|"
    r"prompt|error|errors|warning|exception|stack\s*trace|traceback|log|logs|output|message|notification|alert|"
    r"invoice|bill|receipt|quote|order|statement|form|field|button|menu|setting|settings|option|options|"
    r"table|sheet|spreadsheet|chart|graph|diagram|figure|image|picture|photo|screenshot|slide|slides|"
    r"presentation|deck|document|doc|pdf|file|report|email|e-mail|mail|inbox|calendar|meeting|invite|"
    r"ticket|issue|bug|pr|pull\s+request|commit|diff|code|function|query|result|results|number|numbers|"
    r"figures|data|price|prices|total|list|text|paragraph|sentence|word|question|problem|equation|map|"
    r"product|listing|recipe|video|comment|comments|review|reviews|contract|agreement|chat|conversation"
)
_TIME_WORDS = (r"week|weekend|year|month|morning|afternoon|evening|night|time|day|season|summer|winter|"
               r"spring|autumn|fall|quarter|semester|century|decade|moment|point|way|kind|sort|one|guy|"
               r"monday|tuesday|wednesday|thursday|friday|saturday|sunday")

_SCREEN_REF = re.compile(
    # "this invoice", "these numbers", "the current page", "the error on screen"
    rf"\b(?:this|these|that|those|the\s+current|the\s+open|the\s+selected)\s+(?:\w+\s+)?(?:{_SCREEN_NOUNS})\b|"
    # explicit screen words
    r"\b(?:on|in)\s+(?:my|the|this)\s+(?:screen|display|monitor|window)\b|\bon[\s-]screen\b|"
    r"\bin\s+front\s+of\s+me\b|\bwhat\s+(?:am\s+i|i'?m)\s+(?:looking\s+at|seeing|reading|watching)\b|"
    r"\bwhat\s+(?:do|can)\s+you\s+see\b|\bcan\s+you\s+see\b|\blook\s+at\s+(?:this|my|the\s+screen)\b|"
    # "summarize this", "explain it", "translate that"
    r"\b(?:summari[sz]e|sum\s+up|explain|translate|analy[sz]e|review|proofread|describe|read|check|"
    r"interpret|fix|debug|solve|calculate|add\s+up|total)\s+(?:this|that|these|those|it)\b(?!\s+(?:" + _TIME_WORDS + r")\b)|"
    # "what does this mean/say", "what's this", "is this right", "how do I fix this"
    r"\bwhat(?:'s|\s+is|\s+are|\s+does|\s+do)\s+(?:this|that|these|those)\b(?!\s+(?:" + _TIME_WORDS + r")\b)|"
    r"\b(?:is|are)\s+(?:this|these)\s+(?:right|correct|ok|okay|legit|safe|valid|accurate|true|a\s+scam|spam)\b|"
    r"\b(?:fix|solve|handle|resolve|answer|reply\s+to|respond\s+to)\s+(?:this|that)\s*[?.!]*$|"
    # "here" as a place on screen
    r"\b(?:what(?:'s|\s+is)|who(?:'s|\s+is)|anything)\s+(?:\w+\s+){0,2}(?:here|over\s+here|on\s+here)\s*[?.!]*$|"
    r"\b(?:written|shown|displayed|going\s+on|happening|wrong|missing|highlighted)\s+(?:here|on\s+here)\b|"
    r"\b(?:it|this)\s+says\b|\bsays?\s+(?:here|on\s+here|on\s+(?:the\s+)?screen)\b|"
    r"\b(?:for|about|of|in|from|on)\s+(?:this|it)\s*[?.!]*$",
    re.I)


def wants_screen(question: str) -> bool:
    """True when the question refers to content on the user's screen.

    A superset of assistant.needs_selection: every question that would have
    triggered "please select the content" also wants the screen, plus deictic
    phrasing like "what's this error", "what am I looking at", "summarize this",
    "what does it say here". General-knowledge questions ("what's the capital of
    France", "what's the weather this weekend") return False. Never raises.
    """
    q = (question or "").strip()
    if not q:
        return False
    try:
        from parrot.backend.core.assistant import _ABOUT_SCREEN, needs_selection
        if needs_selection(q) or _ABOUT_SCREEN.search(q):
            return True                      # incl. "do you see my screen?", "explain what you see"
    except Exception:  # pragma: no cover
        pass   # promised never to raise: the plain wording check below still answers
    return bool(_SCREEN_REF.search(q))
