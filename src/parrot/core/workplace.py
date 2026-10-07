"""Workplace language guard: text that lands in work apps is always professional.

Two tiers, from the foreground app:
  "formal" - email and work tools (Outlook, Gmail, Jira, Confluence, ServiceNow, Azure DevOps, GitHub, Word...):
             polite, professional, encouraging and warm; never profanity, insults or harsh wording.
  "chat"   - workplace chat (Teams, Slack): the user's casual style and language mix stay, but never
             profanity, insults or harsh wording.

The prompt rule asks the model; `find_unprofessional` then checks the result deterministically, so a
slip is rewritten once more and, if it still isn't clean, held back instead of typed.
"""
from __future__ import annotations

import re

_FORMAL_APPS = {"outlook", "thunderbird", "mail", "spark", "airmail", "word", "powerpoint", "onenote", "pages",
                "keynote"}
_FORMAL_TITLES = re.compile(
    r"\bjira\b|confluence|servicenow|service now|azure devops|\bado\b|github|gitlab|bitbucket|workday|"
    r"salesforce|sharepoint|outlook|gmail|\binbox\b|compose|\bmail\b|google docs|word online|zendesk|"
    r"freshdesk|trello|asana|monday\.com|clickup|linear\b|pull request|merge request", re.I)
_CHAT_APPS = {"teams", "slack"}
_CHAT_TITLES = re.compile(r"microsoft teams|\bteams\b|\bslack\b", re.I)
_EMAIL_TITLES = re.compile(r"outlook|gmail|\binbox\b|compose|new mail|new message|\bmail\b", re.I)


def is_email(ctx) -> bool:
    return "email" in ctx.categories or (ctx.is_browser() and bool(_EMAIL_TITLES.search(ctx.title or "")))


def signoff_rule(name: str, closing: str = "Best regards,", always: bool = False) -> str:
    """Email layout rule for the polish prompt; the closing and name come from Settings."""
    closing = (closing or "").strip()
    lines = ("EMAIL LAYOUT: greeting on its own line, then a blank line; a blank line between paragraphs; "
             "lists as '- ' lines.")
    if name:
        lines += (f" If the email ends with a sign-off ('{closing or 'Best regards,'}', 'Thanks,', 'Regards,'), put the "
                  f"sender's name on the next line: {name}. Never leave a sign-off without the name.")
        if always and closing:
            lines += (f" If the user dictated a complete email body but no sign-off, end it with a blank line, then "
                      f"'{closing}' and on the next line '{name}'. Never add a sign-off to a short reply or a "
                      f"fragment.")
    return lines


def tier(ctx) -> str | None:
    """"formal", "chat" or None (personal apps: WhatsApp, Notes, ...)."""
    key, title = ctx.key, ctx.title or ""
    title_ok = ctx.is_browser() or not ctx.known
    if key in _FORMAL_APPS or (title_ok and _FORMAL_TITLES.search(title)):
        return "formal"
    if key in _CHAT_APPS or (title_ok and _CHAT_TITLES.search(title)):
        return "chat"
    return None


FORMAL_RULE = (
    "WORKPLACE TONE (strict - this overrides every other style or tone rule): this text goes into a work "
    "app ({app}). Write it polite, professional, encouraging and warm - the kind of message people enjoy "
    "receiving. Keep the user's meaning, facts, names, numbers and language, but NEVER include profanity, "
    "swear words, insults, slurs, sarcasm, blame, shouting (ALL CAPS, !!!) or harsh / rude wording - in any "
    "language, including romanized Hindi, Telugu, Tamil or Kannada. If the user said something harsh or "
    "frustrated, express the same point constructively and respectfully (e.g. 'what the hell did you make' "
    "-> 'could we take another look at this together? it isn't quite what we expected')."
)

CHAT_RULE = (
    "WORKPLACE CHAT ({app}): keep the user's casual style and language mix, but NEVER include profanity, "
    "swear words, insults, slurs or harsh / rude wording in any language. Say the same thing in a friendly, "
    "respectful way."
)


def prompt_rule(level: str | None, app: str = "") -> str:
    if level == "formal":
        return FORMAL_RULE.format(app=app or "a work app")
    if level == "chat":
        return CHAT_RULE.format(app=app or "a work chat")
    return ""


def rewrite_system(level: str | None, app: str = "") -> str:
    """System prompt for the second pass that repairs text which still contains unprofessional words."""
    return ("Rewrite the user's text so it can be sent at work. " + prompt_rule(level or "formal", app) +
            " Output only the rewritten text - no quotes, no explanations.")


# --------------------------------------------------------------------------- deterministic check
# Profanity, slurs and insults: never allowed in a work app. Latin-script entries match whole words;
# Cyrillic ones match at a word start; Indic / CJK ones as substrings. Kept to words that are
# unambiguous in workplace text (no "lazy" - lazy loading; no "Sunni", "Lund", "future" ...).
_PROFANE_LATIN = [
    # English
    r"fuck\w*", r"f\*+k\w*", r"motherfuck\w*", r"shit\w*", r"bullshit\w*", r"bitch\w*", r"bastard\w*",
    r"ass", r"asshole\w*", r"arsehole\w*", r"dumbass\w*", r"jackass\w*", r"dickhead\w*", r"cunt\w*",
    r"piss(?:ed|ing)?(?: off)?", r"crap(?:py)?", r"damn(?:ed|it)?", r"goddamn\w*", r"wtf", r"stfu", r"omfg",
    r"what the hell", r"the hell", r"idiot\w*", r"stupid\w*", r"moron\w*", r"retard\w*", r"shut up",
    r"screw you", r"loser\w*", r"dumb", r"douche\w*", r"prick", r"twat\w*", r"wanker\w*",
    # Hindi / Urdu (romanized)
    r"chutiy\w*", r"chootiy\w*", r"bh?enc?h?od\w*", r"behen ?ch?od\w*", r"madarc?h?od\w*", r"bsdk", r"bkl",
    r"gandu\w*", r"gaandu\w*", r"harami\w*", r"haraam ?zaad\w*", r"kamina\w*", r"kameene?", r"kutt[ae]",
    r"saal[ae]", r"bewakoo?f\w*", r"ullu ka pattha", r"gadh[ae]", r"lavde?", r"lawde?", r"jhant\w*", r"tatti",
    r"bhosd\w*",
    # Telugu (romanized)
    r"lanja\w*", r"dengu", r"dengey\w*", r"dengutha\w*", r"puku", r"modda\w*", r"erripuk\w*", r"luchha\w*",
    r"vedhava\w*", r"vedava\w*", r"nee amma", r"nee yamma", r"sachinoda\w*",
    # Tamil (romanized)
    r"otha", r"ommal\w*", r"thevdiya\w*", r"thevidiya\w*", r"punda\w*", r"koothi\w*", r"loosu\w*", r"naaye",
    r"porukki\w*",
    # Kannada (romanized)
    r"soole ?maga\w*", r"sule ?maga\w*", r"boli ?maga\w*", r"bolimag\w*",
    # Spanish / French / German / Polish / Hungarian / Romanian
    r"mierda\w*", r"puta", r"putas", r"joder", r"cabr[oó]n\w*", r"gilipollas", r"pendejo\w*", r"co[ñn]o",
    r"merde\w*", r"putain\w*", r"connard\w*", r"connasse\w*", r"salope\w*", r"encul\w*",
    r"schei(?:ss|ß)\w*", r"arschloch\w*", r"verdammt\w*", r"ficken", r"fick dich", r"wichser\w*",
    r"hurensohn\w*", r"kurw\w*", r"chuj\w*", r"pierdol\w*", r"spierdal\w*", r"jeban\w*", r"pojeb\w*",
    r"kurva\w*", r"bazdmeg", r"bazmeg", r"geci\w*", r"picsa\w*", r"fasz\w*",
    r"pula", r"pizd\w*", r"muie\w*", r"futu-?[tț]i", r"dracu",
]
_PROFANE_CYR = ["бля", "сука", "суки", "хуй", "хуё", "хуе", "хуя", "пизд", "ебат", "ёбан", "ебан", "ебал", "мудак",
                "мудил", "гандон", "дебил", "придур", "заткнись"]
_PROFANE_OTHER = [
    # Hindi (Devanagari)
    "चूतिय", "भेनचोद", "बहनचोद", "मादरचोद", "गांडू", "गाँडू", "हरामी", "हरामज़ाद", "कमीन", "भोसड", "लौड", "रंडी",
    # Telugu / Tamil / Kannada script
    "లంజ", "దెంగ", "పూకు", "మొడ్డ", "వెధవ", "లుచ్చ",
    "ஓத்த", "தேவடியா", "புண்ட", "கூதி",
    "ಸೂಳೆ", "ಬೋಳಿಮಗ",
    # Chinese
    "他妈", "妈的", "操你", "傻逼", "傻屄", "混蛋", "王八蛋", "滚蛋", "去死",
]
# Harsh but not profane: softened in formal apps (never a reason to hold text back).
_HARSH_LATIN = [r"useless", r"pathetic", r"nonsense", r"rubbish", r"incompetent", r"clueless", r"bloody",
                r"ridiculous", r"sucks?", r"screwed up", r"terrible job", r"worst", r"garbage",
                r"what (?:the heck|on earth) (?:did|have|were) you", r"bakwaa?s\w*", r"bekaar"]
_HARSH_OTHER = ["बकवास", "बेकार"]

_PROFANE_RE = re.compile(r"(?<![\w*])(?:" + "|".join(_PROFANE_LATIN) + r")(?![\w])", re.I)
_PROFANE_CYR_RE = re.compile(r"(?<![а-яёіїєґ])(?:" + "|".join(_PROFANE_CYR) + ")", re.I)
_HARSH_RE = re.compile(r"(?<![\w])(?:" + "|".join(_HARSH_LATIN) + r")(?![\w])", re.I)
_SHOUT_RE = re.compile(r"\b[A-Z]{3,}(?:\s+[A-Z]{2,}){2,}\b|!{3,}")


def find_profanity(text: str) -> list:
    """Profanity, slurs and insults in `text` (any supported language). Empty list = clean."""
    t = text or ""
    low = t.lower()
    return ([m.group(0) for m in _PROFANE_RE.finditer(t)] + [m.group(0) for m in _PROFANE_CYR_RE.finditer(low)]
            + [w for w in _PROFANE_OTHER if w in low])


def find_harsh(text: str) -> list:
    """Harsh or shouty wording that a formal work message should soften."""
    t = text or ""
    shouts = [s for s in (m.group(0) for m in _SHOUT_RE.finditer(t))
              if s.startswith("!") or any(len(w) >= 4 for w in s.split())]    # "API SDK URL" is not shouting
    return [m.group(0) for m in _HARSH_RE.finditer(t)] + [w for w in _HARSH_OTHER if w in t] + shouts
