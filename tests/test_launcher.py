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
