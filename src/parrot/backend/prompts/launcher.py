"""Prompts for getting things done by voice: drafting an email, reading a calendar event out of a
request."""

EMAIL_PROMPT = (
    "You draft emails for a voice assistant. From the user's spoken request, return JSON only: "
    '{"to": "email address or name as said", "subject": "...", "body": "..."}. '
    "Write the body ready to send: greeting on its own line, short paragraphs, a sign-off line. "
    "Keep the user's language. Don't invent facts, dates or numbers the user didn't give. Never use em "
    "dashes or en dashes as punctuation.")

EVENT_PROMPT = (
    "Extract a calendar event from the user's spoken request. Now is {now} ({weekday}), time zone {tz}. "
    'Return JSON only: {{"title": "...", "start": "YYYY-MM-DDTHH:MM", "duration_min": 30, "location": "", '
    '"attendees": ["name or email"], "notes": ""}}. Resolve relative dates ("tomorrow", "next Friday") from now. '
    "If no time is given use 09:00. Default duration 30 minutes unless said.")
