import pytest

from parrot import config
from parrot.backend.core import cleanup, dictionary, styles
from parrot.backend.prompts.commands import command_prompt
from parrot.backend.prompts.dictation import polish_prompt
from parrot.backend.prompts.shared import NO_DASH_RULE
from parrot.backend.voice.stt import hygiene

PERSONAS = config.DEFAULT_PERSONAS


def test_persona_by_process_and_browser_title():
    from parrot.apps import AppContext as A
    assert styles.match_persona(PERSONAS, A("slack.exe", ""))["id"] == "chat"
    assert styles.match_persona(PERSONAS, A("chrome.exe", "Inbox (3) - Gmail"))["id"] == "email"
    assert styles.match_persona(PERSONAS, A("chrome.exe", "Weather forecast")) is None
    # title keywords only apply to browsers, not native apps
    assert styles.match_persona(PERSONAS, A("explorer.exe", "mail")) is None
    # macOS apps match the same styles
    assert styles.match_persona(PERSONAS, A("slack", "", "com.tinyspeck.slackmacgap"))["id"] == "chat"
    assert styles.match_persona(PERSONAS, A("safari", "Inbox - Gmail", "com.apple.Safari"))["id"] == "email"


def test_replacements_whole_word_case_insensitive():
    reps = [{"from": "cube control", "to": "kubectl"}, {"from": "get", "to": "GET"}]
    assert dictionary.apply_replacements("Run Cube Control to get pods; target stays", reps) == \
        "Run kubectl to GET pods; target stays"


def test_learn_from_edit_word_and_case_fixes():
    fixes = dictionary.learn_from_edit("Hi Shivon, I pushed to github using cube control.",
                                   "Hi Siobhan, I pushed to GitHub using kubectl.")
    pairs = {(f["from"], f["to"]) for f in fixes}
    assert pairs == {("Shivon", "Siobhan"), ("github", "GitHub"), ("cube control", "kubectl")}


def test_learn_ignores_sentence_capitalization_and_big_rewrites():
    assert dictionary.learn_from_edit("the plan is fine", "The plan is fine") == []
    assert dictionary.learn_from_edit("a b c d e f", "totally different sentence written by hand now") == []


def test_merge_memory_dedupes_and_drops_spelled_letters():
    mem = {"terms": ["Kubernetes"], "replacements": []}
    added = dictionary.merge_memory(mem, terms=["kubernetes", "Siobhan"],
                                replacements=[{"from": "S I O B H A N", "to": "Siobhan"},
                                              {"from": "shivon", "to": "Siobhan"}])
    assert added == 2
    assert mem["terms"] == ["Kubernetes", "Siobhan"]
    assert mem["replacements"] == [{"from": "shivon", "to": "Siobhan"}]


def test_quick_format_only_for_simple_short_phrases():
    chat = next(p for p in PERSONAS if p["id"] == "chat")
    assert cleanup.quick_format("sounds good see you then") == "Sounds good see you then."
    assert cleanup.quick_format("sounds good.", chat) == "sounds good"
    assert cleanup.quick_format("um sounds good") is None               # filler -> needs AI
    assert cleanup.quick_format("at five no wait six") is None           # self-correction
    assert cleanup.quick_format("this sentence is definitely longer than six words total") is None


def test_implausible_speech_rate():
    assert hygiene.implausible_speech("nuvvu pedda movie chusthe, naku kuda chudalani anipistundi.", 1.1)
    assert hygiene.implausible_speech("kya aapko bhookh lagi hai", 0.8)
    assert hygiene.implausible_speech("call record on cheyandi.", 0.8)
    assert hygiene.implausible_speech("column c multiplied by column d for each row in column e", 5.4) is None
    # real, fast speech must pass: 11 short words in 2.3 s (14:41 on 6 Oct, wrongly dropped by a words/s rule)
    assert hygiene.implausible_speech("What do you see on my screen? Can you summarize it?", 2.3) is None
    assert hygiene.implausible_speech("can we please rewrite this with the action items?", 2.0) is None
    assert hygiene.implausible_speech("Can you create action items here?", 2.2) is None
    assert hygiene.implausible_speech("yes", 0.2) is None            # one quick word is always possible
    assert hygiene.implausible_speech("", 1.0) is None and hygiene.implausible_speech("a b c d", 0) is None


def test_snippets_and_hallucinations():
    snips = [{"trigger": "my email", "text": "me@example.com"}]
    assert dictionary.match_snippet("My email.", snips) == "me@example.com"
    assert dictionary.match_snippet("insert my email", snips) == "me@example.com"
    assert dictionary.match_snippet("send my email later", snips) is None
    assert hygiene.is_hallucination("Thank you.")
    assert not hygiene.is_hallucination("Thank you for the report")


def test_polish_prompt_includes_dictionary_and_persona():
    persona = PERSONAS[0]
    prompt = polish_prompt(persona, {"terms": ["Kubernetes"], "replacements": []},
                                  {"remove_fillers": True, "output_language": "German"}, "code.exe")
    assert "Kubernetes" in prompt and persona["name"] in prompt and "German" in prompt
    assert "NOT a chatbot" in prompt


def test_no_dashes_in_written_text():
    assert cleanup.no_dashes("The launch moved — again — to Thursday.") == "The launch moved, again, to Thursday."
    assert cleanup.no_dashes("Pages 3–5 are ready") == "Pages 3-5 are ready"
    assert cleanup.no_dashes("— first\n— second") == "- first\n- second"
    assert cleanup.no_dashes("well-known e-mail, not a dash") == "well-known e-mail, not a dash"
    assert cleanup.no_dashes("") == ""


def test_prompts_ask_for_no_dashes():
    from parrot import config
    assert NO_DASH_RULE in polish_prompt(None, {}, config.DEFAULT_SETTINGS, "Notes")
    assert NO_DASH_RULE in command_prompt(None, {}, "Notes", False)


def test_web_addresses_emails_and_file_names_are_typed_exactly():
    """'google.com' once became 'Google.com.' in the browser's address bar."""
    for said in ("google.com", "YouTube.com", "https://docs.python.org/3/library", "rahman@example.com",
                 "report.pdf", "main.py", "mail.google.com/mail"):
        assert cleanup.is_address(said), said
        assert cleanup.quick_format(said) == said, said
    assert cleanup.quick_format("google.com.") == "google.com"           # a stop the speech model added
    for sentence in ("hello there", "see you tomorrow", "I use google.com every day", "Node.js is fine"):
        assert not cleanup.is_address(sentence), sentence
    assert cleanup.quick_format("see you tomorrow") == "See you tomorrow."   # ordinary phrases are still sentences


def test_no_full_stop_in_one_line_boxes():
    f = cleanup.fit_field
    assert f("Best pizza near me.", "single") == "Best pizza near me"       # search box / address bar
    assert f("Is it open today?", "single") == "Is it open today?"          # questions keep their mark
    assert f("Wait...", "single") == "Wait..."
    assert f("Done. Send it over.", "single") == "Done. Send it over."      # real prose keeps its stops
    assert f("Best pizza near me.", "multi") == "Best pizza near me."       # documents and messages: unchanged
    assert f("Best pizza near me.", None) == "Best pizza near me."          # unknown field: unchanged
    assert f("", "single") == ""


def test_clean_sentences_are_typed_without_the_ai_step():
    """A punctuated, capitalised transcript with nothing to fix doesn't need a second AI pass."""
    q = cleanup.quick_format
    clean = "Please send the invoice to the finance team before the meeting on Friday."
    assert q(clean) == clean
    two = "The report is ready. I will send it over this afternoon."
    assert q(two) == two
    # anything that needs fixing still goes to the AI
    assert q("so um I think we should move the meeting to friday because of the client visit") is None    # filler
    assert q("Send it to Sarah, no wait, send it to the whole finance team by the end of today.") is None  # correction
    assert q("please send the invoice to the finance team before the meeting on friday") is None           # unpunctuated
    assert q("We need the the final numbers for the launch review before noon tomorrow please.") is None   # stutter
    assert q("The budget is twenty five thousand dollars for the first quarter of next year.") is None     # numbers
    assert q("First item new line second item for the list we talked about this morning.") is None         # command
    long = " ".join(["This is a sentence."] * 12)
    assert q(long) is None                                                                                 # long prose
    # styles that rewrite the text keep the AI
    assert q(clean, {"id": "chat"}) is None and q(clean, {"id": "code"}) is None
    assert q(clean, {"id": "email"}) == clean


def test_a_misspelt_dictionary_word_sends_the_sentence_to_the_ai():
    terms = ["Kubernetes", {"term": "Siobhan"}]
    assert cleanup.quick_format("Please ask Siobhan to review the Kubernetes rollout plan today.", terms=terms) is not None
    assert cleanup.quick_format("Please ask Shivon to review the Kubernetes rollout plan today.", terms=terms) is None
    assert cleanup.quick_format("Please send the Kubernetes rollout plan before the meeting on Friday.", terms=terms)
    assert cleanup.quick_format("Please ask Siobhan to review the Kubernetis rollout plan today.", terms=terms) is None


def test_abbreviations_and_units_that_look_like_filler_sounds_are_kept():
    from parrot.backend.core import cleanup
    assert cleanup.quick_format("Go to the ER") == "Go to the ER."
    assert cleanup.basic_cleanup("She went to the ER yesterday.") == "She went to the ER yesterday."
    assert cleanup.basic_cleanup("The gap is 5 mm wide.") == "The gap is 5 mm wide."
    assert cleanup.basic_cleanup("Um, I think, uh, we should go") == "I think, we should go"
    assert cleanup.basic_cleanup("Er, I am not sure") == "I am not sure"


def test_new_line_as_a_thing_is_not_a_line_break():
    from parrot.backend.core import cleanup
    said = "We are launching a new line of products."
    assert cleanup.basic_cleanup(said) == said
    assert cleanup.basic_cleanup("The new paragraph reads well.") == "The new paragraph reads well."
    assert cleanup.basic_cleanup("First point new line second point") == "First point\nsecond point"
    assert cleanup.basic_cleanup("Intro. New paragraph. Details") == "Intro.\n\nDetails"


def test_a_models_dictionary_reply_of_the_wrong_shape_does_no_harm():
    from parrot.backend.core import dictionary
    mem = {"terms": [], "replacements": []}
    assert dictionary.merge_memory(mem, "Siobhan", "x to y") == 0
    assert dictionary.merge_memory(mem, ["Siobhan", 7, None], [{"from": "shavon", "to": "Siobhan"}, "junk",
                                                               {"from": 3, "to": "x"}]) == 2
    assert mem == {"terms": ["Siobhan"], "replacements": [{"from": "shavon", "to": "Siobhan"}]}


def test_a_settings_file_of_the_wrong_kind_never_stops_the_app(tmp_path):
    from parrot.backend.storage.json_store import Store
    for junk in ("[]", "null", '"text"', "3"):
        path = tmp_path / "settings.json"
        path.write_text(junk, encoding="utf-8")
        assert Store(path, {"a": 1}).get("a") == 1


def test_settings_upgrades_run_oldest_first_and_survive_a_bad_version(tmp_path, monkeypatch):
    import json

    from parrot import config
    from parrot.backend.storage.json_store import Store
    path = tmp_path / "settings.json"
    monkeypatch.setattr(config, "IS_MAC", True)
    path.write_text(json.dumps({"settings_version": 5, "notch_mode": True}), encoding="utf-8")
    s = Store(path, config.DEFAULT_SETTINGS)
    config.migrate(s)
    assert s.get("notch_mode") is True and s.get("wake_word") is False       # step 8 has the last word
    path.write_text(json.dumps({"settings_version": "abc", "theme": "dark"}), encoding="utf-8")
    s = Store(path, config.DEFAULT_SETTINGS)
    config.migrate(s)                                                         # used to raise at start
    assert s.get("theme") == "dark" and s.get("settings_version") == config.SETTINGS_VERSION
    path.write_text(json.dumps({"api_key": "x", "your_name": "Sam", "wake_word": True}), encoding="utf-8")
    s = Store(path, config.DEFAULT_SETTINGS)
    config.migrate(s)                                                         # a file from before versions
    assert "api_key" not in s.data and s.get("signoff_name") == "Sam" and s.get("wake_word") is False


def test_a_speech_job_that_times_out_is_reported_not_waited_for_forever():
    from concurrent.futures import ThreadPoolExecutor

    from parrot.backend.voice.tts.audio_codec import Pipeline

    def job(_item):
        raise TimeoutError("the socket timed out")
    with ThreadPoolExecutor(1) as pool:
        with pytest.raises(TimeoutError):
            Pipeline(job, ["a"], pool).get(0)
