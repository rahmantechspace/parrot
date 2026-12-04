"""“Change it”: an instruction about the text Parrot typed a moment ago, with nothing selected."""

import sys
import time

import numpy as np
import pytest

from parrot.apps import AppContext
from parrot.backend.core import dictation
from parrot.backend.core.assistant import RETRY_INSTRUCTION, is_retry, revision_request
from parrot.backend.platform.base import InsertResult, Platform, squash


# ------------------------------------------------------------ which words count
@pytest.mark.parametrize("said", [
    "change it", "Change it to Friday.", "make it shorter", "Make that more formal, please.",
    "no, make it more professional", "rewrite that", "shorten it", "translate it into French", "try again",
    "Redo that.", "can you make it friendlier?", "fix this"])
def test_clear_instructions_about_the_last_text(said):
    assert revision_request(said)


@pytest.mark.parametrize("said", [
    "Make it happen.", "Make it work by Friday.", "Fix it before the release.", "Change the meeting to Friday.",
    "Try again later.", "Change this meeting to Monday", "I will change it tomorrow.",
    "Please send the invoice today.", "make a list of groceries", "It is fine.", ""])
def test_things_said_to_other_people_are_still_typed(said):
    assert not revision_request(said)


@pytest.mark.parametrize("said", [
    "fix the last sentence", "replace Tuesday with Friday", "change the greeting to Hi team",
    "add a line to that about pricing", "make the tone warmer"])
def test_after_hey_parrot_any_edit_that_points_at_the_text_counts(said):
    assert revision_request(said, strict=False)


@pytest.mark.parametrize("said", ["make a list of groceries", "write an email to John",
                                  "what is the capital of France"])
def test_after_hey_parrot_new_requests_are_not_revisions(said):
    assert not revision_request(said, strict=False)


def test_try_again_is_a_retry_and_a_long_sentence_is_not():
    assert is_retry("try again") and is_retry("Okay, redo that.")
    assert not is_retry("try again with the other supplier and tell me what they say")


# ------------------------------------------------------------ a text field to work on
class Field(Platform):
    """A text field with a cursor and a selection, driven the way an app is: keys in, selection out.
    `wide` makes a blank line count as one step of the arrow key, as rich-text editors do."""
    name = "field"

    def __init__(self, text="", wide=False):
        self.text, self.wide = text, wide
        self.caret = self.anchor = len(text)
        self.ctx = AppContext(process="notepad.exe", title="Untitled", window=7)

    def foreground(self):
        return self.ctx

    def _step(self, pos, back):
        if self.wide and back and self.text[max(0, pos - 2):pos] == "\n\n":
            return pos - 2
        if self.wide and not back and self.text[pos:pos + 2] == "\n\n":
            return pos + 2
        return max(0, pos - 1) if back else min(len(self.text), pos + 1)

    def extend_selection(self, chars):
        for _ in range(abs(chars)):
            self.caret = self._step(self.caret, chars > 0)
        return True

    def collapse_selection(self):
        self.caret = self.anchor = max(self.caret, self.anchor)
        return True

    def get_selected_text(self):
        return self.text[min(self.caret, self.anchor):max(self.caret, self.anchor)]

    def insert_text(self, text, restore=True, verify=True, ctx=None):
        a, b = sorted((self.caret, self.anchor))
        self.text = self.text[:a] + text + self.text[b:]
        self.caret = self.anchor = a + len(text)
        return InsertResult.OK

    def send_key_action(self, action):
        return True


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def test_the_text_before_the_cursor_is_selected():
    f = Field("Dear Sam, see you on Thursday.")
    assert f.select_last_insert("see you on Thursday.")
    assert f.get_selected_text() == "see you on Thursday."


def test_an_app_that_counts_a_blank_line_as_one_step_is_corrected():
    f = Field("Earlier words. First part.\n\nSecond part.", wide=True)
    assert f.select_last_insert("First part.\n\nSecond part.")
    assert squash(f.get_selected_text()) == "First part. Second part."


def test_when_the_cursor_has_moved_nothing_stays_selected():
    f = Field("See you on Thursday. And one more thing typed by hand")
    assert not f.select_last_insert("See you on Thursday.")
    assert f.get_selected_text() == "" and f.caret == len(f.text)


def test_a_terminal_is_never_selected_in():
    f = Field("git status")
    f.ctx = AppContext(process="windowsterminal.exe", title="pwsh")
    assert "terminal" in f.ctx.categories
    assert not f.select_last_insert("git status", f.ctx)


# ------------------------------------------------------------ the whole way through
def _say(ctrl, monkeypatch, said, wake=False, mode="dictate"):
    monkeypatch.setattr(dictation, "has_speech", lambda s, **k: True)
    monkeypatch.setattr(ctrl, "_transcript", lambda s, live: (said, 1))
    ctrl.settings.set("ai_polish", False)
    ctrl._process_inner(np.zeros(16000, dtype=np.int16), mode, ctrl.platform.foreground(), None,
                        time.perf_counter(), wake=wake)


@pytest.fixture
def desk(ctrl):
    ctrl.platform = ctrl.plat = Field("Hi Sam. ")
    return ctrl


def test_change_it_replaces_what_was_just_dictated(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    assert desk.plat.text == "Hi Sam. The meeting is on Thursday at three."
    desk.router.command = "The meeting is on Friday at three."
    _say(desk, monkeypatch, "Change it to Friday.")
    assert desk.plat.text == "Hi Sam. The meeting is on Friday at three."
    user = [c for c in desk.router.calls if c[0] == "command"][-1][2]
    assert "SELECTED TEXT:\nThe meeting is on Thursday at three." in user


def test_the_new_version_can_be_changed_again(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    desk.router.command = "The meeting is on Friday at three."
    _say(desk, monkeypatch, "Change it to Friday.")
    desk.router.command = "Meeting: Friday, 3 pm."
    _say(desk, monkeypatch, "Make it shorter.")
    assert desk.plat.text == "Hi Sam. Meeting: Friday, 3 pm."


def test_try_again_asks_for_another_wording(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    desk.router.command = "We meet Thursday at three."
    _say(desk, monkeypatch, "Try again.")
    assert desk.plat.text == "Hi Sam. We meet Thursday at three."
    assert RETRY_INSTRUCTION in [c for c in desk.router.calls if c[0] == "command"][-1][2]


def test_after_typing_by_hand_the_words_are_dictation_again(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    desk.plat.insert_text(" Bring the slides.")                      # the user carried on by hand
    _say(desk, monkeypatch, "Change it to Friday.")
    assert desk.plat.text.endswith("Bring the slides. Change it to Friday.") or \
        desk.plat.text.endswith("Bring the slides.Change it to Friday.")
    assert not [c for c in desk.router.calls if c[0] == "command"]


def test_in_another_window_the_words_are_dictation(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    desk.plat.ctx = AppContext(process="notepad.exe", title="Other", window=8)
    _say(desk, monkeypatch, "Change it to Friday.")
    assert "Change it to Friday." in desk.plat.text


def test_much_later_the_words_are_dictation(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    text, key, window, when = desk.last_insert
    desk.last_insert = (text, key, window, when - dictation.REVISE_WITHIN_S - 1)
    _say(desk, monkeypatch, "Change it to Friday.")
    assert "Change it to Friday." in desk.plat.text


def test_switched_off_the_words_are_dictation(desk, monkeypatch):
    desk.settings.set("revise_last", False)
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    _say(desk, monkeypatch, "Change it to Friday.")
    assert "Change it to Friday." in desk.plat.text


def test_a_sentence_for_someone_else_is_typed(desk, monkeypatch):
    _say(desk, monkeypatch, "The build is broken again.")
    _say(desk, monkeypatch, "Fix it before the release.")
    assert "Fix it before the release." in desk.plat.text


def test_hey_parrot_replace_a_word_works_on_the_last_text(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Tuesday at three.")
    desk.router.command = "The meeting is on Friday at three."
    _say(desk, monkeypatch, "replace Tuesday with Friday", mode="command")
    assert desk.plat.text == "Hi Sam. The meeting is on Friday at three."


def test_when_the_text_cannot_be_swapped_the_ai_still_sees_it_and_parrot_says_so(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Tuesday at three.")
    monkeypatch.setattr(desk.plat, "select_last_insert", lambda text, ctx=None: False)
    desk.router.command = "The meeting is on Friday at three."
    _say(desk, monkeypatch, "replace Tuesday with Friday", mode="command")
    user = [c for c in desk.router.calls if c[0] == "command"][-1][2]
    assert "TEXT YOU WROTE JUST BEFORE" in user and "The meeting is on Tuesday at three." in user
    assert any(e[2] == "Written below" for e in desk.ui.shown("done"))


def test_scratch_that_forgets_the_last_text(desk, monkeypatch):
    _say(desk, monkeypatch, "The meeting is on Thursday at three.")
    assert desk.last_insert is not None
    _say(desk, monkeypatch, "scratch that")
    assert desk.last_insert is None


# ------------------------------------------------------------ macOS: the exact range, through Accessibility
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS Accessibility")
def test_accessibility_selects_the_range_counting_emoji_as_two(monkeypatch):
    from parrot.backend.platform.macos import ax
    value = "Hi 😀 Sam. See you\n\non Thursday. "
    state = {"range": (ax._units(value), 0)}
    monkeypatch.setattr(ax, "value", lambda el: value)
    monkeypatch.setattr(ax, "attr", lambda el, name: "range")
    real_range = ax._cfrange
    monkeypatch.setattr(ax, "_cfrange", lambda rng: state["range"])

    def set_attr(el, name, rng):
        state["range"] = real_range(rng)
        return True

    def selected(el):
        loc, n = state["range"]
        return value.encode("utf-16-le")[loc * 2:(loc + n) * 2].decode("utf-16-le")
    monkeypatch.setattr(ax, "set_attr", set_attr)
    monkeypatch.setattr(ax, "selected_text", selected)
    assert ax.select_before_caret(object(), "See you\non Thursday.")
    assert selected(None) == "See you\n\non Thursday."
    assert not ax.select_before_caret(object(), "Something else entirely.")


def test_parrots_own_rewrite_is_never_learned_as_the_users_correction(desk, monkeypatch):
    """Seen live: after "make this more formal" Parrot said "Learned your correction" about its own rewrite."""
    import threading
    desk.settings.set("auto_learn", True)
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self))
    desk.plat.focused_text = lambda ctx=None: desk.plat.text
    _say(desk, monkeypatch, "Please send the Kubernets report today.")
    watcher = [t for t in started if t.name == "auto-learn"][-1]
    desk.router.command = "Kindly send the Kubernetes report today."
    _say(desk, monkeypatch, "Make it more formal.")
    watcher.run()                                             # the watcher looks again after Parrot's rewrite
    assert desk.memory.data.get("replacements") in (None, [])
    assert not [e for e in desk.ui.shown("done") if e[2] == "Learned your correction"]
