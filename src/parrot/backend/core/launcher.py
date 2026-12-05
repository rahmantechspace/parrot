"""Voice launcher and app actions: things Parrot *does* instead of typing.

Only used for commands (the command shortcut or "Hey Parrot ..."), never for plain dictation:

    open Slack / launch Spotify / start Excel          -> open the app
    go to github.com / open youtube.com                -> open the website
    search (Google|the web|YouTube|Wikipedia) for X    -> open the search
    google X / look up X online                        -> web search
    (new) email to Priya about the launch [saying ...] -> a drafted email in the default mail app
    add a meeting tomorrow at 3 with Ravi about Q4     -> a calendar event (.ics) in the default calendar

`parse()` is deterministic and cheap; drafting the email body or reading the date out of a sentence uses the
AI (the caller passes the router).
"""

from __future__ import annotations

import datetime as _dt
import re
import urllib.parse
import uuid
from dataclasses import dataclass, field

from parrot.backend.prompts.launcher import EVENT_PROMPT

_POLITE = r"^(?:(?:please|hey parrot,?|can you|could you|would you)\s+)*"


@dataclass
class Launch:
    kind: str                      # "app" | "url" | "search" | "email" | "event"
    target: str = ""               # app name, url, query, recipient, event text
    extra: dict = field(default_factory=dict)

    def describe(self) -> str:
        return {"app": f"Opening {self.target}", "url": f"Opening {self.target}",
                "search": f"Searching for “{self.target}”", "email": "Drafting the email",
                "event": "Adding to your calendar"}.get(self.kind, "Done")


_SEARCH_SITES = {
    "google": "https://www.google.com/search?q={}", "the web": "https://www.google.com/search?q={}",
    "web": "https://www.google.com/search?q={}", "online": "https://www.google.com/search?q={}",
    "youtube": "https://www.youtube.com/results?search_query={}", "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "bing": "https://www.bing.com/search?q={}", "duckduckgo": "https://duckduckgo.com/?q={}",
    "amazon": "https://www.amazon.com/s?k={}", "maps": "https://www.google.com/maps/search/{}",
    "google maps": "https://www.google.com/maps/search/{}", "github": "https://github.com/search?q={}",
    "stack overflow": "https://stackoverflow.com/search?q={}", "images": "https://www.google.com/search?tbm=isch&q={}",
}

_SITES = r"google maps|google|the web|web|youtube|wikipedia|bing|duckduckgo|amazon|maps|github|stack overflow|images"
_RE_SEARCH = re.compile(_POLITE + r"(?P<verb>search|look\s+up|find)\s+(?:(?:on\s+)?(?P<site>" + _SITES + r"|online)\s+)?"
                        r"(?:for\s+)?(?P<q>.+?)(?:\s+(?:(?:on|in)\s+(?P<site2>" + _SITES + r")|(?P<online>online)))?"
                        r"[\s.!?]*$", re.I)
# "find it", "google this": the text in front of the user is meant, which is an edit or a question, not a search
_POINTS_AT_TEXT = re.compile(r"^(?:it|this|that|these|those|them|here)$", re.I)
_RE_GOOGLE = re.compile(_POLITE + r"google\s+(?P<q>.+?)[\s.!?]*$", re.I)
_RE_URL = re.compile(_POLITE + r"(?:go\s+to|open|visit|navigate\s+to|take\s+me\s+to)\s+(?:the\s+)?(?:website\s+)?"
                     r"(?P<url>(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|ai|dev|app|co|edu|gov|in|uk|de|fr|"
                     r"pl|ua|ru|es|it|nl|me|tv|info|news)(?:/\S*)?)[\s.!?]*$", re.I)
_RE_OPEN = re.compile(_POLITE + r"(?:open|launch|start|run|switch\s+to)\s+(?:the\s+|my\s+)?(?:app\s+)?"
                      r"(?P<app>[\w .+&'-]{2,40}?)(?:\s+app)?[\s.!?]*$", re.I)
_RE_EMAIL = re.compile(_POLITE + r"(?:(?:write|draft|compose|send|start)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:e-?mail|mail)|"
                       r"new\s+e-?mail|e-?mail)\s+(?:to\s+)?(?P<rest>.+)$", re.I)
_RE_EVENT = re.compile(_POLITE + r"(?:add|create|schedule|set\s+up|book|put)\s+(?:a\s+|an\s+)?(?:new\s+)?"
                       r"(?P<what>meeting|event|appointment|call|reminder|calendar\s+event)\b(?P<rest>.*)$", re.I)
# A calendar entry says when, or names the calendar. Without either it is about the text: "add a call to action
# at the end", "create a meeting agenda from these notes", "put a reminder at the top of this email".
_WHEN = re.compile(
    r"\b(?:calendar|today|tonight|tomorrow|noon|midnight|morning|afternoon|evening|weekend|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|next\s+(?:week|month|year)|this\s+(?:week|month)|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"(?:at|by|from|until|till)\s+\d{1,2}|\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|o'?clock)|\d{1,2}:\d{2}|"
    r"in\s+(?:\d+|an?|one|two|three|half\s+an)\s+(?:minutes?|hours?|days?|weeks?)|(?:on\s+the\s+)?\d{1,2}(?:st|nd|rd|th))\b",
    re.I)
# "email him that I'm running late" is a message to write here, not a draft to someone Parrot can address
_NO_RECIPIENT = re.compile(r"^(?:him|her|them|it|this|that|back)\b", re.I)
# Things that sound like "open X" but are edits of the text ("open a new paragraph" ...)
_NOT_APP = re.compile(r"^(?:a|an|the|new|this|that|it|up|bracket|paren|quote|line|paragraph|tab|file|folder|"
                      r"settings|menu|window|link|door|mind)\b", re.I)


def tidy(text: str) -> str:
    """One instruction as one sentence. Said with a pause, "search YouTube for ... sourdough" comes back as
    "Search YouTube for. Sourdough." and the full stop in the middle would end up in the search."""
    return re.sub(r"(?<=[^\W\d])[.!?]+\s+(?=\S)", " ", (text or "").strip())


_STARTS_ACTION = re.compile(_POLITE + r"(?:open|opening|launch|start|go\s+to|switch\s+to|play|search|look\s+up)\b", re.I)


def starts_like_an_action(text: str) -> bool:
    """Does it begin the way an action does ("Open Outlook. Write a draft.")? Then what follows is part of the
    same request, and the whole of it is read for its intent before any rule calls it text to write."""
    return bool(_STARTS_ACTION.match((text or "").strip()))


def from_intent(data: dict, text: str) -> Launch | None:
    """The launch an AI's reading of an instruction asks for (see prompts.launcher.INTENT_PROMPT), or None.
    Nothing is taken on trust: an app is a short name, a site is a plain web address, a search goes to a
    search page Parrot knows, an email is a draft and a calendar entry a file the user confirms."""
    def word(key: str, limit: int = 200) -> str:
        return " ".join(str(data.get(key) or "").split())[:limit].strip(" .\"“”")
    do = str(data.get("do") or "").strip().lower()
    if do == "open_app":
        app = word("app", 60)
        if app and len(app.split()) <= 4 and not _NOT_APP.match(app):
            return Launch("app", app)
    elif do == "open_site":
        url = word("url")
        url = url if re.match(r"https?://", url, re.I) else "https://" + url
        if re.fullmatch(r"https?://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(/[^\s\"<>]*)?", url):
            return Launch("url", url)
    elif do == "search":
        query, site = word("query"), word("site", 30).lower()
        if query and not _POINTS_AT_TEXT.match(query):
            return Launch("search", query, {"url": _SEARCH_SITES.get(site, _SEARCH_SITES["google"]).format(
                urllib.parse.quote_plus(query))})
    elif do == "email":
        return Launch("email", word("to", 120), {"request": text, "app": word("app", 60)})
    elif do == "event":
        return Launch("event", text)
    return None


def parse(text: str) -> Launch | None:
    t = tidy(text)
    if not t or len(t.split()) > 40:
        return None
    m = _RE_EVENT.match(t)
    if m and (m.group("what").lower().startswith("calendar") or _WHEN.search(m.group("rest"))):
        return Launch("event", t)
    m = _RE_EMAIL.match(t)
    if m and len(m.group("rest").split()) >= 1 and not _NO_RECIPIENT.match(m.group("rest").strip()):
        return Launch("email", m.group("rest").strip(), {"request": (text or "").strip()})
    whole = (text or "").strip()            # "Open Outlook. Write a draft." is two things, not an app of that name
    m = _RE_URL.match(whole)
    if m:
        url = m.group("url")
        return Launch("url", url if re.match(r"https?://", url, re.I) else "https://" + url)
    m = _RE_SEARCH.match(t)
    if m and m.group("q").strip():
        named = m.group("site") or m.group("site2") or m.group("online")
        q = m.group("q").strip().strip('"“”')
        # "find" alone is about the text ("find the typos in this paragraph"); it searches only with a place
        if (named or m.group("verb").lower() != "find") and not _POINTS_AT_TEXT.match(q):
            site = (named or "google").lower()
            return Launch("search", q, {"url": _SEARCH_SITES.get(site, _SEARCH_SITES["google"]).format(
                urllib.parse.quote_plus(q))})
    m = _RE_GOOGLE.match(t)
    if m and not _POINTS_AT_TEXT.match(m.group("q").strip()):
        q = m.group("q").strip()
        return Launch("search", q, {"url": _SEARCH_SITES["google"].format(urllib.parse.quote_plus(q))})
    m = _RE_OPEN.match(whole)
    if m and not _NOT_APP.match(m.group("app")) and len(m.group("app").split()) <= 4 \
            and not re.search(r"[.!?,]\s", m.group("app")):
        return Launch("app", m.group("app").strip().rstrip("."))
    return None


# --------------------------------------------------------------------------- email
def mailto(to: str, subject: str, body: str) -> str:
    q = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    return f"mailto:{urllib.parse.quote(to, safe='@.,+')}?{q}"


# --------------------------------------------------------------------------- calendar
def event_prompt(now: _dt.datetime | None = None) -> str:
    now = now or _dt.datetime.now().astimezone()
    return EVENT_PROMPT.format(now=now.strftime("%Y-%m-%d %H:%M"), weekday=now.strftime("%A"),
                               tz=now.tzname() or "local")


def _ics_escape(s: str) -> str:
    """One iCalendar text value. A line break inside it would start a new property, so none survives."""
    s = (s or "").replace("\r\n", "\n").replace("\r", "\n")
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


_ADDRESS = re.compile(r"^[^@\s:;,]+@[^@\s:;,]+$")


def make_ics(data: dict, now: _dt.datetime | None = None) -> str | None:
    """A one-event iCalendar file (local time) from the AI's JSON, or None if the start can't be read."""
    try:
        start = _dt.datetime.fromisoformat(str(data.get("start", ""))[:16])
    except ValueError:
        return None
    try:
        dur = int(float(data.get("duration_min") or 30))
    except (TypeError, ValueError):
        dur = 30                                          # "an hour": the model wrote words, not a number
    end = start + _dt.timedelta(minutes=max(5, min(dur, 24 * 60)))
    stamp = (now or _dt.datetime.now(_dt.UTC)).strftime("%Y%m%dT%H%M%SZ")
    people = [" ".join(a.split()) for a in data.get("attendees") or [] if isinstance(a, str) and a.strip()]
    # Only a real address is an attendee (the calendar app may send it an invitation). A name alone goes in
    # the notes: a made-up address would make the calendar try to invite nobody.
    attendees = "".join(f"ATTENDEE;CN={_ics_escape(a)}:mailto:{a}\r\n" for a in people if _ADDRESS.match(a))
    names = [a for a in people if not _ADDRESS.match(a)]
    notes = str(data.get("notes") or "")
    if names:
        notes = (notes + "\n" if notes else "") + "With: " + ", ".join(names)
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Parrot//Voice//EN\r\nBEGIN:VEVENT\r\n"
            f"UID:{uuid.uuid4()}@parrot\r\nDTSTAMP:{stamp}\r\n"
            f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}\r\nDTEND:{end.strftime('%Y%m%dT%H%M%S')}\r\n"
            f"SUMMARY:{_ics_escape(str(data.get('title') or 'Meeting'))}\r\n"
            + (f"LOCATION:{_ics_escape(str(data['location']))}\r\n" if data.get("location") else "")
            + (f"DESCRIPTION:{_ics_escape(notes)}\r\n" if notes else "")
            + attendees + "END:VEVENT\r\nEND:VCALENDAR\r\n")


def describe_event(data: dict) -> str:
    try:
        start = _dt.datetime.fromisoformat(str(data.get("start", ""))[:16])
        when = start.strftime("%a %d %b, %H:%M")
    except ValueError:
        when = ""
    return f"{data.get('title') or 'Meeting'} · {when}".strip(" ·")
