# Parrot 2.0 — Status

_Last updated: 6 Dec 2026_

Parrot 2.0 is a **vendor-neutral, cross-platform** voice dictation app for **Windows and macOS**, with a premium
Qt UI.

## Where we are

**2.0.0 is the first public release, for macOS only (6 Dec 2026).** The Mac app is signed with a Developer ID,
notarised by Apple and was walked through by hand from the installer; 1,093 automated tests pass (4 of them
are skipped on a Mac). Windows is the same code but has never run on a real PC, so it is not released. GitHub
CI runs on every pull request and every push to `main`; release builds are started by hand. What is still open is tracked in [`CHECKLIST.md`](CHECKLIST.md).

**Latest (5 and 6 Dec), on the `restructure` branch:**
- **Release build:** `dist/Parrot-2.0.0.dmg`, built on 5 Dec from the final code, signed, notarised and
  stapled. On 6 Dec it was marked as downloaded, installed into `/Applications` from the DMG, accepted by
  Gatekeeper and walked through by Rahman. That Mac already had Parrot's settings, keys and permissions, so
  the first-run guide and the permission prompts were not part of it.
- **The app's ID is `app.heyparrot.desktop`**, from heyparrot.app, which is ours.
- **Instructions are read for what they mean**, the parrot's menu has a close button, faster default models
  for OpenAI and Grok, every Indian language in English letters with every provider, and a microphone that
  does not stop no longer freezes Parrot. Details in `CHANGELOG.md`.
- **The website** has its own repository, `parrot-website`. It says Mac now and Windows next.

**4 Dec, on the `restructure` branch:** a pre-launch audit of the whole tree (every source file read
by an independent reviewer, the release setup checked by hand) and its fixes. About 60 findings; the ones that
would have reached users on day one are fixed and each has a test: dictation losing or misreading ordinary
sentences, the first-run dead end, settings pages wiping unsaved edits, three privacy promises that were not
fully kept, the Windows clipboard and terminal problems, and the router's error classification. The full list
is in `CHANGELOG.md` (4 Dec entries) and `CHECKLIST.md`, section 9. The Windows fixes are written against the
documented API and have a test that runs on Windows CI; like the rest of the Windows backend they have not
run on a real PC yet.

**26 Nov, on the `restructure` branch:** a full audit of the AI pipeline, voice in and out,
logs and release setup.
- **Answers are streamed.** The card shows the first words while the rest is written (OpenAI-style servers,
  Gemini and Claude); failover still works mid-request and the card only ever shows one coherent answer.
- **Gemini, OpenAI and Grok come first** everywhere a provider is chosen: each does speech in, writing, screen
  questions and speech out with one key. Grok gained speech-to-text and voices (`backend/ai/providers/xai.py`).
- **OpenAI defaults moved** to `gpt-transcribe`, `gpt-6-luna` and `gpt-5.6-terra`: the previous defaults are
  switched off between 11 Dec 2026 and 26 Feb 2027. OpenAI reasoning models are asked to think briefly.
- **Logs:** new `logs.py`; every line names its module; what the user says is logged as a size, never as text
  (the log can end up in a public problem report).
- **Structure:** the package is now `frontend/` and `backend/`; inside the backend `ai/` (`providers/`,
  `models/`, `transport/`), `voice/` (`stt/`, `tts/`), `vision/`, `core/`, `platform/`, `integrations/`.
- **History** moved from a JSON file to a SQLite database (`backend/storage/history.py`): quick however large it grows, and old
  entries are deleted automatically (default 3 months, changeable on the Privacy page).
- **Controller split by job:** `backend/core/controller.py` (220 lines, shared state) plus `session.py`,
  `dictation.py`, `commands.py` and `answers.py`. Debug self-tests moved to `debug.py`.
- **Checks:** `mypy` runs clean on the AI layer and the pure logic; no handler swallows a failure silently;
  prices for the current OpenAI, Gemini and Grok models are in the Usage page's list.
- **Tracing a problem:** each log line carries its session number; see [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md).
- **Checked against the real services on 26 Nov** (Gemini and OpenAI, four languages; `CHECKLIST.md`, "Live
  check"). Grok: five small requests, all fine. Typing into a real app and the answer card were seen in the built app on 27 Nov. **Not built:** live
  transcription sessions and streamed voices (decided against for now: they would raise users' AI costs). See
  the checklist, sections 3 and 4.

**Latest (6 Oct):** live on macOS: Excel (direct write), instructions on selected text, screen questions in
email/chat answered in the question's language, invented-transcript filter, router stall guard. Still never
done: the Windows installer on a real PC, @mentions in Outlook on Mac (typed as text on 6 Oct), the always-on
wake word.

**5 Oct:** the core features were driven live on macOS and work: dictation with and
without AI clean-up, all 16 voice commands, paste last, all eight quick actions, command mode (edit, write,
answer), "Hey Parrot" phrases, the app / web-search / email launchers, the real shortcut and microphone.
Still to run live: Excel by voice (macOS asks for Automation consent), @mentions
in Teams / Outlook (types into a real conversation), always-on "Hey Parrot" listening. Next: those three, the
first Windows run on a real PC, automatic offline speech fallback (parked), signing.

**AI pipeline (5 Oct):** the same rules for every provider, learned only from real requests (no test requests).
`backend/ai/models/adapt.py` drops an optional setting a model rejects and remembers it; `http.raise_for` has no
provider-specific branches; a provider with no built-in recommendations runs from its own model list; a model
that works is remembered as known-good, a retired one is tried once and never again. Default provider, per-job
provider and model, and per-provider voices are chosen in Settings.

**Measured and not built:** one Gemini request for recognition plus clean-up saved about 0.6 s on a 9 s clip
(1.7 s against 2.3 to 3.2 s) but left a spoken self-correction unresolved in 4 of 7 runs, where the two-step
path resolved it every time. Not shipped: it trades clean-up reliability for speed on one provider.

**Live testing (macOS):** run `dev/Parrot Dev.app` (built by `scripts/make_dev_app.py`; it owns the Microphone and
Accessibility permissions). Start it with `open --env PARROT_DEBUG=1 "dev/Parrot Dev.app"` to enable self-tests
sent over the single-instance socket as JSON: `{"cmd":"diag"}` (state into the log), `{"cmd":"hotkey"}` (Parrot
presses its real shortcut), `{"cmd":"type","text":"..."}` (types into the front app and reads it back),
`{"cmd":"forage","what":"seeds"|"bug"}`, `{"cmd":"dictate","app":"textedit","text":"...","mode":"dictate"|"command"}`
(runs a transcript through the real pipeline; refuses unless the named app is in front),
`{"cmd":"quick","id":"fix","app":"textedit"}`, `{"cmd":"paste_last","app":"textedit"}`, `{"cmd":"read"}` (logs the
focused field). Never enabled in normal runs. Tests cannot post real key events (`tests/conftest.py`).

| Phase | What | State |
|---|---|---|
| 1 | Audit of the previous version (16k lines, 33 modules) | ✅ Done |
| 2 | Skeleton, config, platform layers (Windows + macOS), port pure logic | ✅ Done |
| 3 | AI provider layer + controller + new features | ✅ Done |
| 4 | Premium Qt UI: parrot, notch, bubble, card, menu, main window, onboarding | ✅ Done (running live on macOS) |
| 5 | Tests, packaging, CI/CD, live verification | 🔄 Tests ✅ · Mac build ✅ · CI ✅ · live dictation + Windows run next |

## How to run / build

```bash
cd parrot
.venv/bin/python -m parrot              # run from source
.venv/bin/python -m pytest              # 1,093 tests, ~40 s, silent, no network
.venv/bin/python scripts/build.py       # tests -> dist/Parrot.app + dist/Parrot-2.0.0.dmg (on Windows: installer)
```

## Checklist

### Foundation
- [x] Project, git repo (github.com/rahmantechspace/parrot), pyproject with per-OS dependencies
- [x] Config: OS-standard data folder, atomic store, settings v5, migration from earlier versions (verified by tests)
- [x] API keys in the OS keychain, entered in onboarding / Settings with provider auto-detection + live test
- [x] Cross-platform app registry (`apps.py`): Outlook = `outlook.exe` = `com.microsoft.Outlook`

### Windows backend (`backend/platform/windows/`)
- [x] Shortcuts (RegisterHotKey, no hook), text insertion (SendInput, caret-verified, HTML paste), caret (UIA/MSAA),
      window capture, @mentions (UIA), Excel (COM), voices (SAPI), mic-in-use, autostart, open apps, window text
- [ ] First run on a real Windows machine (CI runs the tests; the UI needs a manual check on a PC)
- [ ] `display_asleep()` + session lock on Windows (base class returns False): register for
      `GUID_CONSOLE_DISPLAY_STATE` power notifications and `WTS_SESSION_LOCK` via a Qt native event filter,
      so the parrot doesn't forage on a dark or locked screen (invisible today, so harmless; do it during the
      first live Windows run, together with checking the bug window and perch nest layer over the taskbar)

### macOS backend (`backend/platform/macos/`): new
- [x] Shortcuts (Carbon, no hook, no Input Monitoring), Accessibility (selection, caret, titles, Electron), typing
      (AX direct → pasteboard + ⌘V, full pasteboard restore), capture, @mentions (AX, beta), Excel (AppleScript),
      voices (`say`), permissions with deep links, notch geometry, floating windows on all Spaces, open apps
- [x] Thread safety: AppKit (NSWorkspace / NSPasteboard / NSScreen) only on the main thread (found by tests)
- [x] First live run: main window, onboarding, menu bar, notch island; built `Parrot.app` launches cleanly
- [x] Live dictation with a real key: shortcut -> speech -> typed text, verified in TextEdit, Chrome and Terminal
- [x] Keys pressed like a real keyboard (no stuck Cmd after a paste); a space is added after existing text

### AI (`backend/ai/`)
- [x] OpenAI-compatible (OpenAI, Groq, xAI Grok, OpenRouter, Mistral, DeepSeek, Ollama, LM Studio, Azure, custom),
      Anthropic (official SDK), Gemini (incl. speech-to-text), offline Whisper (optional)
- [x] Router: per-job chains, benching failing models, offline fallback, hedged clean-up; usage & budget
- [x] Router: an overloaded model (502/503/504/529) is not retried, the next route answers; commands and screen
      questions have a stall guard (8 s without an answer: the next route is asked too, first good answer wins,
      the slow one rests 2 min; same provider when the user picked one)
- [x] 6 Oct live fixes: Excel writes go through Excel itself (AppleScript / COM; pasting over the selection
      wiped a sheet when the selection moved while the model worked); an instruction about selected text
      ("can you create action items here?", "make it formal") is a command without the wake phrase
- [x] Usage page: tokens in/out, requests, share and cost per provider (most used on top) and per model;
      `usage.register_prices` lets a provider supply live prices ahead of the built-in table
- [x] Extensions: a `parrot_ext` package on the path registers extra providers (`catalog.add_spec`, any new
      `kind` with its own builder); `PARROT_EXT_SRC` bundles it in builds. A company-specific provider can live in its own
      private repo; nothing vendor-specific here. `config.HOMEPAGE` / `config.UPDATE_FEED` are the
      only places this repo's address appears in code; a company build points them elsewhere or off
- [x] Updates: `backend/core/support.py` reads the GitHub release feed at start and daily; tray notification and About's
      Download button open the release page; "Report a problem" opens a pre-filled issue (home folder and keys
      scrubbed from the log tail). Both need the repo public: a private repo's feed answers 404, which the app
      treats as "nothing to report". No in-app installer yet.
- [ ] Offline speech: one-click model download + bundle faster-whisper in builds

### Core
- [x] Controller: sessions, routing, polish, workplace guard, mentions, sheets, answers, screen, offline recovery
- [x] New: quick actions, voice launcher (apps/sites/search/email/calendar), context-aware replies, auto-learn,
      file transcription
- [x] No em/en dashes in Parrot's text: prompts + output clean-up; none in the UI copy (enforced by a test)

### UI (`frontend/`)
- [x] Design system (light/dark), icon set, components
- [x] **New vector parrot** (eyes follow you, beak talks, wingbeats, sleeps, ^_^), "Classic" option kept
- [x] Desktop parrot, status bubble, quick menu, answer card, notch island (verified live inside the notch)
- [x] Main window (11 pages), onboarding (6 steps), tray / menu bar, single instance
- [x] Realistic parrot art (11 poses incl. pecking), app icon from it
- [x] The parrot's life: notch nest (lands on a nest that slides in), notch peeks with preening, seed eating and
      bug hunts when you're away, perch nest on Windows / notch-less Macs; every one has a switch in Settings

### Ship
- [x] 1,093 tests (logic, controller on fakes, UI offscreen in light + dark)
- [x] PyInstaller builds: `Parrot.app` (147 MB) + `.dmg` (74 MB) verified locally; Windows installer (Inno Setup)
- [x] GitHub Actions: CI on macOS + Windows for every pull request and push to `main` (since 6 Dec, when the
      repository became public); release builds are started by hand
- [x] macOS code signing and notarisation (5 Dec): Developer ID, notarised and stapled DMG, built on the
      development Mac. The release workflow has no signing secrets, so the DMG is uploaded by hand
- [ ] Windows code signing (SignPath, needs the public repository)
- [x] For development builds: a local "Parrot Developer" certificate (`scripts/macos_signing_cert.sh`) gives builds one stable
      identity, so macOS keeps Accessibility / Screen Recording / Microphone across rebuilds (ad-hoc signing lost
      them on every build: toggles showed on, app said denied)

## Known risks / open items
- **OpenAI's voice changed on 2 Dec** (OpenAI retires `gpt-4o-mini-tts` and `tts-1` on 6 Jan 2027): Parrot
  reads aloud with `gpt-realtime-2.1-mini` over OpenAI's Realtime socket and no longer uses the old models.
  Seen on real requests, not yet heard in the built app. It costs about 2.4 times as much per character
  (one measured sentence), and three voices (fable, nova, onyx) became their closest new ones.
- macOS @mentions depend on how Teams/Outlook expose their people picker to Accessibility: **beta** until tested.
- The Windows installer is not signed: Windows SmartScreen would warn on first launch.
- Windows has never been run on a real PC, only on CI: the Windows backend is untested on real hardware. This
  is why 2.0.0 is released for macOS only.
- No Mac without Parrot on it has run the installer yet: the first-run guide and the permission prompts were
  last seen in the dev app, not in the notarised build.
- Fixed 5 Oct but not yet seen live: the email draft opening on top when Mail was closed; the Privacy page
  noticing Screen Recording without a restart; Claude clean-up on `claude-haiku-4-5` (no Anthropic key here).
- Undecided: the single-request recognition + clean-up as an off-by-default switch, or dropped (recommended).
- macOS asks for permissions per app: when running from source, permissions go to Terminal; the built app asks
  for itself.
