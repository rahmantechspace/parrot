# Decisions log

| Date | Decision | Why |
|---|---|---|
| 4 Oct 2026 | Targets: **Windows and macOS** (Linux later) | Where the users are; Wayland blocks global hotkeys/typing |
| 4 Oct 2026 | **Vendor-neutral AI**: OpenAI-compatible (OpenAI, Groq, xAI Grok, OpenRouter, Mistral, DeepSeek, Ollama, LM Studio, Azure, custom), native Anthropic, native Gemini, offline Whisper | No lock-in to one provider; users bring their own key or run fully offline |
| 4 Oct 2026 | **Refactor/port, not rewrite**: keep the tested pure logic (prompts, languages, voice commands, sheets planner, workplace guard, wake word) | Hundreds of real-use fixes live in that code |
| 4 Oct 2026 | **UI: Qt (PySide6)** | One codebase, true transparent non-activating windows on both OSes, 60fps custom drawing, keeps Python core. Native SwiftUI would be prettier on Mac only (two codebases); web shells are weak at focus-safe floating windows, hotkeys and the notch |
| 4 Oct 2026 | Premium design bar: custom design system, SVG icons (no emoji), native blur materials, system fonts, spring motion, no stock widgets look | User requirement: "premium, no compromise, no bugs" |
| 4 Oct 2026 | **No keyboard hooks on either OS**: Windows RegisterHotKey, macOS Carbon RegisterEventHotKey | Never slows/sees the user's typing; no Input Monitoring permission on Mac |
| 4 Dec 2026 | macOS default shortcut **⌃⇧Space** (command: ⌃⌥⇧Space); settings still on the old defaults are moved | ⌥Space opens ChatGPT's quick window (and other assistants'); ⌃Space and ⌃⌥Space switch input sources |
| 4 Oct 2026 | macOS default shortcut **⌥Space** (Windows keeps Ctrl+Space) | Ctrl+Space switches input sources on macOS |
| 4 Oct 2026 | API keys in the **OS keychain**, entered in onboarding/Settings with auto-detection + live test | Security + great first-run UX |
| 4 Oct 2026 | Apps identified through a **cross-platform registry** (`apps.py`) | Same styles/rules work for `outlook.exe` and `com.microsoft.Outlook` |
| 4 Oct 2026 | Email **sign-off is a setting** (closing + name, default = account's full name) | Was hard-wired to one user |
| 4 Oct 2026 | **Notch mode** on Macs with a camera notch: the parrot peeks out of the notch | User request; geometry from `NSScreen.auxiliaryTopLeft/RightArea` |
| 4 Oct 2026 | Keep Excel automation and Teams/Outlook @mentions on both OSes (macOS via AppleScript / Accessibility) | Core value for office users |
| 4 Oct 2026 | 2.0 adds: quick actions on selection, context-aware replies, auto-learn from edits, voice launcher/app actions, file transcription, clipboard-free typing on Mac | Daily-driver value |
| 26 Nov 2026 | **Gemini, OpenAI and Grok are offered first** | Each covers speech in, writing, screen questions and speech out with one key, and each has a live (socket) voice API to grow into |
| 26 Nov 2026 | **The log never holds the user's words** (sizes only; `PARROT_DEBUG=1` to see them) | The log is attached to public problem reports |
| 26 Nov 2026 | **No test requests, also when verifying new provider code**: built from the documentation, covered by tests, ticked in `CHECKLIST.md` only once seen on a real request | The user pays for every request |
| 26 Nov 2026 | **`frontend/` and `backend/`** at the top of the package; file names unchanged; imports absolute | Anyone opening the repo sees the two halves at once, and where speech-to-text, read-aloud, screen questions and the model lists live |
| 26 Nov 2026 | **Dictation stays request-per-phrase; no typing while speaking, no live sockets for now** | Typing each phrase as it is ready needs one clean-up request per phrase; Parrot must not push its users' AI costs up |
| 26 Nov 2026 | **A failing cloud voice is reported, never replaced by the system voice**: "Couldn't read this aloud" names the voice model | The user chose that voice; a different one speaking with no explanation hides the problem |
| 26 Nov 2026 | **"Write my text in" always wins**: with a language chosen, the keep-as-spoken rule for Hindi, Telugu and Tamil and the no-AI shortcut for short phrases are switched off | The two rules contradicted each other and each model picked its own winner. People who want Hinglish kept choose "Same as spoken" |
| 26 Nov 2026 | **Another connected cloud voice may step in, but never silently**: a short notice, "Voice is now via Google Gemini", names who is speaking now | Reading keeps working for people with two providers, and the problem is still visible. Most people have one provider and see "Couldn't read this aloud" |
| 2 Dec 2026 | **A model with an announced end date is dropped the day its replacement works in Parrot**, not the day it stops. First case: OpenAI's `/audio/speech` voices (end 6 Jan 2027) are gone; OpenAI reads aloud with `gpt-realtime-2.1-mini` over the Realtime socket. Replaces the 26 Nov decision to let OpenAI read-aloud end | Nobody should be on a model that is about to stop. The cost: the Realtime voice is about 2.4 times the price per character of `gpt-4o-mini-tts` (measured on one sentence), and Parrot gains one dependency (`websocket-client`) |
| 6 Oct 2026 | **Extension hook, not a fork**, for company builds: `parrot_ext.register(add_spec)` + `PARROT_EXT_SRC` in the PyInstaller spec | A company-specific provider and its build can live in a separate private repo; this repo stays vendor-neutral and gets every fix once |
| 5 Dec 2026 | **Bundle ID `app.heyparrot.desktop`** (dev build: `.dev` added); phone apps would be `app.heyparrot.ios` and `app.heyparrot.android` | heyparrot.app was bought on 5 Dec and is ours; `com.parrot.voice` named a domain that belongs to someone else. The last part names the product, so each app of the family gets its own. Decided before any public release, because macOS ties permissions to it |
