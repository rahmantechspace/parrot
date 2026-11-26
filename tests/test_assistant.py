import threading

import pytest

from parrot.backend.core import assistant
from parrot.backend.core.assistant import AssistantSession, classify_command, needs_selection
from parrot.backend.prompts.answers import answer_system_prompt, screen_system_prompt

# --------------------------------------------------------------------------- classify_command

@pytest.mark.parametrize("instruction, sel, app, expected", [
    # questions -> answer card
    ("Which month had the highest sales?", True, "EXCEL.EXE", "answer"),
    ("what's the recipe for this", True, "chrome.exe", "answer"),
    ("Summarize this page", True, "chrome.exe", "answer"),
    ("explain this code", True, "Code.exe", "answer"),
    ("tell me what this means", True, "", "answer"),
    ("translate this for me", True, "", "answer"),
    ("is this correct", True, "", "answer"),
    ("do we need a visa for Japan", False, "", "answer"),
    ("How many rows have a total over 100?", True, "excel.exe", "answer"),
    ("Hey Parrot, um, what time is it in Tokyo", False, "", "answer"),
    ("could you tell me the capital of France", False, "", "answer"),
    ("list the key points", True, "", "answer"),
    ("the capital of Peru?", False, "", "answer"),
    # edits of the selection -> paste
    ("make this formal", True, "", "edit"),
    ("Can you make this shorter?", True, "", "edit"),
    ("please rewrite this in bullet points", True, "", "edit"),
    ("translate this to Spanish", True, "", "edit"),
    ("fix the grammar", True, "", "edit"),
    ("summarize this into three bullets", True, "", "edit"),
    ("turn this into a table", True, "WINWORD.EXE", "edit"),
    # write requests -> paste
    ("write a reply saying I'll be late", False, "", "write"),
    ("reply saying thanks, see you Monday", True, "OUTLOOK.EXE", "write"),
    ("draft an email to the team about the outage", False, "", "write"),
    ("tell them I'll be late", False, "", "write"),
    ("fix the grammar", False, "", "write"),            # edit verb without selection -> new text
    # spreadsheet operations
    ("sum column B", False, "EXCEL.EXE", "sheet"),
    ("fill the empty cells with zero", True, "excel.exe", "sheet"),
    ("add a total row", False, "chrome.exe | Budget - Google Sheets", "sheet"),
    ("do this for all rows", True, "excel.exe", "sheet"),
    ("add a total row", False, "WINWORD.EXE", "write"),  # not a spreadsheet
    # edge cases
    ("", True, "", "edit"),
    ("   ", False, "", "write"),
    ('"Make it punchier."', True, "", "edit"),
])
def test_classify_heuristics(instruction, sel, app, expected):
    assert classify_command(instruction, sel, app) == expected


def test_heuristics_do_not_call_ai_for_clear_cases():
    ai = FakeAI(raise_exc=AssertionError("must not be called"))
    assert classify_command("what is 2+2?", False, "", ai=ai, model="m") == "answer"
    assert ai.calls == []


def test_ambiguous_without_ai_falls_back_to_current_behaviour():
    assert assistant.heuristic_classify("bananas", False) is None
    assert classify_command("bananas", True) == "edit"
    assert classify_command("bananas", False) == "write"


def test_ambiguous_asks_model_and_parses_label():
    ai = FakeAI(reply="Answer.")
    assert classify_command("the weather in Paris", False, "", ai=ai, model="m") == "answer"
    assert len(ai.calls) == 1 and ai.calls[0]["timeout"] <= 4


@pytest.mark.parametrize("reply, sel, app, expected", [
    ("sheet", False, "notepad.exe", "write"),     # sheet only in spreadsheet apps
    ("edit", False, "", "write"),                 # nothing selected to edit
    ("I think it's a banana", True, "", "edit"),  # garbage -> fallback
])
def test_model_label_sanitised(reply, sel, app, expected):
    assert classify_command("bananas", sel, app, ai=FakeAI(reply=reply), model="m") == expected


def test_model_error_falls_back():
    ai = FakeAI(raise_exc=RuntimeError("boom"))
    assert classify_command("bananas", True, "", ai=ai, model="m") == "edit"


def test_model_timeout_falls_back_quickly():
    gate = threading.Event()
    ai = FakeAI(block=gate)
    try:
        assert classify_command("bananas", False, "", ai=ai, model="m", timeout=0.2) == "write"
    finally:
        gate.set()


# --------------------------------------------------------------------------- AssistantSession

class FakeAI:
    def __init__(self, reply="ok", raise_exc=None, block=None):
        self.reply, self.raise_exc, self.block = reply, raise_exc, block
        self.calls = []

    def chat(self, model, system, user, max_tokens=2000, timeout=45):
        self.calls.append({"model": model, "system": system, "user": user, "max_tokens": max_tokens,
                           "timeout": timeout})
        if self.block:
            self.block.wait(5)
        if self.raise_exc:
            raise self.raise_exc
        return self.reply(user) if callable(self.reply) else self.reply


def test_ask_uses_selection_and_app_as_context():
    ai = FakeAI(reply="**March** had the most.")
    s = AssistantSession()
    out = s.ask("which month had the highest sales?", selection="Jan 1\nMar 9", app_label="Microsoft Excel",
                ai=ai, model="gpt")
    assert out == "**March** had the most."
    call = ai.calls[0]
    assert call["model"] == "gpt"
    assert "Jan 1\nMar 9" in call["system"] and "Microsoft Excel" in call["system"]
    assert "never claim" in call["system"].lower()
    assert call["user"] == "which month had the highest sales?"
    assert [m["role"] for m in s.messages] == ["user", "assistant"]


def test_follow_up_includes_history_and_keeps_selection():
    ai = FakeAI(reply=lambda user: f"answer {user.count('User')}")
    s = AssistantSession(ai=ai, model="m")
    s.ask("which month was best?", selection="DATA")
    s.follow_up("and the worst?")
    second = ai.calls[1]
    assert "which month was best?" in second["user"]
    assert "and the worst?" in second["user"]
    assert "DATA" in second["system"]
    assert len(s.messages) == 4


def test_ask_starts_a_new_conversation():
    ai = FakeAI()
    s = AssistantSession(ai=ai, model="m")
    s.ask("first?")
    s.follow_up("second?")
    s.ask("unrelated?")
    assert len(s.messages) == 2
    assert ai.calls[-1]["user"] == "unrelated?"


def test_reset_clears_everything():
    s = AssistantSession(ai=FakeAI(), model="m")
    s.ask("q?", selection="sel", app_label="Chrome")
    s.reset()
    assert s.messages == [] and s.selection == "" and not s.active


def test_history_truncated_to_last_messages():
    s = AssistantSession(ai=FakeAI(), model="m", max_messages=10)
    s.ask("q0?")
    for i in range(1, 12):
        s.follow_up(f"q{i}?")
    msgs = s.messages
    assert len(msgs) == 10
    assert msgs[0]["role"] == "user" and msgs[0]["content"] == "q7?"
    assert msgs[-1]["role"] == "assistant"


def test_needs_selection_short_circuits_without_ai():
    ai = FakeAI(raise_exc=AssertionError("must not be called"))
    s = AssistantSession(ai=ai, model="m")
    assert s.ask("summarize this page") == assistant.NEED_SELECTION
    assert s.ask("what's the recipe for this?") == assistant.NEED_SELECTION
    assert ai.calls == []


def test_this_in_follow_up_refers_to_the_conversation():
    ai = FakeAI(reply="sure")
    s = AssistantSession(ai=ai, model="m")
    s.ask("what is the capital of France?")
    assert s.follow_up("explain this in more detail") == "sure"
    assert len(ai.calls) == 2


def test_needs_selection_detection():
    assert needs_selection("summarize this page")
    assert needs_selection("what does this email say")
    assert not needs_selection("what is the capital of France?")
    assert not needs_selection("how does this work in general")  # vague 'this' without a noun is left to the model


def test_reset_during_call_discards_result():
    gate = threading.Event()
    ai = FakeAI(block=gate)
    s = AssistantSession(ai=ai, model="m")
    t = threading.Thread(target=lambda: s.ask("slow?"))
    t.start()
    while not ai.calls:
        pass
    s.reset()
    gate.set()
    t.join(5)
    assert s.messages == []


def test_ai_errors_propagate():
    s = AssistantSession(ai=FakeAI(raise_exc=RuntimeError("down")), model="m")
    with pytest.raises(RuntimeError):
        s.ask("what time is it?")
    assert s.messages == []


def test_answer_is_tidied():
    s = AssistantSession(ai=FakeAI(reply="```markdown\n## Result\n\n\n\nMarch wins\n```"), model="m")
    assert s.ask("which?") == "Result\n\nMarch wins"


def test_answers_come_back_in_the_language_of_the_question():
    """An English question was answered in Chinese: the prompt said "... not in English"."""
    from parrot.backend.core import assistant
    prompt = answer_system_prompt("Chrome", "")
    assert "not in English" not in prompt and "an English question gets an English answer" in prompt
    sent = {}

    class AI:
        def chat(self, model, system, user, **k):
            sent["system"] = system
            return "Warsaw."
    assistant.AssistantSession(AI(), "m").ask("What's the capital of Poland?", selection="", app_label="Chrome")
    assert sent["system"].endswith("The question is in English: answer in English.")


def test_screen_answers_come_back_in_the_language_of_the_question():
    """6 Oct: "what do you see on my screen, summarize it" (English) was answered in Telugu: the prompt said
    "not in English"."""
    from parrot.backend.core.assistant import _question_language
    en = screen_system_prompt("Teams", "", _question_language("What do you see on my screen? Can you summarize it?"))
    assert "The question is in English: answer in English" in en and "not in English" not in en
    hi = screen_system_prompt("Teams", "", _question_language("मेरी स्क्रीन पर क्या है?"))
    assert "answer in Hindi" in hi
    assert "not in English" not in screen_system_prompt("Teams", "")
