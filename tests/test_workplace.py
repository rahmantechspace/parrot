"""Work apps (Outlook, Jira, Teams...) never get profanity or harsh wording - strict, no misses."""
import time

import numpy as np
import pytest

from parrot.apps import AppContext
from parrot.backend.core import commands, dictation, workplace

OUTLOOK = AppContext(process="olk.exe", title="Inbox - Outlook")
JIRA = AppContext(process="chrome.exe", title="[PAR-42] Login page fails - Jira")
TEAMS = AppContext(process="ms-teams.exe", title="Chat | Nagendra")
WHATSAPP = AppContext(process="whatsapp.exe", title="WhatsApp")


def _t(proc, title="", bundle=""):
    return workplace.tier(AppContext(process=proc, title=title, bundle_id=bundle))


def test_tiers():
    assert workplace.tier(OUTLOOK) == "formal"
    assert workplace.tier(JIRA) == "formal"
    assert _t("chrome.exe", "Compose - Gmail") == "formal"
    assert _t("chrome.exe", "Sprint board - Confluence") == "formal"
    assert _t("winword.exe", "Proposal.docx") == "formal"
    assert workplace.tier(TEAMS) == "chat"
    assert _t("chrome.exe", "Chat | Microsoft Teams") == "chat"
    assert workplace.tier(WHATSAPP) is None
    assert _t("notepad.exe", "notes.txt") is None
    # macOS bundle ids
    assert _t("microsoft outlook", "Inbox", "com.microsoft.Outlook") == "formal"
    assert _t("slack", "general", "com.tinyspeck.slackmacgap") == "chat"
    assert _t("whatsapp", "", "net.whatsapp.WhatsApp") is None
    # a known non-browser app's own window title never changes its tier
    assert _t("notepad.exe", "outlook-notes.txt") is None


@pytest.mark.parametrize("text", [
    "What the hell did you make man?", "this is bullshit", "you idiot", "WTF is this", "damn it",
    "ye kya chutiya code hai", "bhenchod", "gandu", "ra lanja", "vedava pani", "otha", "loosu",
    "bolimaga", "mierda", "putain", "scheisse", "kurwa", "bazmeg", "pizda", "блять", "сука", "他妈的",
    "चूतिया", "వెధవ",
])
def test_profanity_is_caught(text):
    assert workplace.find_profanity(text), text


@pytest.mark.parametrize("text", [
    "Lazy loading breaks on the future release", "Please fix the dengue dashboard", "We should assess the risk",
    "Sunni, Lund and Sule joined the call", "рублям хлеба", "Hello team, great work on the release!",
    "The class name is Assessment", "Scunthorpe office", "Knee-jerk reaction", "Sare bro mari podham",
    "Bro, out of office kanipistundi. Leave lo unnaava?", "Shell script", "Hello", "Classic assignment",
])
def test_ordinary_work_text_is_not_flagged(text):
    assert not workplace.find_profanity(text), text


def test_harsh_words_are_softened_only_in_formal_apps():
    assert workplace.find_harsh("This is useless nonsense")
    assert workplace.find_harsh("FIX THIS NOW!!!")
    assert not workplace.find_harsh("Thanks, this looks great")


def _pipeline(ctrl, monkeypatch, said, target, rewrite="Could we take another look at this together?"):
    calls = []
    monkeypatch.setattr(dictation, "has_speech", lambda s, **k: True)
    monkeypatch.setattr(ctrl, "_transcript", lambda s, live: (said, 1))
    monkeypatch.setattr(ctrl, "_finish_dictation", lambda *a, **k: None)

    def chat(job, system, user, **k):
        calls.append(system)
        return rewrite if "Rewrite the user's text" in system else user

    def hedged(job, system, user, **k):
        calls.append(system)
        return user.replace("<transcript>", "").replace("</transcript>", "").strip(), "m"
    monkeypatch.setattr(ctrl.router, "chat", chat)
    monkeypatch.setattr(ctrl.router, "chat_hedged", hedged)
    before = len(ctrl.plat.inserted)
    ctrl._process_inner(np.zeros(16000, dtype=np.int16), "dictate", target, None, time.perf_counter())
    typed = [("typed", t) for t in ctrl.plat.inserted[before:]]
    shown = [("shown",) + e[1:] for e in ctrl.ui.events if e[0] == "show"]
    return typed, shown, calls


def test_outlook_dictation_is_rewritten_professionally(ctrl, monkeypatch):
    typed, _, calls = _pipeline(ctrl, monkeypatch, "What the hell did you make man? This is useless.", OUTLOOK)
    assert typed == [("typed", "Could we take another look at this together?")]
    assert any("WORKPLACE TONE" in c for c in calls)            # the polish itself was told, too


def test_jira_text_that_stays_profane_is_held_back(ctrl, monkeypatch):
    typed, out, _ = _pipeline(ctrl, monkeypatch, "this shit is broken", JIRA, rewrite="this shit is still broken")
    assert typed == []
    assert any(o[0] == "shown" and "Held back" in o[2] for o in out)


def test_formal_apps_always_get_the_tone_rule_even_for_short_phrases(ctrl, monkeypatch):
    typed, _, calls = _pipeline(ctrl, monkeypatch, "ok thanks", OUTLOOK)
    assert any("WORKPLACE TONE" in c for c in calls) and typed


def test_teams_keeps_casual_mix_but_not_profanity(ctrl, monkeypatch):
    typed, _, _ = _pipeline(ctrl, monkeypatch, "Sare bro mari podham", TEAMS)
    assert typed == [("typed", "Sare bro mari podham")]
    typed, _, _ = _pipeline(ctrl, monkeypatch, "ra lanja, ippudu raa", TEAMS, rewrite="Bro, ippudu raa please")
    assert typed == [("typed", "Bro, ippudu raa please")]


def test_personal_apps_are_left_alone(ctrl, monkeypatch):
    typed, _, calls = _pipeline(ctrl, monkeypatch, "damn it bro", WHATSAPP)
    assert typed and "damn" in typed[0][1].lower()
    assert not any("Rewrite the user's text" in c for c in calls)


def test_answer_card_insert_is_checked_against_the_target_app(ctrl, monkeypatch):
    ctrl.plat.ctx = JIRA
    monkeypatch.setattr(ctrl.router, "chat", lambda *a, **k: "Thanks for flagging this - let's fix it together.")
    ctrl.insert_from_card("This crap is broken")
    assert wait(lambda: ctrl.plat.inserted == ["Thanks for flagging this - let's fix it together."])


def test_command_prompt_carries_the_rule(ctrl, monkeypatch):
    systems = []
    monkeypatch.setattr(commands, "heuristic_classify", lambda *a, **k: "write")
    monkeypatch.setattr(ctrl.router, "chat", lambda job, system, user, **k: systems.append(system) or "Hello team, thank you!")
    ctrl._run_command("reply to him that the build failed", None, JIRA, 1.0, time.perf_counter())
    assert "WORKPLACE TONE" in systems[-1]


def test_signoff_rule_uses_the_settings():
    rule = workplace.signoff_rule("Rahman", "Kind regards,", always=True)
    assert "Rahman" in rule and "Kind regards," in rule and "Never add a sign-off to a short reply" in rule
    assert "If the user dictated a complete email" not in workplace.signoff_rule("Rahman", "Thanks,", always=False)


def wait(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.mark.parametrize("text", [
    "Shital will join the call", "Shitij sent the deck", "Désolé pour le retard", "Use a flame retardant coating",
    "I edited it in Picsart", "El cono naranja está en la calle", "We fly to Pula on Monday",
    "Pundalik approved it", "It runs on a dumb terminal"])
def test_names_and_ordinary_words_are_not_profanity(text):
    assert workplace.find_profanity(text) == []


def test_real_profanity_is_still_found_and_the_users_dictionary_is_respected():
    assert workplace.find_profanity("this is shit") and workplace.find_profanity("shitty job")
    assert workplace.find_profanity("that was retarded")
    assert workplace.find_profanity("Ask Kutta about it") and not workplace.find_profanity("Ask Kutta about it", ["Kutta"])
