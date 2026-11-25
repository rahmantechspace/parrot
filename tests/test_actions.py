"""Voice actions: whole-utterance parsing and exact key sequences (fake sender only - no real input)."""

import pytest

from parrot.apps import AppContext
from parrot.backend.core import actions
from parrot.backend.core.actions import Action, parse_action, perform  # noqa: F401
from parrot.backend.platform.base import KEY_ACTIONS


class FakeSender:
    def __init__(self, result=True):
        self.calls = []
        self.result = result

    def __call__(self, key):
        self.calls.append(key)
        return self.result


def app(spec: str) -> AppContext:
    """"slack.exe" or "chrome.exe | WhatsApp - Google Chrome" -> AppContext."""
    proc, _, title = spec.partition("|")
    return AppContext(process=proc.strip().lower(), title=title.strip())


@pytest.mark.parametrize("text,name", [
    ("send", "send"),
    ("Send.", "send"),
    ("Send it!", "send"),
    ("send message", "send"),
    ("Send the message.", "send"),
    ("Press enter.", "send"),
    ("hit Enter", "send"),
    ("New line.", "newline"),
    ("new-line", "newline"),
    ("Next line", "newline"),
    ("New paragraph.", "paragraph"),
    ("Undo.", "undo"),
    ("Undo that.", "undo"),
    ("undo that, please", "undo"),
    ("Scratch that.", "undo_last"),
    ("Delete that!", "undo_last"),
    ("Redo.", "redo"),
    ("Re-do", "redo"),
    ("Select all.", "select_all"),
    ("Copy that.", "copy"),
    ("copy", "copy"),
    ("Paste.", "paste"),
    ("Cut.", "cut"),
    ("Delete the last word.", "delete_word"),
    ("delete last word", "delete_word"),
    ("Tab.", "tab"),
    ("Press tab.", "tab"),
    ("Press escape.", "escape"),
    ("Go to the end.", "go_end"),
    ("Go to the start.", "go_start"),
    ("Go to the beginning", "go_start"),
    ("Stop.", "cancel"),
    ("Never mind.", "cancel"),
    ("Nevermind", "cancel"),
    ("Um, send it.", "send"),
    ("  SELECT   ALL  ", "select_all"),
])
def test_parse_positive(text, name):
    a = parse_action(text)
    assert a is not None, text
    assert a.name == name


@pytest.mark.parametrize("text", [
    "please send the report to John",
    "Send me the file when you can.",
    "I will send it tomorrow.",
    "Can you undo that change in the repo?",
    "Copy that down for the meeting notes.",
    "Let's start a new line of products.",
    "We need to go to the end of the quarter first.",
    "Stop the build before lunch.",
    "Never mind the noise outside.",
    "Cancel.",                   # plausible dictation: needs "press escape"
    "Escape.",
    "cancel the meeting",
    "Enter the building",
    "Send please.",              # send-family doesn't take a trailing please
    "Delete the last sentence.",  # not supported (see module docstring)
    "Tab over to the next column and type the total",
    "",
    "   ",
    "...",
    "Paste the link here",
])
def test_parse_negative(text):
    assert parse_action(text) is None


def test_kinds():
    assert parse_action("new line").kind == "newline"
    assert parse_action("new paragraph").kind == "paragraph"
    assert parse_action("scratch that").kind == "undo_last"
    assert parse_action("never mind").kind == "cancel"
    assert parse_action("select all").kind == "keys"


def test_describe():
    assert parse_action("send it").describe() == "Sent ⏎"
    assert parse_action("undo").describe() == "Undone"
    assert parse_action("stop").describe() == "Cancelled"
    for phrase in ("new line", "scratch that", "copy", "go to the end", "delete last word"):
        assert parse_action(phrase).describe()


@pytest.mark.parametrize("phrase,expected", [
    ("send", ["enter"]),
    ("undo", ["undo"]),
    ("scratch that", ["undo"]),
    ("redo", ["redo"]),
    ("select all", ["select_all"]),
    ("copy that", ["copy"]),
    ("paste", ["paste"]),
    ("cut", ["cut"]),
    ("delete the last word", ["delete_word"]),
    ("tab", ["tab"]),
    ("press escape", ["escape"]),
    ("go to the end", ["doc_end"]),
    ("go to the start", ["doc_start"]),
])
def test_perform_exact_keys(phrase, expected):
    fake = FakeSender()
    assert perform(parse_action(phrase), send=fake, ctx=app("notepad.exe")) is True
    assert fake.calls == expected


def test_newline_editor_vs_chat():
    nl, para = parse_action("new line"), parse_action("new paragraph")
    for editor in ("notepad.exe", "WINWORD.EXE", "code.exe", ""):
        fake = FakeSender()
        perform(nl, send=fake, ctx=app(editor))
        assert fake.calls == ["enter"], editor
    for chat in ("slack.exe", "ms-teams.exe", "WhatsApp.exe", "discord.exe", "Slack",
                 "chrome.exe | WhatsApp - Google Chrome", "msedge.exe | Chat | Microsoft Teams"):
        fake = FakeSender()
        perform(nl, send=fake, ctx=app(chat))
        assert fake.calls == ["shift_enter"], chat
    fake = FakeSender()
    perform(para, send=fake, ctx=app("slack.exe"))
    assert fake.calls == ["shift_enter"] * 2
    fake = FakeSender()
    perform(para, send=fake, ctx=app("notepad.exe"))
    assert fake.calls == ["enter"] * 2


def test_newline_chat_on_macos_bundles():
    fake = FakeSender()
    perform(parse_action("new line"), send=fake, ctx=AppContext(process="slack", bundle_id="com.tinyspeck.slackmacgap"))
    assert fake.calls == ["shift_enter"]
    fake = FakeSender()
    perform(parse_action("new line"), send=fake, ctx=AppContext(process="textedit", bundle_id="com.apple.TextEdit"))
    assert fake.calls == ["enter"]


def test_send_is_enter_even_in_chat():
    fake = FakeSender()
    perform(parse_action("send it"), send=fake, ctx=app("slack.exe"))
    assert fake.calls == ["enter"]


def test_cancel_sends_nothing():
    fake = FakeSender()
    assert perform(parse_action("never mind"), send=fake) is True
    assert fake.calls == []


def test_only_known_logical_keys():
    for phrase in actions._PHRASES:
        for ctx in (app("notepad.exe"), app("slack.exe")):
            for key in actions.chords_for(parse_action(phrase), ctx):
                assert key in KEY_ACTIONS, (phrase, key)
    assert actions.DELETE_SELECTION.keys == ("delete",)


def test_sender_failure_reported():
    assert perform(parse_action("select all"), send=FakeSender(result=False)) is False
    assert perform(parse_action("select all"), send=FakeSender(result=None)) is True


def test_remember_and_scratch_that():
    actions.remember_insertion("Hello world.")
    assert actions.last_insertion() == "Hello world."
    fake = FakeSender()
    assert perform(parse_action("scratch that"), send=fake) is True
    assert fake.calls == ["undo"]
    assert actions.last_insertion() is None
    actions.remember_insertion("x")
    actions.forget_insertion()
    assert actions.last_insertion() is None


def test_is_chat_app():
    assert actions.is_chat_app(app("Teams.exe"))
    assert actions.is_chat_app(app("firefox.exe | (3) Discord | #general"))
    assert not actions.is_chat_app(app("chrome.exe | Google Docs"))
    assert not actions.is_chat_app(app(""))
    assert not actions.is_chat_app(None)


def test_a_terminal_never_gets_enter_for_new_line_and_is_not_told_it_undid_something():
    for term in (AppContext(process="terminal", bundle_id="com.apple.Terminal"), app("windowsterminal.exe")):
        assert "terminal" in term.categories
        _terminal_rules(term)


def _terminal_rules(term):
    for phrase in ("new line", "new paragraph", "scratch that", "undo", "redo"):
        assert actions.unavailable(parse_action(phrase), term), phrase       # Enter would run the command
    for phrase in ("send it", "press enter", "select all", "paste", "press tab"):
        assert actions.unavailable(parse_action(phrase), term) is None, phrase   # asked for by name: allowed
    for phrase in ("new line", "scratch that", "undo"):
        assert actions.unavailable(parse_action(phrase), app("notepad.exe")) is None
        assert actions.unavailable(parse_action(phrase), app("slack.exe")) is None
