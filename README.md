# Parrot — you talk, it types

Voice dictation and assistant for **macOS**, with **Windows** on the way, that works in every app. Press a shortcut (or say
**"Hey Parrot"**), speak naturally, pause — polished text appears where your cursor is, written in the style of
the app you're in. Ask questions, edit selected text by voice, fill spreadsheets, tag colleagues, launch apps.

**Bring any AI:** Google Gemini, OpenAI, xAI Grok, Anthropic Claude, Groq, OpenRouter, Mistral, DeepSeek,
Azure OpenAI, any OpenAI-compatible server, or fully **offline** (Whisper + Ollama / LM Studio).

> Status: 2.0.0 is released for macOS (6 Dec 2026). The Windows app is built from the same code but has not
> run on a real PC yet, so it is not released. See [`docs/STATUS.md`](docs/STATUS.md).

## Highlights

- **Works everywhere** — types into any app with the system's own paste (and Accessibility on macOS), never a
  keyboard hook. Your clipboard is restored afterwards.
- **Fast** — phrases are transcribed while you talk; cleanup races the two best models; short phrases skip
  the AI. About a second for a short phrase; a few seconds when the text needs clean-up or translation, depending
  on your provider.
- **Styles per app** — Email, Messaging, Developer, Notes & Docs, AI prompting… matched by app *and* browser
  tab; all editable. Work apps are kept professional automatically.
- **Any language in, any language out** — mixed speech (Hinglish, Tenglish…) is kept as spoken.
- **Assistant** — "Hey Parrot, summarize this", "what does this error mean?" (optionally looking at your
  window), follow-ups, read-aloud with a natural voice.
- **Quick actions** — select text, click the parrot: Fix grammar · Shorter · Friendlier · Formal · Bullets ·
  Translate · Explain · Summarize.
- **Gets things done** — "open Slack", "search YouTube for…", "email Priya about the launch", "add a meeting
  tomorrow at 3", Excel/Numbers formulas by voice, real @mentions in Teams and Outlook.
- **Learns** — personal dictionary, voice snippets, and it learns from the corrections you make.
- **A living parrot** on your desktop — or, on MacBooks, peeking out of the camera notch.
- **Private by design** — API keys stay on your computer (the OS keychain in signed releases, otherwise a
  file only your account can read); the wake word runs on your computer; the screen is only read when you
  ask and allow it.

## Install (users)

Download the latest release:
- **macOS**: `Parrot-<version>.dmg` → drag Parrot to Applications. Needs macOS 13 or later on a Mac with
  Apple silicon (M1 or newer). On first run Parrot asks for Microphone and Accessibility (to type for you).
- **Windows**: not released yet. It comes once the installer has been tried on real PCs (Windows 10 version
  1809 or later, or Windows 11; 64-bit).

The first-run guide helps you pick an AI provider and paste a key (or choose offline).

Something not working, or a question? In the app, **About → Report a problem**; here, an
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
