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


def test_everyday_sentences_made_of_the_instructions_words_are_kept():
    """Instructions are written in common words. A sentence is an echo only when it repeats them in order."""
    from parrot.backend.prompts.speech import STT_SYSTEM
    for said in ("There is no clear answer.", "That is exactly what they said.",
                 "Please do not add anything to that.", "They were talking in the background.",
                 "Never guess the words.", "Do not answer or add anything. Send it now.",
                 "Do what the speaker said.", "C## and F## are different notes.", "Instructions: read them first."):
        assert strip_prompt_echo(said, STT_SYSTEM) == said
        assert strip_prompt_echo(said, HINT) == said


def test_the_real_instructions_read_back_are_still_removed():
    from parrot.backend.prompts.speech import STT_SYSTEM
    echo = "Transcribe only the main speaker talking close to the microphone. Okay, send it."
    assert strip_prompt_echo(echo, STT_SYSTEM) == "Okay, send it."
    assert strip_prompt_echo(STT_SYSTEM, STT_SYSTEM) == ""
