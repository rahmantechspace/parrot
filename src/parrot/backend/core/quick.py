"""One-click quick actions on selected text (from the parrot's menu or the notch island) - no speaking needed.

"rewrite" actions replace the selection with the result; "answer" actions show it in the answer card.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QuickAction:
    id: str
    label: str
    icon: str            # icon name in frontend/icons
    mode: str            # "rewrite" | "answer"
    instruction: str


ACTIONS = [
    QuickAction("fix", "Fix grammar", "check", "rewrite",
                "Fix grammar, spelling and punctuation. Keep the wording, tone, formatting and language exactly "
                "as they are otherwise."),
    QuickAction("shorter", "Make shorter", "compress", "rewrite",
                "Make it shorter and clearer. Keep every important fact, the tone and the language."),
    QuickAction("friendlier", "Friendlier", "smile", "rewrite",
                "Rewrite it warmer and friendlier, still professional. Keep the meaning and the language."),
    QuickAction("formal", "More formal", "briefcase", "rewrite",
                "Rewrite it in a polished, professional register. Keep the meaning and the language."),
    QuickAction("bullets", "Bullet points", "list", "rewrite",
                "Turn it into a clear bulleted list ('- item'). Keep every point and the language."),
    QuickAction("translate", "Translate", "globe", "rewrite",
                "Translate it into {target}. Keep the formatting, names and tone."),
    QuickAction("explain", "Explain", "sparkles", "answer",
                "Explain this simply and briefly."),
    QuickAction("summarize", "Summarize", "summary", "answer",
                "Summarize this in a few short bullet points."),
]
BY_ID = {a.id: a for a in ACTIONS}

REWRITE_SYSTEM = ("You transform the user's selected text. Apply the instruction and return ONLY the resulting "
                  "text. No preamble, no quotes, no explanations, no code fences. Never use em dashes or en dashes "
                  "as punctuation.")
