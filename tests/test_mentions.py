"""'tag Arjun Mehta' -> a real @mention in Teams / Outlook; never by accident, never with Enter."""
import time

import numpy as np
import pytest

from parrot.apps import AppContext
from parrot.backend.core import cleanup, dictation
from parrot.backend.integrations import mentions


@pytest.mark.parametrize("said, text, names", [
    ("Tag Arjun Mehta, can you review this PR?", "{{M1}}, can you review this PR?", ["Arjun Mehta"]),
    ("Thanks for the help, tag Priya Sharma and Arjun Mehta please check",
     "Thanks for the help, {{M1}} {{M2}} please check", ["Priya Sharma", "Arjun Mehta"]),
    ("Hey, tag Anil, Sunita and Mohan about the release", "Hey, {{M1}} {{M2}} {{M3}} about the release",
     ["Anil", "Sunita", "Mohan"]),
    ("Please mention Nagendra Pallakonda in this thread.", "{{M1}} in this thread.", ["Nagendra Pallakonda"]),
    ("Arjun ni tag cheyyi, idi chudu", "{{M1}}, idi chudu", ["Arjun"]),
    ("Arjun Mehta ko tag karo please", "{{M1}} please", ["Arjun Mehta"]),
    ("tag ravi kumar can you check", "{{M1}} can you check", ["ravi kumar"]),       # all-lowercase chat
])
def test_extract(said, text, names):
    assert mentions.extract(said) == (text, names)


@pytest.mark.parametrize("said", [
    "I will tag along tomorrow", "I tagged Arjun yesterday", "Arjun Mehta will review it",
    "Tag everyone in the channel", "The price tag is high", "Hashtag Diwali",
])
def test_no_mention_without_an_explicit_tag(said):
    assert mentions.extract(said)[1] == []


def test_repair_keeps_every_token_exactly_once():
    assert mentions.repair("{{M1}} can you check {{M1}}", 2) == "{{M2}} {{M1}} can you check"
    assert mentions.display("{{M1}}, can you review?", ["Arjun Mehta"]) == "@Arjun Mehta, can you review?"


def test_tokens_survive_basic_cleanup():
    assert "{{M1}}" in cleanup.basic_cleanup("um {{M1}}, can you review this?")


class FakePicker:
    def __init__(self, ok):
        self.ok, self.asked = ok, []

    def snapshot(self):
        return {"chat-list-item"}

    def pick(self, name, before):
        self.asked.append((name, before))
        return name in self.ok


def test_insert_types_the_first_name_start_and_completes_missed_names():
    log = []
    tagged, missed = mentions.insert("Hi {{M1}} and {{M2}}, please check", ["Arjun Mehta", "Priyanka"],
                                     paste=lambda s: log.append(("paste", s)),
                                     type_text=lambda s: log.append(("type", s)),
                                     picker=FakePicker({"Arjun Mehta"}), settle=0)
    assert log == [("paste", "Hi "), ("type", "@Arju"), ("type", " "), ("paste", "and "), ("type", "@Priyan"),
                   ("type", "ka"), ("paste", ", please check")]           # missed -> "@Priyanka" left as text
    assert tagged == ["Arjun Mehta"] and missed == ["Priyanka"]
    assert not any("\n" in s or "\r" in s for _, s in log)          # never an Enter key


L = ["Nagendra Pallakonda (External) Nagendra Pallakonda", "Kiran Rao kiran_rao@example.com",
     "Meera Agarwal meera_agarwal@example.com", "Meera Sharma meera_sharma@example.com",
     "Arjun Mehta arjun_mehta@example.com", "Arjun Mehta Verma arjun_verma@example.com"]


@pytest.mark.parametrize("said, labels, expect", [
    ("Nagendraa pallakonda", L[:2], 0),        # misheard ending
    ("Nagendra Pallagonda", L[:2], 0),         # misheard surname
    ("Nagendra", L[:2], 0),                   # first name only, one match
    ("Meera Agarwal", L[2:4], 0),
    ("Meera", L[2:4], None),                   # two Meeras: don't guess
    ("Arjun Mehta", L[4:6], 0),                  # exact beats a longer name
    ("Kishore Mishra", L[:2], None),            # nobody like that
])
def test_best_match(said, labels, expect):
    assert mentions.best_match(said, labels) == expect


def test_phrase_ends_end_a_name():
    joined = mentions.join_segments(["Tag Meera Agarwal", "Kaise ho dost?"])
    assert mentions.extract(joined) == ("{{M1}}. Kaise ho dost?", ["Meera Agarwal"])
    joined = mentions.join_segments(["tag Meera Agarwal", "Haan dost, batao."])      # 29 Sep: "Haan dost" was tagged
    assert mentions.extract(joined)[1] == ["Meera Agarwal"]


def _run(ctrl, monkeypatch, said, target):
    seen = {}
    monkeypatch.setattr(dictation, "has_speech", lambda s, **k: True)
    monkeypatch.setattr(ctrl, "_transcript", lambda s, live: (said, 1))
    monkeypatch.setattr(ctrl, "_finish_dictation", lambda *a, **k: seen.setdefault("finished", a))
    monkeypatch.setattr(ctrl, "_insert_with_mentions", lambda text, names, *a: seen.update(text=text, names=names))
    ctrl.settings.set("ai_polish", False)
    ctrl._process_inner(np.zeros(16000, dtype=np.int16), "dictate", AppContext(process=target[0], title=target[1]),
                        None, time.perf_counter())
    if ctrl.plat.inserted:
        seen["pasted"] = ctrl.plat.inserted[-1]
    return seen


def test_teams_dictation_with_tag_goes_to_the_mention_inserter(ctrl, monkeypatch):
    seen = _run(ctrl, monkeypatch, "Tag Arjun Mehta, can you review this?", ("ms-teams.exe", "Chat | Arjun", 0))
    assert seen["names"] == ["Arjun Mehta"] and "{{M1}}" in seen["text"] and "pasted" not in seen
    assert "@Arjun Mehta" in seen["finished"][3]                       # history shows @Arjun Mehta


def test_other_apps_type_the_words_as_said(ctrl, monkeypatch):
    seen = _run(ctrl, monkeypatch, "Tag Arjun Mehta, can you review this?", ("notepad.exe", "notes", 0))
    assert "names" not in seen and "Tag Arjun Mehta" in seen["pasted"]


def test_background_voices_quieter_than_the_user_are_dropped(audio_helpers):
    from parrot.backend.voice.stt.pipeline import LiveSession
    heard = []
    live = LiveSession(lambda wav: heard.append(len(wav)) or "text")
    tone, silence = audio_helpers["tone"], audio_helpers["silence"]
    audio = np.concatenate([tone(1.5, amp=0.3), silence(0.8), tone(1.5, amp=0.05, seed=3), silence(0.8)])
    for chunk in audio_helpers["chunks"](audio):
        live.feed(chunk)
    live.finish(timeout=5)
    assert len(heard) == 1          # the user's phrase only; the quiet one (-15 dB) is background


def test_stt_is_told_not_to_invent_background_speech():
    from parrot.backend.prompts.speech import STT_SYSTEM
    assert "other people talking in the background" in STT_SYSTEM
    assert "Never guess, invent" in STT_SYSTEM


def test_mentions_work_in_teams_and_outlook_on_both_systems():
    for ctx in (AppContext(process="ms-teams.exe"), AppContext(process="olk.exe"),
                AppContext(process="microsoft teams", bundle_id="com.microsoft.teams2"),
                AppContext(process="microsoft outlook", bundle_id="com.microsoft.Outlook"),
                AppContext(process="chrome.exe", title="Chat | Microsoft Teams")):
        assert mentions.supported(ctx), ctx
    assert not mentions.supported(AppContext(process="notepad.exe"))


@pytest.mark.parametrize("said", [
    "Did she mention Ravi yesterday?", "Don't mention Priya in the email.", "The price tag Rs 500 is wrong",
    "He forgot to mention Arjun Mehta in the notes", "You could tag Sunita if you like"])
def test_tag_and_mention_inside_a_sentence_are_just_words(said):
    assert mentions.extract(said) == (said, [])


def test_name_first_orders_work_anywhere_in_the_sentence():
    assert mentions.extract("kal Arjun ko tag karo") == ("kal {{M1}}", ["Arjun"])
