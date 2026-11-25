

def test_a_name_without_an_address_is_never_invited():
    from parrot.backend.core import launcher
    ics = launcher.make_ics({"title": "Budget", "start": "2026-10-06T15:00", "attendees": ["Ravi", "priya@example.com"],
                             "notes": "Bring the numbers"})
    assert "invalid" not in ics and ics.count("ATTENDEE") == 1
    assert "ATTENDEE;CN=priya@example.com:mailto:priya@example.com" in ics
    assert "DESCRIPTION:Bring the numbers\\nWith: Ravi" in ics
    assert "DESCRIPTION:With: Ravi" in launcher.make_ics({"start": "2026-10-06T15:00", "attendees": ["Ravi"]})
