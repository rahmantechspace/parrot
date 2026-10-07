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

_RE_SEARCH = re.compile(_POLITE + r"(?:search|look\s+up|find)\s+(?:(?:on\s+)?(?P<site>google maps|google|the web|web|youtube|"
                        r"wikipedia|bing|duckduckgo|amazon|maps|github|stack overflow|images|online)\s+)?(?:for\s+)?"
                        r"(?P<q>.+?)(?:\s+(?:on|in)\s+(?P<site2>google maps|google|the web|youtube|wikipedia|bing|amazon|"
                        r"maps|github|stack overflow|images))?[\s.!?]*$", re.I)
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
# Things that sound like "open X" but are edits of the text ("open a new paragraph" ...)
_NOT_APP = re.compile(r"^(?:a|an|the|new|this|that|it|up|bracket|paren|quote|line|paragraph|tab|file|folder|"
                      r"settings|menu|window|link|door|mind)\b", re.I)


def parse(text: str) -> Launch | None:
    t = (text or "").strip()
    if not t or len(t.split()) > 40:
        return None
    m = _RE_EVENT.match(t)
    if m:
        return Launch("event", t)
    m = _RE_EMAIL.match(t)
    if m and len(m.group("rest").split()) >= 1:
        return Launch("email", m.group("rest").strip(), {"request": t})
    m = _RE_URL.match(t)
    if m:
        url = m.group("url")
        return Launch("url", url if re.match(r"https?://", url, re.I) else "https://" + url)
    m = _RE_SEARCH.match(t)
    if m and m.group("q").strip():
        site = (m.group("site") or m.group("site2") or "google").lower()
        q = m.group("q").strip().strip('"“”')
        return Launch("search", q, {"url": _SEARCH_SITES.get(site, _SEARCH_SITES["google"]).format(
            urllib.parse.quote_plus(q))})
    m = _RE_GOOGLE.match(t)
    if m and len(m.group("q").split()) >= 1:
        q = m.group("q").strip()
        return Launch("search", q, {"url": _SEARCH_SITES["google"].format(urllib.parse.quote_plus(q))})
    m = _RE_OPEN.match(t)
    if m and not _NOT_APP.match(m.group("app")) and len(m.group("app").split()) <= 4:
        return Launch("app", m.group("app").strip().rstrip("."))
    return None


# --------------------------------------------------------------------------- email
EMAIL_PROMPT = (
    "You draft emails for a voice assistant. From the user's spoken request, return JSON only: "
    '{"to": "email address or name as said", "subject": "...", "body": "..."}. '
    "Write the body ready to send: greeting on its own line, short paragraphs, a sign-off line. "
    "Keep the user's language. Don't invent facts, dates or numbers the user didn't give. Never use em "
    "dashes or en dashes as punctuation.")


def mailto(to: str, subject: str, body: str) -> str:
    q = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    return f"mailto:{urllib.parse.quote(to, safe='@.,+')}?{q}"


# --------------------------------------------------------------------------- calendar
EVENT_PROMPT = (
    "Extract a calendar event from the user's spoken request. Now is {now} ({weekday}), time zone {tz}. "
    'Return JSON only: {{"title": "...", "start": "YYYY-MM-DDTHH:MM", "duration_min": 30, "location": "", '
    '"attendees": ["name or email"], "notes": ""}}. Resolve relative dates ("tomorrow", "next Friday") from now. '
    "If no time is given use 09:00. Default duration 30 minutes unless said.")


def event_prompt(now: _dt.datetime | None = None) -> str:
    now = now or _dt.datetime.now().astimezone()
    return EVENT_PROMPT.format(now=now.strftime("%Y-%m-%d %H:%M"), weekday=now.strftime("%A"),
                               tz=now.tzname() or "local")


def _ics_escape(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def make_ics(data: dict, now: _dt.datetime | None = None) -> str | None:
    """A one-event iCalendar file (local time) from the AI's JSON, or None if the start can't be read."""
    try:
        start = _dt.datetime.fromisoformat(str(data.get("start", ""))[:16])
    except ValueError:
        return None
    dur = int(data.get("duration_min") or 30)
    end = start + _dt.timedelta(minutes=max(5, min(dur, 24 * 60)))
    stamp = (now or _dt.datetime.now(_dt.UTC)).strftime("%Y%m%dT%H%M%SZ")
    people = [a.strip() for a in data.get("attendees") or [] if isinstance(a, str) and a.strip()]
    # Only a real address is an attendee (the calendar app may send it an invitation). A name alone goes in
    # the notes: a made-up address would make the calendar try to invite nobody.
    attendees = "".join(f"ATTENDEE;CN={_ics_escape(a)}:mailto:{a}\r\n" for a in people if "@" in a)
    names = [a for a in people if "@" not in a]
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
