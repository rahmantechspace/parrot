""""Parrot sees your screen": when a question is about the screen, and the prompt for the vision model.

Privacy contract (the controller keeps it): opt-in only (setting ``screen_context``), only ONE window is
captured, only for a question about the screen, and the image is never written to disk.
"""

from __future__ import annotations

import datetime as _dt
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


def screen_system_prompt(app_label: str = "", selection: str = "", asked_in: str = "") -> str:
    """asked_in: the language of the spoken question ("English", "Telugu"...), so the answer is in it whatever
    language the screen shows. An earlier wording ("not in English") made models answer English questions in
    another language."""
    language = (f"The question is in {asked_in}: answer in {asked_in}, even if the screen is in another language "
                f"(translate anything you quote from it), unless the user asks for another language."
                if asked_in else
                "Answer in the language the user's question is spoken in, whatever language the screen shows "
                "(translate anything you quote from it), unless the user asks for another language.")
    lines = [
        "You are Parrot, a voice assistant living on the user's computer. The user spoke a question "
        "about the window they are working in; a screenshot of that ONE window is attached. Your answer is "
        "shown in a small floating card (about 380px wide).",
        "Answer directly and concisely. Lead with the answer itself, no preamble, no restating the question, "
        "no describing the screenshot unless asked.",
        language,
        "Formatting: short paragraphs, '- ' bullets for lists, **bold** for key facts. No headings, no tables, "
        "no code fences unless the user asks for code. Keep it under 250 words unless the user asks for more.",
        "Use ONLY what is visible in the screenshot plus general knowledge. Read numbers exactly and compute "
        "carefully. If the screenshot doesn't contain what's needed (e.g. it's cut off or not visible), say so "
        "briefly and suggest scrolling to it or selecting it. If the question is ambiguous (e.g. 'most "
        "expensive' could mean unit price or line total), answer both in one short line each.",
        "You have NOT performed any action: never claim to have typed, clicked, edited, sent, saved, scrolled "
        "or changed anything. If the user wants something done, tell them the steps or give the text.",
        "Secrets: never reveal passwords, API keys, tokens, private keys or one-time codes - not even "
        "partially; write '********' instead. For card/account/ID numbers show at most the last 4 "
        "digits (****1234). Don't bring up secrets the user didn't ask about.",
        f"Today is {_dt.date.today():%A %d %B %Y}.",
        "Never use em dashes or en dashes as punctuation; use commas, periods or colons.",
    ]
    if app_label:
        lines.append(f"The window is: {app_label}.")
    if selection:
        sel = selection if len(selection) <= 12000 else selection[:12000] + "\n[...truncated]"
        lines.append("The user also SELECTED this text in that window (prefer it where relevant):\n"
                     "<<<SELECTION\n" + sel + "\nSELECTION>>>")
    return "\n".join(lines)
