# Troubleshooting

How to find out what failed and where, for whoever maintains Parrot next.

## 1. Open the log

| | |
|---|---|
| In the app | Settings → About → **Open logs** |
| macOS | `~/Library/Application Support/Parrot/logs/parrot.log` |
| Windows | `%APPDATA%\Parrot\logs\parrot.log` |

The file rotates at 2 MB; `parrot.log.1` to `.3` are the older ones.

## 2. Read a line

```
2026-11-26 10:15:02.123 INFO    core.dictation           [process] s17 dictation done: total=968ms stt=253ms
└ when (ms)             └ level └ which file             └ thread  └ session  └ what happened
```

- **Which file:** the module path under `src/parrot/`, without `backend.`. `ai.router` is
  `backend/ai/router.py`; `voice.stt.pipeline` is `backend/voice/stt/pipeline.py`; `frontend.parrot.notch` is
  `frontend/parrot/notch.py`.
- **Session:** one recording and everything done with it. `-` means the line belongs to no recording
  (start-up, settings, the parrot's idle life).
- **Level:** `INFO` is normal life. `WARNING` is something that went wrong and was handled (a fallback, a
  retry, a skipped model). `ERROR` and `CRITICAL` come with a traceback and are bugs.

## 3. Follow one dictation

Every session ends with exactly one of these:

```
… s17 session ended: ok after 968ms
… s19 session ended: FAILED after 4120ms: AI error from openai:gpt-6-luna (OpenAI is busy (503). Trying again…)
```

So, to find what failed and why:

```bash
grep "session ended: FAILED" parrot.log        # which sessions failed, and the reason
grep " s19 " parrot.log                        # everything session 19 did, in order, across all threads
grep -E " (WARNING|ERROR|CRITICAL) " parrot.log
```

A healthy dictation reads like this (times and level left out):

```
core.session           [MainThread] -   shortcut dictate pressed
voice.stt.pipeline     [stt_0]      s17 segment 0 (2.4s audio) -> 851ms: <6 words>
core.session           [watchdog]   s17 session 17: user paused, finishing
core.dictation         [process]    s17 transcript ready 253ms after release (2 phrases): <14 words>
platform.macos.input   [process]    s17 paste: hands_off=True posted=True caret (47, 215)->(52, 215) confirmed=True chars=77
core.dictation         [process]    s17 dictation done: total=968ms stt=253ms polish=412ms via=openai:gpt-6-luna words=14
core.dictation         [process]    s17 session ended: ok after 968ms
```

## 4. Symptom → where to look

| Symptom | Look for in the log | Then open |
|---|---|---|
| Shortcut does nothing | `shortcut … pressed` missing; `hotkey … not registered` | `backend/platform/*/hotkeys.py` |
| "Didn't catch that" | `segment N skipped: …`, `dropped as invented` | `backend/voice/stt/pipeline.py` (thresholds in `VadConfig`) |
| Listening never stops, or stops too soon | `user paused, finishing`; setting `autostop_pause` | `_watchdog` in `backend/core/session.py` |
| A command did the wrong thing | `command … -> …` (how it was understood), `voice command …`, `launcher …`, `quick action …` | `backend/core/commands.py`, `backend/core/assistant.py` |
| Text is slow to appear | `dictation done: total= stt= polish=`: which number is big? | `stt`: speech-to-text route; `polish`: clean-up route (section 5) |
| Text never appears, no error | `paste: … posted= confirmed=`; `voice command … not pressed` | `backend/platform/*/input.py`; permissions on the Privacy page |
| Wrong language or script | `re-transcribing the whole clip`; `segment N … -> ` | `backend/core/lang.py`, `_stt_hint` in `backend/core/dictation.py` |
| An error bubble about the AI | `session ended: FAILED`, `benched provider:model: …` | `backend/ai/router.py`, `backend/ai/transport/http.py` (`raise_for`) |
| A different provider answered | `fallback: X could not do JOB (…); Y did it` | Settings → AI providers; `AIRouter.chain` |
| Answer card slow | `answer: first words NNNms after release`, `answer shown NNNms` | `backend/core/answers.py`, `backend/ai/providers/*` (`chat_stream`) |
| "Couldn't read this aloud", "Voice is now via …", or no voice | `voice: cloud voice failed (…); not reading aloud`, `fallback: … could not do tts (…); … did it`, `read aloud: route, voice, N characters in X s` | `backend/voice/tts/speaker.py` (`_choose`, `_audio`) |
| A model setting is rejected | `provider:model doesn't take X; left out from now on` | `backend/ai/models/adapt.py`; remembered in `models.json` |
| "Hey Parrot" not heard | `wake word unavailable: …` | `backend/voice/wakeword.py` |
| Excel or @mention did the wrong thing | `sheet: …`, `mentions: …` | `backend/integrations/`, `backend/platform/*/automation.py` |
| History missing | `history: N entries older than D days deleted` | Privacy → Keep history for; `backend/storage/history.py` |
| Crash | `CRITICAL … uncaught exception` with a traceback | the file in the traceback's last frame |

## 5. Which provider and model did the work?

- `via=openai:gpt-6-luna` on the `dictation done` line is the route that cleaned the text up.
- `benched openai:gpt-6-luna: …` means that route failed and is skipped for a while (10 minutes; an hour when
  the account is out of credit; as long as the provider says for a rate limit).
- `models.json` in the data folder holds what Parrot has learned: each account's model list, `_dead` (retired
  models), `_quirks` (settings a model rejects), `_health` (what last worked per job). Deleting the file is
  safe; Parrot learns it again from real requests.
- Settings → Usage shows requests, failures and time per provider.

## 6. See the actual words (your own machine only)

Normal logs never contain what was said or typed, only sizes (`<12 words>`), because "Report a problem"
attaches the end of the log to a public issue. To debug a wording problem:

```bash
open --env PARROT_DEBUG=1 "dev/Parrot Dev.app"        # macOS, from the repo
```

`PARROT_DEBUG=1` logs the words, adds `DEBUG` lines, prints the log to the terminal and enables the self-test
commands described in `STATUS.md` ("Live testing"). Do not attach a debug log to a public issue.

## 7. Data files

All in the data folder (Privacy → Show data folder):

| File | What | Safe to delete? |
|---|---|---|
| `settings.json` | Settings (a `.bak` is kept) | Yes: back to defaults, onboarding runs again |
| `history.db` | What Parrot typed and answered (text only) | Yes: history is gone |
| `memory.json` | Dictionary and learned corrections | Yes: learning starts over |
| `personas.json` | Writing styles | Yes: defaults return |
| `models.json` | What Parrot learned about providers' models | Yes |
| `usage.json` | Request counts and estimated cost | Yes |
| `logs/` | The log | Yes |

API keys are in the OS keychain (Keychain Access on macOS, Credential Manager on Windows). Only when the
keychain refuses them (running from source, or an unsigned build) are they kept in `keys.json` here, readable
by the user alone. Never share that file.
