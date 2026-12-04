"""Updates and problem reports: the pure parts (no Qt, no network of their own).

`fetch_release` asks a GitHub "releases/latest" feed whether something newer than the running version exists;
`issue_url` builds a pre-filled "new issue" link (version, system, the tail of the log) so a user can report a
problem in two clicks. Anything that could identify the user (home folder, API keys) is scrubbed before it goes
into the report, and the report is only ever opened in the user's own browser: nothing is sent by itself.
"""
from __future__ import annotations

import logging
import platform as _platform
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

log = logging.getLogger(__name__)

MAX_URL = 7000                 # browsers and GitHub accept ~8 KB; keep the pre-filled issue comfortably under
LOG_LINES = 40
LOG_CHARS = 3500

# Keys with a known start, then anything long and random: some providers' keys (Mistral, Azure, a company's own
# endpoint) are plain hex or letters and digits with no prefix to go by.
_KEY = re.compile(r"\b(sk-[A-Za-z0-9_-]{8,}|sk_[A-Za-z0-9_-]{8,}|gsk_[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{20,}|"
                  r"xai-[A-Za-z0-9_-]{8,}|sk-or-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{12,})")
_LABELLED = re.compile(r"(?i)\b((?:api[-_ ]?key|authorization|token|secret|password)\s*[:=]\s*)[\"']?[^\s\"',;]{6,}")
_RANDOM = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{32,}(?![A-Za-z0-9])")


def newer(a: str, b: str) -> bool:
    """True if version string `a` is newer than `b` ("2.1.0" > "2.0.3"; non-numeric parts count as 0)."""
    def parts(v):
        return [int(x) if x.isdigit() else 0 for x in v.strip().lstrip("vV").split(".")[:3]]
    return parts(a) > parts(b)


@dataclass(frozen=True)
class Release:
    tag: str
    url: str


def parse_release(data: dict, homepage: str = "") -> Release | None:
    """The GitHub release JSON -> (version, page to download from), or None when the feed is empty/odd."""
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip().lstrip("vV")
    if not tag:
        return None
    url = str(data.get("html_url") or "").strip()
    if not url and homepage:
        url = homepage.rstrip("/") + "/releases/latest"
    return Release(tag, url)


@dataclass(frozen=True)
class Check:
    ok: bool
    message: str                 # for the user
    url: str = ""                # download page when something newer exists, else ""
    tag: str = ""                # that newer version

    def __iter__(self):          # (ok, message, url) - the shape the UI callbacks take
        yield from (self.ok, self.message, self.url)


def fetch_release(url: str, current: str, homepage: str = "", get=None, timeout: float = 8.0) -> Check:
    """Ask the feed; never raises. `get` is requests.get or a stand-in (tests)."""
    if get is None:
        import requests
        get = requests.get
    try:
        r = get(url, timeout=timeout, headers={"Accept": "application/vnd.github+json"})
    except Exception as e:
        log.info("update check failed: %s", e)
        return Check(False, "Couldn't check for updates (offline?).")
    if getattr(r, "status_code", 0) != 200:
        return Check(False, "Couldn't check for updates right now.")
    try:
        rel = parse_release(r.json(), homepage)
    except Exception:
        rel = None
    if rel is None:
        return Check(False, "Couldn't check for updates right now.")
    if newer(rel.tag, current):
        return Check(True, f"Parrot {rel.tag} is available.", rel.url, rel.tag)
    return Check(True, f"You're on the latest version ({current}).")


# ----------------------------------------------------------------------------- problem reports
def system_summary() -> str:
    """"macOS 15.1 (arm64)", "Windows 11 (10.0.26100, AMD64)" - what a bug report needs, nothing personal."""
    arch = _platform.machine() or "?"
    try:
        if sys.platform == "darwin":
            return f"macOS {_platform.mac_ver()[0] or '?'} ({arch})"
        if sys.platform == "win32":
            ver = _platform.version()
            build = int(ver.split(".")[-1]) if ver.count(".") == 2 and ver.split(".")[-1].isdigit() else 0
            name = "Windows 11" if build >= 22000 else f"Windows {_platform.release()}"
            return f"{name} ({ver}, {arch})"
        return f"{_platform.system()} {_platform.release()} ({arch})"
    except Exception:
        return f"{sys.platform} ({arch})"


def scrub(text: str, home: str | None = None) -> str:
    """Take the user's home folder (their username) and anything that looks like an API key out of `text`."""
    home = home if home is not None else str(Path.home())
    if home and len(home) > 3:
        # any case: Windows paths are written "C:\\Users\\Sam" in one place and "c:\\users\\sam" in another
        for h in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
            text = re.sub(re.escape(h), "~", text, flags=re.IGNORECASE)
    text = _KEY.sub(lambda m: m.group(0)[:4] + "…", text)
    text = _LABELLED.sub(lambda m: m.group(1) + "…", text)
    return _RANDOM.sub("…", text)


def log_tail(path, lines: int = LOG_LINES, max_chars: int = LOG_CHARS) -> str:
    """The last `lines` lines of the log, scrubbed, at most `max_chars` (cut from the front)."""
    try:
        data = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    tail = "\n".join(data.rstrip().splitlines()[-lines:])
    tail = scrub(tail)
    if len(tail) > max_chars:
        tail = "…" + tail[-max_chars:]
    return tail


def issue_url(homepage: str, version: str, system: str = "", log_text: str = "", title: str = "",
              packaged: bool | None = None) -> str:
    """A GitHub "new issue" link with the environment and log pre-filled. "" when there is no public homepage."""
    homepage = (homepage or "").rstrip("/")
    if not homepage:
        return ""
    system = system or system_summary()
    packaged = bool(getattr(sys, "frozen", False)) if packaged is None else packaged
    head = (f"**What happened**\n\n(What did you do, what did you expect, what happened instead?)\n\n"
            f"**Environment**\n\n- Parrot {version} ({'installer' if packaged else 'source'})\n- {system}\n"
            f"- Python {_platform.python_version()}\n")
    base = f"{homepage}/issues/new?"
    title = title or f"Problem in Parrot {version} on {system.split(' (')[0]}"

    def build(log_part: str) -> str:
        body = head + (f"\n**Log (last lines)**\n\n```\n{log_part}\n```\n" if log_part else "")
        return base + urlencode({"title": title, "body": body})

    url = build(log_text)
    while len(url) > MAX_URL and log_text:            # the log is the only elastic part: trim it from the front
        cut = max(len(log_text) - max(200, (len(url) - MAX_URL) // 2), 0)
        log_text = ("…" + log_text[cut:]) if cut else ""
        if cut == 0:
            log_text = ""
        url = build(log_text)
    return url
