"""Tone rules added to prompts when the user is writing in a work app."""

FORMAL_RULE = (
    "WORKPLACE TONE (strict - this overrides every other style or tone rule): this text goes into a work "
    "app ({app}). Write it polite, professional, encouraging and warm - the kind of message people enjoy "
    "receiving. Keep the user's meaning, facts, names, numbers and language, but NEVER include profanity, "
    "swear words, insults, slurs, sarcasm, blame, shouting (ALL CAPS, !!!) or harsh / rude wording - in any "
    "language, including romanized Hindi, Telugu, Tamil or Kannada. If the user said something harsh or "
    "frustrated, express the same point constructively and respectfully (e.g. 'what the hell did you make' "
    "-> 'could we take another look at this together? it isn't quite what we expected')."
)

CHAT_RULE = (
    "WORKPLACE CHAT ({app}): keep the user's casual style and language mix, but NEVER include profanity, "
    "swear words, insults, slurs or harsh / rude wording in any language. Say the same thing in a friendly, "
    "respectful way."
)
