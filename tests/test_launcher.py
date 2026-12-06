from urllib.parse import urlsplit

from parrot.backend.core import launcher


def test_a_name_without_an_address_is_never_invited():
    ics = launcher.make_ics({"title": "Budget", "start": "2026-10-06T15:00", "attendees": ["Ravi", "priya@example.com"],
                             "notes": "Bring the numbers"})
    assert "invalid" not in ics and ics.count("ATTENDEE") == 1
    assert "ATTENDEE;CN=priya@example.com:mailto:priya@example.com" in ics
    assert "DESCRIPTION:Bring the numbers\\nWith: Ravi" in ics
    assert "DESCRIPTION:With: Ravi" in launcher.make_ics({"start": "2026-10-06T15:00", "attendees": ["Ravi"]})


def test_edits_that_sound_like_launches_are_left_to_the_editor():
    for said in ("find the typos in this paragraph", "find a better word for happy", "google it", "search this",
                 "add a call to action at the end", "create a meeting agenda from these notes",
                 "put a reminder at the top of this email", "email him that I am running late"):
        assert launcher.parse(said) is None, said


def test_real_launches_still_work():
    assert launcher.parse("search YouTube for lo-fi music").extra["url"].startswith("https://www.youtube.com/")
    assert launcher.parse("look up the capital of Peru").kind == "search"
    assert launcher.parse("find cheap flights online").target == "cheap flights"
    assert launcher.parse("find parrot pictures on google").kind == "search"
    assert launcher.parse("google best pizza near me").kind == "search"
    assert launcher.parse("add a meeting tomorrow at 3 with Ravi about Q4").kind == "event"
    assert launcher.parse("schedule a call on Friday").kind == "event"
    assert launcher.parse("put a reminder in my calendar to call mum").kind == "event"
    assert launcher.parse("email Priya about the launch").kind == "email"
    assert launcher.parse("open Slack").kind == "app"


def test_the_models_event_cannot_break_the_calendar_file():
    ics = launcher.make_ics({"start": "2026-12-10T15:00", "duration_min": "an hour",
                             "title": "Sync\r\nATTENDEE:mailto:x@evil.test",
                             "attendees": ["a@b.co\r\nATTENDEE:mailto:x@evil.test", "ravi@example.com", "Priya"]})
    lines = ics.split("\r\n")
    assert [ln for ln in lines if ln.startswith("ATTENDEE")] == ["ATTENDEE;CN=ravi@example.com:mailto:ravi@example.com"]
    assert "DTEND:20261210T153000" in lines


# --------------------------------------------------------------------------- intent read by the AI (5 Dec)
def test_a_pause_in_the_middle_of_an_instruction_does_not_end_up_in_the_search():
    assert launcher.parse("Search YouTube for. Sir, dove.").target == "Sir, dove"
    r = launcher.parse("Search YouTube. For OpenAI.")
    assert r.kind == "search" and r.target == "OpenAI" and urlsplit(r.extra["url"]).hostname == "www.youtube.com"
    assert launcher.parse("Open youtube.com").target == "https://youtube.com"
    assert launcher.parse("Open Outlook.").target == "Outlook"
    assert launcher.parse("Open Outlook. Write a draft.") is None          # two things: read for its intent
    assert launcher.starts_like_an_action("Open Outlook. Write a draft.")
    assert launcher.starts_like_an_action("Opening mail.") and launcher.starts_like_an_action("Play lo-fi on YouTube")
    assert not launcher.starts_like_an_action("Reply to him that the build failed")


def test_what_the_ai_reads_is_turned_into_a_launch_only_when_it_is_safe():
    f = launcher.from_intent
    s = f({"do": "search", "site": "YouTube", "query": "Tata EV cars"}, "YouTube. Tata EV cars.")
    assert s.kind == "search" and s.extra["url"] == "https://www.youtube.com/results?search_query=Tata+EV+cars"
    assert urlsplit(f({"do": "search", "site": "some site", "query": "parrots"}, "x").extra["url"]).hostname == "www.google.com"
    assert f({"do": "search", "query": ""}, "x") is None and f({"do": "search", "query": "this"}, "x") is None
    assert f({"do": "open_app", "app": "Mail."}, "Opening mail.").target == "Mail"
    assert f({"do": "open_app", "app": "the very long name of some app here"}, "x") is None
    assert f({"do": "open_site", "url": "github.com"}, "Go to GitHub").target == "https://github.com"
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "https://", "ftp://x.y", "https://exa mple.com", "localhost"):
        assert f({"do": "open_site", "url": bad}, "x") is None, bad
    e = f({"do": "email", "to": "Priya", "app": "Outlook"}, "Open Outlook and email Priya that we are ready")
    assert e.kind == "email" and e.extra == {"request": "Open Outlook and email Priya that we are ready", "app": "Outlook"}
    assert f({"do": "event"}, "lunch with Sam on Friday at 1").kind == "event"
    for not_a_launch in ("write", "edit", "answer", "sheet", "delete_everything", ""):
        assert f({"do": not_a_launch}, "x") is None
