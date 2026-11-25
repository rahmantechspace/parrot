"""Speech models read their instructions back on silence; that text must never reach the user's document."""
from parrot.backend.ai.providers.base import strip_prompt_echo

HINT = ("The speaker speaks English, Telugu and Hindi (sometimes mixed in one sentence). They often mix "
        "languages in a single sentence. Transcribe exactly what is said; do not translate.")


def test_pure_echo_becomes_empty():
    echo = ("context: ###\nThe speaker speaks English, Telugu and Hindi (sometimes mixed in one sentence). "
            "They often mix languages in a single sentence.")
    assert strip_prompt_echo(echo, HINT) == ""


def test_echo_around_real_speech_is_removed_and_speech_kept():
    mixed = "context: ###\nThe speaker speaks English, Telugu and Hindi. Send the report to Priya by Friday."
    assert strip_prompt_echo(mixed, HINT) == "Send the report to Priya by Friday."


def test_normal_speech_is_untouched():
    for said in ("Hello.", "This happened.", "Can you speak to the English team about it?",
                 "Main kal office aaunga, then we can discuss."):
        assert strip_prompt_echo(said, HINT) == said
    assert strip_prompt_echo("", HINT) == ""
    assert strip_prompt_echo("Hi there.", None) == "Hi there."
