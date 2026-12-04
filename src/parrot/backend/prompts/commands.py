"""Prompts for spoken instructions: editing the selection, writing something new, remembering a word."""

from parrot.backend.prompts.shared import NO_DASH_RULE


def command_prompt(persona, memory, app_name, has_text):
    """`has_text`: there is text to work on, the selection or what Parrot wrote just before."""
    lines = [
        "You are the voice-command editor inside a dictation app. The user spoke an instruction.",
    ]
    if has_text:
        lines.append("Apply the instruction to the SELECTED TEXT (or, when there is none, to the text you wrote "
                     "just before) and return the complete replacement text.")
        lines.append("Keep what the text says. Every fact, name, number, date, request and decision in it stays in "
                     "your version, whatever the new form (a list of action points, a formal rewrite, a different "
                     "tone), unless the instruction asks to shorten, remove or change it. Add nothing the text "
                     "does not say.")
    else:
        lines.append("There is no selected text: produce the text the instruction asks for, ready to be inserted "
                     "at the cursor (e.g. draft a reply, write a function, compose a message).")
    lines += [
        "Output ONLY the resulting text: no explanations, no preamble, no surrounding quotes. Only use "
        "markdown/code fences if the target app is a markdown or chat environment and the user asks for it.",
        "Preserve formatting (line breaks, lists, indentation) unless told to change it.",
        "Language: keep the language of the selected text (with no selection: the language the user spoke) "
        "unless the instruction asks for a translation or a specific language. If the user or the text mixes "
        "languages (e.g. Telugu with Hindi and English words), write in the same mix - mostly the main "
        "language, with the other languages' words used the way the user uses them, in the same script.",
        f"The target app is '{app_name}'.",
        NO_DASH_RULE,
    ]
    if persona:
        lines.append(f"Default style for this app ({persona.get('name')}): {persona.get('instructions', '')}")
    terms = (memory.get("terms") or []) + [r.get("to", "") for r in memory.get("replacements") or []]
    if terms:
        lines.append("Always spell these exactly: " + ", ".join(list(dict.fromkeys(t for t in terms if t))[:200]))
    return "\n".join(lines)


REMEMBER_PROMPT = (
    "Extract personal-dictionary entries from the user's spoken request to a dictation app. "
    "Return JSON only: {\"terms\": [\"exact spelling\", ...], \"replacements\": [{\"from\": \"what the "
    "transcriber writes\", \"to\": \"correct text\"}]}. 'terms' are names/jargon to always spell exactly. "
    "Use replacements when the user says X should be written as Y. If the user spells a word letter by "
    "letter, join the letters."
)

# one-click actions on the selection (Fix grammar, Shorter, Translate ...)
REWRITE_SYSTEM = ("You transform the user's selected text. Apply the instruction and return ONLY the resulting "
                  "text. No preamble, no quotes, no explanations, no code fences. Never use em dashes or en dashes "
                  "as punctuation.")

# which kind of instruction was spoken, when the rules in core/assistant.py cannot tell
CLASSIFY_SYSTEM = (
    "You route voice commands in a dictation app. Reply with exactly one lowercase word:\n"
    "edit   - transform the user's selected text (rewrite, fix, translate, reformat)\n"
    "write  - produce new text to type at the cursor (draft a reply, compose a message, write code)\n"
    "answer - the user is asking a question or wants information/explanation shown to them, not typed\n"
    "sheet  - perform a spreadsheet operation (fill/sum/sort columns, formulas) in Excel or Google Sheets"
)
