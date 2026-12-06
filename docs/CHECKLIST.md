# Release checklist

What has to be true before Parrot is public and people depend on it. Tick a box only after seeing it work;
"the tests pass" is not the same as "seen working". Each open item says how to check it.

_Last reviewed: 6 Dec 2026 (2.0.0 for macOS: what is done and what is still open, section 8)._

## Progress

Newest first. One line per finished piece of work, with its commit; what is still open is in the sections below.

| Date | Done | Commit |
|---|---|---|
| 6 Dec | `protect-main` applied; both test jobs green on `main`; the one secret-scanning alert (a made-up test key) closed | `ac87415` |
| 6 Dec | heyparrot.app shows the whole website; the download from it is the notarised DMG | `parrot-website` `0a7ba63` |
| 6 Dec | Update check against the real release: 2.0.0 says "latest", an older version is offered 2.0.0 | (release) |
| 6 Dec | `v2.0.0` tagged and published with `Parrot-2.0.0.dmg`; the download has the same SHA-256 as the build | `fc8ac5b` |
| 6 Dec | Repository public; secret scanning, push protection, private vulnerability reporting and CodeQL on; CI on pull requests and on `main` | `fc8ac5b` |
| 6 Dec | Forms for a problem and an idea (`.github/ISSUE_TEMPLATE/`) | `fc8ac5b` |
| 6 Dec | Decided: 2.0.0 is released for macOS only, Windows follows (`DECISIONS.md`) | (this commit) |
| 6 Dec | Notarised DMG installed into `/Applications` as a download, accepted by Gatekeeper, walked through by Rahman | (build of 5 Dec) |
| 5 Dec | macOS build signed with the Developer ID, notarised and stapled: `Parrot-2.0.0.dmg` | `efbd4a9` |
| 26 Nov | macOS app built from the final code and started: clean start, shortcuts registered, history database created | (build) |
| 26 Nov | `mypy` clean on the AI layer, the pure logic, logs and history | `e8e2df8` |
| 26 Nov | `PARROT_DEBUG` self-tests moved from `app.py` to `debug.py` | `286eae3` |
| 26 Nov | Controller split by job: `session`, `dictation`, `commands`, `answers` | `049fb71`, `a3b613d` |
| 26 Nov | No handler swallows a failure silently (test enforces it) | `9252e1d` |
| 26 Nov | Grok writing models updated to xAI's current names | `d76a06c` |
| 26 Nov | Prices for the current OpenAI, Gemini and Grok models, speech included | `d1a7b9f` |
| 26 Nov | Decided: dictation stays as it is (no extra AI cost for users); OpenAI read-aloud may end on 6 Jan 2027 | `900b015` |
| 26 Nov | Logs: session number on every line, one `session ended` line per dictation; `TROUBLESHOOTING.md` | `0ef1d1a` |
| 26 Nov | History in a SQLite database, old entries deleted automatically (Privacy → Keep history for) | `db3f3d3` |
| 26 Nov | Code moved into `frontend/` and `backend/` (`ai`, `voice/stt`, `voice/tts`, `vision`), imports absolute | `bb4084e` |
| 26 Nov | Streamed answers, Grok speech, Gemini / OpenAI / Grok first, private logs, this checklist | `0de1c83` |

## Work list

Agreed on 26 Nov 2026 and done in this order. 1 to 8 and 13 are finished; 9 to 12 need Rahman. Dictation speed stays as it is: typing while you speak would
mean one clean-up request per phrase, and Parrot must not push its users' AI costs up.

| # | Task | State |
|---|---|---|
| 1 | OpenAI voices stop on 6 Jan 2027: no silent switch to the system voice; Parrot says which voice model has the problem. 2 Dec: OpenAI now reads aloud with its Realtime voice, the old models are no longer used (section 4) | done |
| 2 | Prices for the new models, so the Usage page and the budget alert are right | done `d1a7b9f` |
| 3 | Delete the old log files on the development Mac (they hold dictated text) | done |
| 4 | The places that catch every exception and say nothing: log, or say why silence is right | done |
| 5 | Split `backend/core/controller.py` by job | done `049fb71`, `a3b613d` |
| 6 | Move the `PARROT_DEBUG` self-test commands out of `app.py` | done |
| 7 | A type checker on `backend/ai/` and `backend/core/` | done (controller files left out, see section 7) |
| 8 | Record the macOS build and start check after the restructure | done |
| 9 | Streamed answers seen live on one real question | done 27 Nov: first words after 1.1 s, the card seen on screen |
| 10 | Installer tried on a real Windows PC | waits for Rahman |
| 11 | GitHub: two-factor sign-in on, signing key added | waits for Rahman |
| 12 | Merge `restructure` into `main` | waits for Rahman |
| 13 | Grok's writing models: the default names were no longer on xAI's model page (found while doing 2) | done |
| 14 | Another connected cloud voice may step in for a failing one; a short notice says "Voice is now via …" | done `f6caa24` |
| 15 | Live check of the whole pipeline on Gemini, then OpenAI, in English, Hindi, Telugu and mixed speech | done, three faults found and fixed (below) |

### Live check, 26 Nov 2026

The real controller and router, real requests, audio made with the Mac's own voices, typing and screen replaced
by test stand-ins. 18 checks per provider: speech in (four languages), dictation, editing a selection, questions
and a follow-up, a question about a picture, a quick action, voice out (three languages); plus one long answer
and one read-aloud through the speakers. All passed on both providers. About 90 requests, about 3 US cents.

| Measured (one run each, so only a rough guide) | Gemini | OpenAI |
|---|---|---|
| One phrase of 3 to 6 s to text | 1.4 to 4.4 s | 0.7 to 1.4 s |
| Clean-up of a dictation | 1.6 to 8 s | 1.6 to 2.6 s |
| Short English phrase, pause to text (no clean-up needed) | n/a | 0.75 s |
| Question, first words on the card | 0.8 to 1.0 s | 1.1 s |
| Long answer (140 words) | 8 pieces, arrived in one burst | 179 pieces, first after 1.1 s, done at 3.4 s |
| Voice, one sentence | 2.4 to 3.2 s | 1.1 to 1.5 s |

Gemini was under load that day: `gemini-flash-latest` answered "busy (503)" every time and small requests took
seconds. The times are Google's, measured at the HTTP request; Parrot adds a few milliseconds.

Faults found and fixed:

- [x] A second model that hung was waited for: an edit took 33 s (first Gemini model "busy" after 4 s, the
      second silent for 25 s). Now every step of the fail-over is overtaken when it says nothing; the same
      case took 2.8 s afterwards.
- [x] "Write my text in: English" was obeyed by one provider and ignored by the other, because the prompt said
      both "translate" and "do not translate" for Hindi, Telugu and Tamil. A chosen language now always wins.
- [x] A short phrase in another language skipped the AI and so was never translated.

Still open from this check:

- [x] Seen in the real app (27 Nov, the built app, TextEdit): two dictations cleaned up and typed through
      Accessibility (fillers gone, "Friday, no wait, Thursday" resolved, Hinglish translated as set); a question
      answered on the card (first words 1.1 s, whole answer 2.5 s) and read aloud; seeds and a bug taken.
- [x] Found there and fixed: with a second display arranged above the laptop, the answer card opened on that
      display while the parrot was at its notch nest. It now hangs under the notch.
- [ ] Still not exercised: the microphone itself (the tests feed a transcript or recorded audio), and the
      parrot peeking from the notch can show on the bottom edge of a display arranged above.
- [x] Grok, five tiny requests (a tenth of a cent): the model list holds every default name Parrot uses
      (`grok-4.20-0309-non-reasoning`, `grok-4.3`, `grok-voice-transcribe-2.0`, `grok-tts`); clean-up 1.4 s,
      a one-line answer 4.0 s on `grok-4.3`, a 4.5 s Hinglish phrase to text 0.7 s, one spoken sentence 0.7 s.
- [ ] Grok: the full 18 checks were not run (small budget on that key), and `grok-4.3` was slow for a
      one-line answer; `grok-4-fast-non-reasoning`, last in the suggestions, is no longer in xAI's list.
- [x] A long phrase was cut at the first 30 ms dip after six seconds, which can be inside a word. It is now
      cut only at a gap of 90 ms or more (27 Nov).
- [ ] A short last word after such a cut is still its own phrase and can be misheard without the words before
      it (the synthetic Telugu sample has a real gap there). The clean-up repaired it in the test.
- [x] `dev/Parrot Dev.app` rebuilt (27 Nov). It needs Microphone and Accessibility granted once; until then
      the built app in `dist/` (which has them) is used for live checks.

## 1. Before every commit

- [ ] `.venv/bin/python -m pytest` (or plain `pytest`) passes (1,093 tests, about 40 s, no network, nothing typed or
      spoken for real)
- [ ] `.venv/bin/ruff check` reports nothing (whole tree: `src`, `tests`, `scripts`)
- [ ] `.venv/bin/mypy` reports nothing
- [ ] A behaviour change was also seen live in `dev/Parrot Dev.app` (see `STATUS.md`, "Live testing")
- [ ] `STATUS.md` and `CHANGELOG.md` say what changed; a new rule of the project goes into `DECISIONS.md`
- [ ] No employer, client or private path anywhere in the tree

## 2. AI pipeline

How a request travels: `controller` → `backend/ai/router.py` (which provider and model, failover, benching) →
one provider class (`openai_compat`, `xai`, `gemini`, `anthropic_provider`, `local_whisper`) → `backend/ai/transport/http.py`.

- [x] One interface for every provider (`backend/ai/providers/base.py`): `chat`, `chat_stream`, `transcribe`, `speak`, `list_models`
- [x] Gemini, OpenAI and Grok are offered first: one key each covers speech in, writing, screen questions and
      speech out (`catalog.ORDER`, onboarding, the AI providers page)
- [x] A failing model is skipped and the next one answers; a retired model is tried once and never again
- [x] Optional request settings a model rejects are dropped and remembered (`backend/ai/models/adapt.py`), with no test requests
- [x] Answers are streamed: the card shows the first words while the rest is written (all three provider kinds)
- [x] OpenAI defaults moved off the models being switched off (see section 6)
- [x] **Streamed answers seen live** on OpenAI (179 pieces, first words 1.1 s) and on Gemini (8 pieces in one
      burst) through the real pipeline, and on the card in the real app on OpenAI (26 and 27 Nov).
- [ ] **Grok speech seen live** (`backend/ai/providers/xai.py`: `/v1/stt`, `/v1/tts`). Check: connect an xAI key, set it as the
      default provider, dictate one sentence and have one answer read aloud. Built from xAI's documentation;
      no xAI key on the development Mac.
- [ ] **OpenAI `gpt-6-luna` clean-up speed**. Parrot asks it to think at `low`. Check the `polish=` time in
      `dictation done` lines; if it is over about 700 ms, try `none` in `openai_compat._effort`.
- [ ] Claude clean-up on `claude-haiku-4-5` seen live (no Anthropic key on the development Mac)
- [x] Prices in `backend/ai/usage.py` for the current OpenAI, Gemini and Grok models, speech included, from the
      providers' pricing pages (26 Nov). A test fails if a default model has no price. Gemini voices are
      billed per audio token, so their per-character figure is an approximation.
- [ ] **Grok writing models seen live** (`grok-4.20-0309-non-reasoning` for clean-up, `grok-4.3` for answers
      and screen questions). Names taken from xAI's model page; which of them accept images is not stated there.

## 3. Voice in (microphone to text)

`backend/voice/stt/audio.py` records 16 kHz mono in 50 ms blocks → `backend/voice/stt/pipeline.py` cuts phrases at 360 ms pauses and
sends each to speech-to-text while you are still talking → on release only the last phrase is still in flight.

- [x] Phrases are transcribed in parallel while the user speaks; text is assembled in spoken order
- [x] Background voices and noise are dropped before they cost a request
- [x] Clean-up starts during the closing pause (hands-free), so it is often finished at release
- [x] Connection is opened ahead of the first request (`router.warm`)
- [ ] **Measured today (OpenAI, 6 Oct):** text lands 1.0 to 2.5 s after you stop. About 0.9 s of that is
      one speech-to-text request per phrase, about 1 s is clean-up. Request-and-answer speech-to-text cannot
      go lower.
- [ ] **Live transcription sessions** (the real step to "instant"): keep one socket open and stream the
      microphone, so words come back while you speak and nothing is left to wait for at release.
      OpenAI `gpt-live-transcribe`, Gemini Live and xAI streaming speech-to-text all work this way. Needs a
      WebSocket dependency, a new `backend/ai/live.py` session interface beside `transcribe`, and live testing that
      costs real requests. Not started; this is the next piece of work.

## 4. Voice out (text to speech)

`backend/voice/tts/speaker.py`: the answer is split into sentences, up to three are synthesised at once, and playback starts
when the first one is ready.

- [x] First sentence is short on purpose so audio starts sooner; the beak follows the real loudness
- [x] A failing cloud voice is never replaced by the system voice: reading stops and a message names the
      voice model with the problem (decided 26 Nov)
- [x] Voices carry over between OpenAI, Gemini and Grok (closest match)
- [ ] **First sound is about 3 s after the answer** on cloud voices: each sentence is one full request, and
      reading starts only when the whole answer has been written. Two fixes, in order of value:
      1. start speaking the first sentence while the rest of the answer is still streaming;
      2. play audio while it downloads instead of after (Gemini streams 24 kHz PCM, xAI has a streaming socket).
- [x] **OpenAI reads aloud with `gpt-realtime-2.1-mini`** (2 Dec), over OpenAI's Realtime socket
      (`backend/ai/providers/openai_realtime.py`): one connection per sentence, 24 kHz PCM. The `/audio/speech`
      models (`gpt-4o-mini-tts`, `tts-1`, `tts-1-hd`, which stop on 6 Jan 2027) are no longer used, offered or
      kept as a saved choice (`catalog.RETIRED`, settings upgrade 9). It is a conversation model told to read
      word for word; the transcript it returns is compared with the text, and a reply instead of a reading is
      asked for once more and never played. Voices: fable, nova and onyx are gone (saved ones become ballad,
      marin, cedar); verse, marin and cedar are new.
      Seen on real requests on 2 Dec: an English question (read, not answered), Hindi, and a sentence with an
      amount, a date and a time; 2.6 to 3.0 s per sentence; a wrong model name gives the usual "doesn't offer"
      message. Not yet heard through the speakers in the built app.
- [ ] The Realtime voice costs about $29 per 1M characters against $12 for `gpt-4o-mini-tts` (one measured
      sentence; `usage.CHAR_PRICES`). Measure a longer answer and correct the figure. `gpt-realtime-2.1` (not
      mini) can be picked from the account's list but has no price here yet.
- [x] When the chosen cloud voice fails and another provider's cloud voice is connected (Gemini, Grok), that
      one reads, and a short notice says so, for example "Voice is now via Google Gemini" (once an hour;
      decided 26 Nov). With one provider only, reading stops with the message above.
- [ ] Later: speech-to-text and read-aloud that run on the computer with small local models, built in
      (today offline speech needs the optional Whisper install; there is no built-in offline cloud-quality voice).

## 5. Logs and privacy

- [x] One line format: time (ms), level, part of Parrot, thread, message (`logs.py`)
- [x] Every module logs under its own name (`ai.router`, `core.pipeline`, ...), enforced by a test
- [x] Nothing the user said, dictated, selected or searched is written to the log: sizes only (`<12 words>`);
      the words appear only when Parrot is started with `PARROT_DEBUG=1`. Enforced by a test.
- [x] "Report a problem" scrubs the home folder and anything shaped like an API key from the log lines it attaches
- [x] API keys live in the OS keychain, never in settings or logs
- [x] Old log files written before 26 Nov 2026 still contain dictated text. On a machine that ran an earlier
      build, delete `logs/parrot.log*` in Parrot's data folder once. (Done on the development Mac, 26 Nov.)
- [x] One recording is one session: its number is on every line it causes, on every thread, and it ends with
      one `session ended: ok` or `session ended: FAILED … why` line
- [x] `TROUBLESHOOTING.md`: where the log is, how to read it, symptom → log line → file
- [x] History is text only, in `history.db` on the user's computer; entries older than the chosen time
      (default 3 months) are deleted automatically; "Clear history" also empties the file itself
- [ ] Timing lines to rely on when judging speed: `segment N (Xs audio) -> NNNms`, `transcript ready NNNms
      after release`, `answer: first words NNNms after release`, `dictation done: total= stt= polish= via=`

## 6. Provider deadlines

Dates from the providers' own deprecation pages, read on 26 Nov 2026. Re-read them before each release.

| When | What stops | What Parrot does |
|---|---|---|
| 11 Dec 2026 | OpenAI `gpt-5`, `gpt-5-mini`, `gpt-5-nano` | Not used since 2 Dec (`catalog.RETIRED`) |
| 6 Jan 2027 | OpenAI `gpt-4o-mini-tts`, `tts-1`, `tts-1-hd` | Not used since 2 Dec: OpenAI reads aloud with `gpt-realtime-2.1-mini` (section 4) |
| 14 Jan 2027 | OpenAI `gpt-4.1`, `gpt-4.1-mini`, `gpt-4o-mini` | Not used since 2 Dec; `gpt-6-luna` / `gpt-5.6-terra` |
| 26 Feb 2027 | OpenAI `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`, `whisper-1` | Not used since 2 Dec; `gpt-transcribe` |

A model on this list is not offered, not used as a fallback and dropped from saved choices from the day it is
added to `catalog.RETIRED`, not from the day it stops (decided 2 Dec).

- [ ] Re-read: OpenAI deprecations, Gemini model list, xAI models, Anthropic model list, and the three pricing pages (`backend/ai/usage.py`)
- [ ] 1 Jan 2027: Gemini 3.6 / 3.8 Flash prices double. Already in `usage.PRICE_CHANGES`; check the page still says so.
- [ ] After a provider's date passes, remove its dead names from `catalog.py`

## 7. Code and structure

- [x] `frontend/` (what the user sees) and `backend/` (everything behind it); inside the backend one folder
      per responsibility: `ai/` (`providers/`, `models/`, `transport/`), `voice/` (`stt/`, `tts/`), `vision/`,
      `core/`, `platform/`, `integrations/`. Absolute imports throughout.
- [x] The OS is behind one interface (`backend/platform/base.py`), the AI vendor behind another (`backend/ai/providers/base.py`)
- [x] Lint clean on the whole tree; CI lints with the full rule set
- [x] The controller is split by job: `controller.py` (220 lines: shared state, start and stop), `session.py`
      (a recording), `dictation.py` (transcript to typed text), `commands.py`, `answers.py`. The parts are
      mixed into one `Controller` class, so behaviour and the tests are unchanged.
- [ ] `backend/core/dictation.py` is 550 lines after the shared helpers moved out; learning from corrections
      could still be its own file. `sheets.py` and `frontend/parrot/desktop.py` are about 800 lines each.
- [x] One module per feature (27 Nov): `engine.py`, which held six unrelated things, is split into `cleanup`,
      `dictionary`, `styles`, `voice/stt/hygiene` and the prompts.
- [x] Every instruction to an AI model is in `backend/prompts/`, one file per job (27 Nov)
- [x] Everything on disk goes through `backend/storage/`: one database opener with numbered upgrade steps,
      history on top of it, one safe write shared by settings, usage, the model list and the key file (27 Nov)
- [x] The parrot's drawing and behaviour are in `frontend/parrot/` (27 Nov)
- [x] 25 functions nothing called were removed (27 Nov); found with `vulture`, each checked by hand
- [x] `tests/test_architecture.py` fails when the layers are mixed again (backend to frontend, frontend to a
      provider, a prompt outside `prompts/`, a database opened outside `storage/`)
- [x] Seeds and bugs: the parrot finishes turning before it pecks. Before, a peck that started mid-turn was
      drawn upright, so the seed vanished or the bug was caught with no bend. Seen on the real screen and in
      a test that paints every frame.
- [ ] Usage totals and the model list are still JSON files rewritten whole; move them to tables only if they
      ever grow or need searching.
- [x] Removed (27 Nov): the "last insertion" state, which was written after every dictation and read by
      nothing, and two language helpers only tests called.
- [x] Saving and listing history stay at a few milliseconds with 50,000 entries (tested)
- [x] The `PARROT_DEBUG` self-test commands live in `debug.py`, loaded only when asked for; `app.py` is the Qt
      application alone
- [x] No handler catches every exception and stays silent: each one logs at DEBUG with the traceback, or says
      on the same line why silence is right (hot OS probes, audio threads). Enforced by a test.
- [x] `mypy` runs clean on `backend/ai/`, the pure logic in `backend/core/`, `logs.py` and `backend/storage/`
      (configured in `pyproject.toml`, run in CI)
- [x] The controller is fully type-checked, function bodies included (27 Nov). Its shared state and helpers
      are declared once in `core/state.py`, and the parts build on one another in one direction:
      shared, answers, commands, dictation, session, controller. 362 complaints came down to 18 real ones,
      all fixed.

## 8. Release

- [ ] First run of the installer on a real Windows PC (the Windows backend has only ever run in tests)
- [x] Release build installed on a Mac (6 Dec): the notarised DMG of 5 Dec, marked as downloaded, copied to
      `/Applications`, accepted by Gatekeeper ("Notarized Developer ID"), started and walked through by Rahman.
      It was built on the development Mac, not by the workflow: the workflow has no signing secrets
- [ ] The same on a Mac that has never had Parrot (first-run guide, Microphone and Accessibility prompts), and
      on a clean PC
- [x] macOS signing and notarisation (5 Dec): Developer ID, notarised, stapled
- [ ] Windows signing (SignPath, needs the public repo)
- [ ] GitHub account: two-factor sign-in on, SSH key added as a signing key
- [x] Repository public (6 Dec): `push` (to `main`) and `pull_request` are back in `ci.yml`; secret scanning,
      push protection, CodeQL and private vulnerability reporting are on
- [x] The `protect-main` rule applied (6 Dec, ruleset 24843624; the file and the steps are in
      `.github/rulesets/`): `main` takes a change only through a pull request with both test jobs green.
      Before that the first automatic run failed three tests on Windows, one fault in the app (see
      `CHANGELOG.md`, Unreleased) and two tests that assumed a Mac, and GitHub no longer offered the
      `macos-14` runner. All fixed; both jobs passed on `ac87415`
- [x] History scanned before going public (5 Dec): no real key in any of 1,255 objects on any branch, no
      sensitive file ever committed, commits carry the GitHub no-reply address
- [x] Update check seen working against a real published release (6 Dec, with the app's own code: 2.0.0 is
      "the latest version", 1.9.0 is offered 2.0.0 and its page). Not yet clicked in the app's About page
- [ ] @mentions in Outlook and Teams on macOS, and always-on "Hey Parrot", seen live

## 9. Pre-launch audit, 4 Dec 2026

Every source file was read by an independent reviewer (AI layer, core logic, platform / voice / storage, UI);
the release setup was checked by hand. What was found and fixed is in `CHANGELOG.md`. What is left:

- [x] **Bundle ID decided (5 Dec): `app.heyparrot.desktop`**, from heyparrot.app, which is ours. It was
      `com.parrot.voice`, a domain that is not ours. It must not change after the first public release: that
      would reset every user's macOS permissions.
- [ ] **Intel Macs.** The build is Apple silicon only (the README says so now). A second build on an Intel
      runner would cover them.
- [ ] **Primary buttons in light mode:** white on the parrot green is 3.2:1, under the 4.5:1 usually asked for
      text. Darkening the green changes the brand colour, so it was left for a decision. Captions and status
      pills were fixed (all 4.6:1 or better).
- [x] **Live walk-through on macOS, 4 Dec**, in `dev/Parrot Dev.app` with real OpenAI requests. All passed.
      In TextEdit: dictation with clean-up, "change it" / "make it shorter" in place, new line, scratch that,
      writing by command, "replace X with Y" on the last text, an instruction on a selection, a quick action,
      a question answered on the card, paste last. With the real shortcut and microphone (speech played through
      the speakers): a two-sentence dictation, then a spoken "make it shorter" that rewrote it in place.
      Read-aloud with the OpenAI voice. Always-on "Hey Parrot": woke, took the question, answered and read the
      answer aloud. In Chrome (a web compose box): dictation, "change it", "make it shorter", all in place.
- [ ] **Not in that walk-through:** screen questions (Parrot Dev's Screen Recording permission was not active),
      Mail, Outlook, Word, Slack and Teams (@mentions), Excel, the launchers, and the other languages. "Change
      it" is unverified in those apps. The built app was driven on 6 Dec (section 8).
- [ ] **Windows fixes seen on a real PC:** the clipboard keeping pictures and files
      (`windows/input.py: save_clipboard`), no Ctrl+C in terminals, pasted text kept out of Win+V history, the
      built-in voice reading text that starts with "<". One test runs on Windows CI; none has run on a PC.
- [ ] In VS Code and Visual Studio on Windows, Ctrl+C with nothing selected copies the whole line, which Parrot
      then takes for the selection. Needs UI Automation's text selection instead of Ctrl+C; do it with the
      first real Windows run.
- [ ] After a spreadsheet write through Excel itself (AppleScript / COM) Parrot says "Ctrl+Z undoes it". Check
      in real Excel that it does; such writes can clear Excel's undo history.
- [ ] A model that answered once after a failover is preferred over the built-in default from then on
      (`router._default_model`, when the account's model list is not known). Decide whether the built-in
      default should win while it is not marked retired.
- [ ] Session state (`target`, `field_at_start`) is still read from the controller while an earlier recording
      is being processed; a new recording started in another app in that moment gets the wrong language hint.
      It should travel with the recording.
- [ ] Tidy-up not done: `CaretInfo` and `GUITHREADINFO` are each defined twice in `platform/windows/`;
      `chunk_text` / `split_chunks` are near copies; `speech_text.py` and `audio_codec.py` hold each other's
      subjects; `_process_inner` and `_run_command` are long.
- [ ] Still open from section 8 on 6 Dec: the first run on a Windows PC and Windows signing, a Mac that has
      never had Parrot, the repository public with CI on push, a first published release (the update check
      has nothing to find until then), merging `restructure` into `main`, five Dependabot pull requests from
      October.

