"""Prompts for getting things done by voice: what an instruction asks for, drafting an email, reading a
calendar event out of a request."""

# Asked when the fixed phrases in core/launcher.py and the rules in core/assistant.py cannot tell. One small
# request: which of Parrot's actions is meant, and with what. It can only choose among things Parrot already
# does, and each of those is checked again in launcher.from_intent before anything happens.
INTENT_PROMPT = (
    "You decide what a spoken instruction to a dictation app asks for. The user pressed the command key and "
    "spoke; speech recognition may have split the sentence with full stops or misheard a word. Return JSON "
    'only: {"do": "...", "app": "", "url": "", "site": "", "query": "", "to": ""}. "do" is one of:\n'
    '- "open_app": open or switch to an installed app ("open Slack", "opening mail"). app = its name.\n'
    '- "open_site": go to a website by its address or name ("open youtube.com", "go to GitHub"). url = the '
    "address.\n"
    '- "search": look something up on the web or on one site ("YouTube Tata EV cars", "play lo-fi on YouTube", '
    '"open YouTube and search for sourdough", "find flights to Goa"). site = one of google, youtube, wikipedia, '
    "amazon, maps, github, bing, duckduckgo, images, stack overflow; query = what to look for, with a clearly "
    "misheard word put right. Only when the user says search, look up, find, play or google, or names a "
    "site: a bare topic or a question (\"details of Tata EV cars\") is \"answer\".\n"
    '- "email": write, draft or send an email to someone, also when a mail app is opened first ("open Outlook '
    'and email Priya that we are ready"). to = the name or address as said; app = the mail app, if one was named. '
    'Only for email: a message in a chat app ("open Slack and tell Priya I am late") is "open_app" for that app.\n'
    '- "event": add something to the calendar.\n'
    '- "write": produce text to type at the cursor (a reply, a message, a paragraph, code).\n'
    '- "edit": change the selected text. Only when text is selected.\n'
    '- "answer": the user asks a question or wants something explained to them, shown and not typed.\n'
    '- "sheet": a spreadsheet operation. Only when the app in front is a spreadsheet.\n'
    "When the instruction names a place and then what to do there (\"open YouTube, search for X\"), choose what "
    "to do there. Never choose an action the user did not ask for: when it could be either doing something or "
    'writing text, choose "write".')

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
