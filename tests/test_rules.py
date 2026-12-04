import json

import pytest

from parrot.apps import AppContext
from parrot.backend.core import rules
from parrot.backend.prompts.dictation import ROMANIZED_INSTRUCTION


def A(proc, title=""):
    return AppContext(process=proc, title=title)


@pytest.fixture
def ar(tmp_path):
    return rules.AppRules(tmp_path / "rules.json")


def test_defaults(ar):
    assert ar.get("slack.exe") == {"tone": None, "rules": ""}
    assert ar.all_apps() == {}
    assert ar.code_switching_mode == "default" and ar.code_switching == "romanized"
    assert ar.prompt_addendum(A("slack.exe")) == ""


def test_persistence_and_case_insensitive_keys(tmp_path):
    path = tmp_path / "rules.json"
    a = rules.AppRules(path)
    a.set_tone("Slack.EXE", "casual")
    a.set_rules("slack.exe", "  Always tag people.  ")
    a.set_tone("outlook.exe", "formal")
    a.code_switching = "romanized"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["apps"]["slack"] == {"tone": "casual", "rules": "Always tag people."}
    b = rules.AppRules(path)
    assert b.get("SLACK.exe") == {"tone": "casual", "rules": "Always tag people."}
    assert b.code_switching == "romanized"
    assert set(b.all_apps()) == {"slack", "outlook"}


def test_clearing_and_remove(ar):
    ar.set_tone("slack.exe", "clear")
    ar.set_tone("slack.exe", None)
    assert ar.all_apps() == {}
    ar.set_rules("code.exe", "x")
    ar.remove("CODE.exe")
    ar.remove("missing.exe")
    assert ar.all_apps() == {}


def test_validation(ar):
    with pytest.raises(ValueError):
        ar.set_tone("slack.exe", "sarcastic")
    with pytest.raises(ValueError):
        ar.code_switching = "klingon"
    with pytest.raises(ValueError):
        ar.set_rules("", "x")


def test_all_apps_is_a_copy(ar):
    ar.set_rules("slack.exe", "x")
    ar.all_apps()["slack"]["rules"] = "mutated"
    assert ar.get("slack.exe")["rules"] == "x"


def test_corrupt_file_falls_back(tmp_path):
    p = tmp_path / "rules.json"
    p.write_text('{"apps": [1, 2], "code_switching": "weird"}', encoding="utf-8")
    a = rules.AppRules(p)
    assert a.all_apps() == {} and a.code_switching_mode == "default"
    p.write_text("not json", encoding="utf-8")
    assert rules.AppRules(p).all_apps() == {}


def test_tone_presets_shape():
    assert set(rules.TONE_PRESETS) == {"clear", "casual", "formal"}
    for t in rules.TONE_PRESETS.values():
        for k in ("label", "description", "instruction", "you_say", "parrot_writes"):
            assert t[k] and isinstance(t[k], str)
        assert t["you_say"].startswith("hey for your information I do not know if the launch review")


def test_prompt_addendum_contents(ar):
    rule = "Always add the @ sign before a person's full name so they get tagged."
    ar.set_rules("slack.exe", rule)
    ar.set_tone("slack.exe", "formal")
    text = ar.prompt_addendum(A("SLACK.EXE"))
    assert text.startswith("APP RULES for Slack")
    assert rule in text
    assert rules.TONE_PRESETS["formal"]["instruction"] in text
    assert "come before the style and the tone" in text and "never make you answer" in text
    assert "CODE-SWITCHING" not in text
    assert ar.prompt_addendum(A("teams.exe")) == ""


def test_tone_only_has_no_custom_rules_section(ar):
    ar.set_tone("ms-teams.exe", "casual")
    text = ar.prompt_addendum(A("ms-teams.exe"))
    assert text.startswith("APP RULES for Teams") and "Tone (Casual)" in text
    assert "own rules" not in text


def test_multiline_rules_kept_verbatim(ar):
    ar.set_rules("outlook.exe", "Sign off with 'Best, Sam'.\nNever use exclamation marks.")
    text = ar.prompt_addendum(A("outlook.exe"))
    assert "Sign off with 'Best, Sam'." in text and "Never use exclamation marks." in text


def test_browser_title_keys(ar):
    ar.set_tone("gmail", "formal")
    assert "APP RULES for Gmail" in ar.prompt_addendum(A("chrome.exe", "Inbox (3) - Gmail - Google Chrome"))
    assert ar.prompt_addendum(A("chrome.exe", "YouTube")) == ""
    assert ar.prompt_addendum(A("notepad.exe", "gmail notes.txt")) == ""   # title keys only for browsers


def test_code_switching(ar):
    ar.code_switching = "romanized"
    text = ar.prompt_addendum(A("notepad.exe"))
    assert text == ROMANIZED_INSTRUCTION
    assert "Latin script" in text and "Devanagari" in text and "kya haal hai" in text
    ar.set_rules("slack.exe", "tag people")
    both = ar.prompt_addendum(A("slack.exe"))
    assert both.startswith("APP RULES for Slack") and both.endswith(ROMANIZED_INSTRUCTION)
    ar.code_switching = "NATIVE"
    assert ar.prompt_addendum(A("notepad.exe")) == ""


def test_rules_apply_to_the_same_app_on_macos(ar):
    ar.set_rules("slack.exe", "tag people")
    mac = AppContext(process="slack", bundle_id="com.tinyspeck.slackmacgap")
    assert "tag people" in ar.prompt_addendum(mac)


def test_rules_from_1x_are_converted(tmp_path):
    p = tmp_path / "rules.json"
    p.write_text('{"apps": {"slack.exe": {"tone": "casual", "rules": ""}}}', encoding="utf-8")
    a = rules.AppRules(p)
    assert set(a.all_apps()) == {"slack"}
    assert json.loads(p.read_text(encoding="utf-8"))["apps"] == {"slack": {"tone": "casual", "rules": ""}}
