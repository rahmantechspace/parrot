# Parrot 2.0 — Architecture

## Overview

One Python process, one Qt main thread for all UI, worker threads for everything slow. The controller owns the
flow; the platform layer hides the OS; the AI router hides the vendor.

```
  Shortcuts (no hook)   "Hey Parrot"    Microphone        Parrot / notch / windows
   Win: RegisterHotKey  (offline,       (VAD, phrases      (Qt, never take focus)
   Mac: Carbon hotkeys   numpy model)    stream to STT)            ▲
            \               |               |                       │ Bridge (queued Qt signals)
             └──────────────┴───────┬───────┘                       │
                          ┌─────────▼──────────┐                    │
                          │ Controller          │───────────────────┘
                          │ core/controller.py  │
                          └──┬──────┬───────┬───┘
            ┌────────────────┘      │       └───────────────┐
   ┌────────▼────────┐   ┌──────────▼─────────┐   ┌─────────▼─────────┐
   │ Pure logic       │   │ Platform (per OS)  │   │ AI router          │
   │ prompts, langs,  │   │ type, select,      │   │ jobs → provider:   │
   │ voice commands,  │   │ caret, capture,    │   │ model chains,      │
   │ launcher, sheets │   │ Excel, mentions,   │   │ failover, hedging, │
   │ workplace guard  │   │ voices, permissions│   │ usage & budget     │
   └──────────────────┘   └────────────────────┘   └─────────┬─────────┘
                                                              │ HTTPS (only the request's audio/text/image)
                                  Gemini · OpenAI · xAI Grok · Anthropic · Groq · OpenRouter · Mistral · DeepSeek ·
                                  Azure · custom · Ollama / LM Studio (local) · Whisper (offline)
```

## Packages

Everything lives in `src/parrot/`. Two folders hold almost all of it: `frontend/` is what the user sees,
`backend/` is everything behind it. The frontend never calls a provider, the microphone or the OS; it asks the
controller. The backend never touches a widget; it reports through the `Bridge`.

| Where | Responsibility |
|---|---|
| `app.py` | Qt app, single instance, tray / menu bar, Bridge (controller → UI, thread-safe) |
| `config.py`, `secrets.py` | Settings, their defaults and upgrades from earlier versions; API keys in the OS keychain |
| `debug.py` | Developer self-tests, reachable only with `PARROT_DEBUG=1` |
| `logs.py` | The log file: one line format, a logger per module, a session number on every line, the user's words kept out (`said`) |
| `apps.py` | Cross-platform app identity: exe names + bundle ids → one key ("outlook"), categories |
| `frontend/` | Theme, icons, widgets, `bubble`, `quickmenu`, `answercard`, `main_window` + `pages/`, `onboarding`, `provider_panel` |
| `frontend/parrot/` | The parrot: `rig` (vector drawing), `bird` (poses and behaviour), `life` (nest, seeds, bugs), `desktop` (the floating parrot), `notch` (the MacBook notch), `effects`, `nest`, `critter`, `liveparrot` |
| `backend/core/` | The controller, in six files that build on one another in one direction: `state.py` (the shared state, typed once, and the helpers every part uses), `answers.py` (questions, the card, read-aloud), `commands.py` (instructions), `dictation.py` (transcript, routing, clean-up, typing), `session.py` (a recording from shortcut to hand-over), `controller.py` (start, stop, shortcuts). Beside it one module per feature: `cleanup` (tidying text without the AI), `dictionary` (replacements, snippets, learning), `styles`, `lang`, `actions` (voice commands), `assistant`, `launcher`, `quick`, `workplace`, `rules`, `files`, `richtext`, `support` |
| `backend/prompts/` | Every instruction given to an AI model: `dictation`, `commands`, `answers`, `launcher`, `sheets`, `workplace`, `speech`, `shared` |
| `backend/storage/` | Everything on disk: `database` (SQLite, numbered upgrade steps), `history` (what Parrot typed and answered), `json_store` and `files` (JSON files, replaced safely) |
| `backend/ai/` | `router` (which provider and model, failover, streamed answers), `usage` |
| `backend/ai/providers/` | The `Provider` interface (`base`) and one class per kind of service: OpenAI-compatible (its voices over the Realtime socket: `openai_realtime`), xAI, Gemini, Anthropic (SDK), local Whisper |
| `backend/ai/models/` | `catalog` (providers, defaults, key detection, extensions), `model_cache` (each account's models, what worked), `adapt` (settings a model rejects) |
| `backend/ai/transport/` | `http` (pooled session, event streams, error mapping), `errors` |
| `backend/voice/stt/` | `audio` (microphone, cues), `pipeline` (phrase detection, transcription while speaking), `hygiene` (text invented over silence or noise) |
| `backend/voice/tts/` | `speaker` (read aloud), `audio_codec`, `speech_text`, `expressive` |
| `backend/voice/wakeword.py` | "Hey Parrot", offline |
| `backend/vision/` | `screen` (prompts for screen questions), `imaging` (encoding the capture) |
| `backend/platform/` | `base.Platform` interface + `windows/` and `macos/` backends, shortcut parsing |
| `backend/integrations/` | Spreadsheet planner and formula safety, @mention parsing |

A company build adds providers without touching this repo: `catalog.add_spec` plus an optional `parrot_ext`
package on the path.

## Rules the tests enforce

`tests/test_architecture.py` fails when a change mixes the layers again:

- the backend never imports the frontend, and only `backend/platform/` uses Qt;
- the frontend asks the controller, never a provider, the transport, the OS-specific code or the microphone;
- an instruction to an AI model is written only in `backend/prompts/`;
- only `backend/storage/` opens the database or swaps a file into place.

## How a request travels

```
 speak ─► Recorder (16 kHz, 50 ms blocks) ─► Segmenter (cuts at 360 ms pauses) ─► router.transcribe, one
          voice/stt/audio.py                 voice/stt/pipeline.py                 request per phrase, in parallel
                                                                                          │
 release ─► last phrase arrives ─► plan (snippet? command? question?) ─► router.chat_hedged (clean-up)
                                                                                          │
                                              text typed at the cursor  ◄─────────────────┘

 question ─► router.chat(on_text=…) ─► provider.chat_stream ─► card fills in as the answer is written
                                                            └► finished answer ─► Speaker: sentences
                                                               synthesised three at a time, played in order
```

- **Router** (`backend/ai/router.py`): builds the chain of `provider:model` routes for a job (the user's pick, then every
  connected provider in order), walks it on failure, benches what fails, and for commands asks a second route
  when the first has said nothing for 8 s.
- **Streaming** (`_LiveText` in the router): attempts report "the answer so far"; only one attempt is shown at a
  time, so a retry or failover replaces the text instead of mixing two answers.
- **What is not streamed yet:** speech-to-text (one request per phrase) and voices (one request per sentence).
  See `CHECKLIST.md`, sections 3 and 4.

## Logging

`logs.setup()` writes `logs/parrot.log` in the data folder (2 MB, three old files kept):

```
2026-11-26 10:15:02.123 INFO    core.dictation           [process] s17 dictation done: total=968ms stt=253ms …
```

Modules use `log = logging.getLogger(__name__)`. Anything the user said or selected goes through `logs.said()`,
which writes its size; `PARROT_DEBUG=1` writes the words and adds DEBUG lines. Work handed to another thread
or pool is wrapped in `logs.carry(...)` so its lines keep the session number. How to use the log to find a
fault: [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md).

## Threading rules

- **UI only on the main thread.** Workers talk to the UI through `Bridge` signals (`QueuedConnection`).
- **AppKit only on the main thread** (macOS): the front app is cached by a main-thread timer; pasteboard calls
  are marshalled with `qtutil.call_on_main`. Accessibility and CoreGraphics calls are thread-safe and used anywhere.
- Shortcut callbacks are handed to one ordered worker; each recording is processed on its own thread under a lock.

## Safety principles

- No keyboard hooks on either OS; Parrot only learns about its own shortcuts.
- Typing waits until the user's hands are off the modifiers; the clipboard is restored unless the user copied
  something new; pastes are verified by watching the caret.
- Work apps never receive profanity or harsh wording (rewritten, or held back).
- @mentions are picked like a click, never with Enter. Unsafe spreadsheet formulas are refused.
- The screen is captured only when asked and allowed, one window, never stored.

## Testing

`pytest` (offscreen, silent, no network): pure logic; the real controller on `tests/fakes.py`
(fake platform, fake AI router, recording UI); every UI surface built and painted in light and dark.
CI runs the suite on macOS and Windows.
