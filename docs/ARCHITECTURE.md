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
                                  OpenAI · Anthropic · Gemini · Groq · xAI · OpenRouter · Mistral · DeepSeek ·
                                  Azure · custom · Ollama / LM Studio (local) · Whisper (offline)
```

## Packages

| Package | Responsibility |
|---|---|
| `app.py` | Qt app, logging, single instance, tray / menu bar, Bridge (controller → UI, thread-safe) |
| `config.py`, `secrets.py` | Settings & data files (OS data folder), migrations; API keys in the OS keychain |
| `apps.py` | Cross-platform app identity: exe names + bundle ids → one key ("outlook"), categories |
| `core/` | `controller.py` (sessions, routing, insertion), prompts (`engine`), languages (`lang`), voice commands (`actions`), `assistant`, `launcher`, `quick`, `workplace`, `rules`, VAD `pipeline`, `audio`, `files`, `screen`, `richtext` |
| `ai/` | Provider interface, OpenAI-compatible / Anthropic (SDK) / Gemini / local Whisper, `catalog` (providers, defaults, key detection), `router`, `usage`; `catalog.add_spec` + an optional `parrot_ext` package on the path add providers that aren't built in (a company gateway) without touching this repo |
| `platform/` | `base.Platform` interface + `windows/` and `macos/` backends, shortcut parsing |
| `integrations/` | Spreadsheet planner & formula safety, @mention parsing |
| `voice/` | Read-aloud speaker (system / cloud voices), speech text helpers, wake word |
| `ui/` | Theme, icons, widgets, vector parrot `rig`, desktop `parrot`, `notch`, `bubble`, `quickmenu`, `answercard`, `main_window` + `pages/`, `onboarding`, `provider_panel` |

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

`pytest` (724 tests, offscreen, silent, no network): pure logic; the real controller on `tests/fakes.py`
(fake platform, fake AI router, recording UI); every UI surface built and painted in light and dark.
CI runs the suite on macOS and Windows.
