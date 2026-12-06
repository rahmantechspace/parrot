<div align="center">

<img src="docs/img/parrot-toward.webp" width="132" alt="The parrot">

# Parrot

### You talk. It types.

Voice dictation and a voice assistant that works in every app on your Mac.<br>
Open source, free forever, and it runs on the AI you choose.

<a href="https://github.com/rahmantechspace/parrot/releases/download/v2.0.0/Parrot-2.0.0.dmg"><img src="https://img.shields.io/badge/Download_for_Mac-2.0.0-1560d4?style=for-the-badge&logo=apple&logoColor=white" alt="Download Parrot 2.0.0 for Mac"></a>

[Website](https://heyparrot.app) · [All releases](https://github.com/rahmantechspace/parrot/releases) · [Report a problem](https://github.com/rahmantechspace/parrot/issues/new/choose) · [What changed](CHANGELOG.md)

[![Release](https://img.shields.io/github/v/release/rahmantechspace/parrot?color=2a9d4b)](https://github.com/rahmantechspace/parrot/releases/latest)
[![Tests](https://github.com/rahmantechspace/parrot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rahmantechspace/parrot/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache_2.0-2a9d4b)](LICENSE)
![macOS 13 or later, Apple silicon](https://img.shields.io/badge/macOS-13%2B_Apple_silicon-10261c)
![Windows is coming](https://img.shields.io/badge/Windows-coming-55695d)

<img src="docs/img/ui-home.webp" width="820" alt="Parrot's home page: how to use it, your totals and your recent dictations">

</div>

Press a shortcut, or say **"Hey Parrot"**, and speak the way you normally do. When you pause, clean text
appears where your cursor is, written in the style of the app you are in.

## You say it, Parrot writes it

| Where | You say | Parrot types |
|---|---|---|
| **Mail** | "um hey team what the hell is going on, the customer called again, the login page is broken, can someone fix it today" | Hi team,<br><br>The customer has called again about the login page, which is not working. Could someone please look into it today?<br><br>Best regards,<br>Asha |
| **Slack** | "um so the meeting is at five no wait six tomorrow and uh bring the report" | The meeting is at 6 tomorrow, and please bring the report. |
| **WhatsApp** | "सर, what happened sir, आपको कितनी बार कॉल कर रहे हैं, आप फोन ही नहीं उठा रहे हो" | Sir, what happened? Aapko kitni baar call kar rahe hain, aap phone hi nahi utha rahe ho. |
| **Notes**, right after dictating | "change it to Friday" | Let's meet on **Friday** at 3 to go through the plan. |

Fillers go, the correction you made mid-sentence is the one that counts, and mixed speech stays mixed.
Nothing is translated unless you ask.

## What it does

- **Works everywhere:** Types into any app with the system's own paste (and Accessibility on macOS), never a
  keyboard hook. Your clipboard is restored afterwards.
- **Fast:** Phrases are transcribed while you talk, clean-up races the two best models, and short phrases
  skip the AI. About a second for a short phrase; a few seconds when the text needs clean-up, depending on
  your provider.
- **A style for each app:** Email, Messaging, Developer, Notes & Docs, AI prompting and more, matched by app
  and by browser tab, all editable. Work apps are kept professional automatically.
- **The way you speak:** Mixed speech (Hinglish, Tenglish and others) is kept as spoken, in the letters
  people type it in.
- **Ask, and get an answer:** "Hey Parrot, summarize this", "what does this error mean?" (looking at your
  window if you allow it), follow-ups, and read-aloud in a natural voice.
- **Quick actions:** Select text and click the parrot: Fix grammar, Shorter, Friendlier, Formal, Bullets,
  Translate, Explain, Summarize.
- **Gets things done:** "Open Slack", "search YouTube for…", "email Priya about the launch", "add a meeting
  tomorrow at 3", Excel and Numbers formulas by voice, real @mentions in Teams and Outlook.
- **Learns your words:** A personal dictionary, voice snippets, and it learns from the corrections you make.
- **A living parrot:** It sits on your desktop or, on a MacBook, peeks out of the camera notch.

<div align="center">
<img src="docs/img/ui-answer.webp" width="440" align="top" alt="An answer card: Parrot explains a 502 error, with Copy, Insert and Follow up">
&nbsp;&nbsp;
<img src="docs/img/ui-menu.webp" width="230" align="top" alt="The parrot's menu: quick actions on the selected text">
</div>

## Bring the AI you already trust

Paste one key and Parrot recognises the provider: **Google Gemini, OpenAI, xAI Grok, Anthropic Claude, Groq,
OpenRouter, Mistral, DeepSeek, Azure OpenAI**, or any OpenAI-compatible server. Or run fully **offline** with
Whisper and Ollama or LM Studio. There is no Parrot account and no subscription; you pay your provider for
what you use, and the Usage page shows what that came to.

## Private by design

- **Your keys stay on your computer:** in the macOS keychain in signed releases, otherwise in a file only
  your account can read.
- **Your words go only to the provider you chose.** There is no Parrot server, no account, no analytics.
  Apart from your provider, Parrot contacts one address by itself: GitHub, once a day, to look for a new
  version.
- **The wake word is recognised on your computer.** Nothing leaves it until you have said the words.
- **The screen is read only when you ask** and have allowed it.

## Get started

1. **[Download Parrot for Mac](https://github.com/rahmantechspace/parrot/releases/download/v2.0.0/Parrot-2.0.0.dmg)** and open the `.dmg`.
2. **Drag Parrot into Applications**, then open it from there.
3. **Follow the welcome guide.** It takes about two minutes: connect an AI provider (or choose offline),
   pick your languages and shortcut, and allow Microphone and Accessibility so Parrot can hear you and type
   for you.

Needs macOS 13 or later on a Mac with Apple silicon (M1 or newer).

**Windows** is not released yet. The app is built from the same code, but it comes out only once the
installer has been tried on real PCs (Windows 10 version 1809 or later, or Windows 11; 64-bit). See
[`docs/STATUS.md`](docs/STATUS.md).

**Something not working, or a question?** In the app, **About → Report a problem**; here, an
[issue](https://github.com/rahmantechspace/parrot/issues/new/choose); or write to hello@heyparrot.app.

## Develop

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m parrot                                         # run from source
pytest                                                   # tests (offline, no keys needed)
ruff check                                               # lint
mypy                                                     # types
python scripts/build.py                                  # build the app for this OS (see packaging/)
```

Optional offline speech-to-text: `pip install -e ".[local]"`.

## Architecture

<details>
<summary>The source tree, folder by folder</summary>

```
src/parrot/
  app.py                 the Qt application: starts everything, tray / menu bar, single instance
  config.py  secrets.py  settings and their defaults; where API keys are kept
  logs.py                the log file: one format, a logger per module, your words kept out

  frontend/              everything you see: design system, bubble, answer card, quick menu, main window
                         and its pages, onboarding
    parrot/                the parrot itself: how it is drawn, how it behaves, the desktop and the notch

  backend/
    core/                the controller, one file per job (session, dictation, commands, answers), and one
                         module per feature: clean-up, dictionary, styles, languages, voice commands,
                         launcher, quick actions, app rules, workplace guard
    prompts/             every instruction Parrot gives an AI model, one file per job
    ai/                  router (failover, hedging, streamed answers), usage and cost
      providers/           one class per kind of AI service, behind one interface
      models/              provider catalog, each account's model list, what each model accepts
      transport/           pooled HTTP session, event streams, error mapping
    voice/
      stt/                 microphone, phrase detection, transcription while you speak, mishearing filters
      tts/                 read-aloud: voice choice, synthesis, playback
      wakeword.py          "Hey Parrot", offline
    vision/              screen capture for questions about what you're looking at
    storage/             everything kept on disk: the database (history), JSON files, safe writes
    platform/            the OS behind one interface: windows/ (Win32, UIA, COM), macos/ (Carbon,
                         Accessibility, AppleScript)
    integrations/        spreadsheets (formula planner and safety), @mentions
```

</details>

More: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · decisions: [`docs/DECISIONS.md`](docs/DECISIONS.md) ·
release checklist: [`docs/CHECKLIST.md`](docs/CHECKLIST.md) · finding a fault:
[`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Website

heyparrot.app is in its own repository, [`parrot-website`](https://github.com/rahmantechspace/parrot-website).
When a feature described on the page changes here, change the page there.

## Credits

Designed and built with ♥ by Rahman, from the first sketch of the parrot to the last line of code.

## License

Apache License 2.0, © 2026 Rahman. Free to use, change and share, including commercially; see `LICENSE`.
The "Hey Parrot" wake-word front end uses openWakeWord feature models (Apache-2.0); see
`src/parrot/assets/wake/NOTICE.txt`. Icon shapes follow the Lucide icon set (ISC); see `NOTICE`.

If you pass Parrot on, changed or not, the license asks you to keep `LICENSE` and `NOTICE` with it, so the
credit travels with the code. The name "Parrot" and the parrot artwork are not part of that grant: please
give a changed version its own name and its own bird.
