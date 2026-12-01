# Changelog

## 2.0.0 (in development)

Parrot rebuilt as a vendor-neutral, cross-platform app.

- **Windows and macOS** from one codebase (Qt). On MacBooks the parrot can live in the camera notch.
- **Any AI provider:** Google Gemini, OpenAI, xAI Grok, Anthropic Claude, Groq, OpenRouter, Mistral, DeepSeek,
  Azure OpenAI, Ollama, LM Studio, any OpenAI-compatible server, and offline Whisper. Keys live in the OS keychain.
  Automatic failover between providers and models.
- **New parrot:** a fully animated vector character (eyes follow you, beak talks, real wingbeats). The original
  illustrated parrot stays available as "Classic".
- **New:** one-click quick actions on selected text, voice launcher (apps, sites, searches, emails, calendar
  events), context-aware replies, learning from your corrections, transcription of dropped audio/video files.
- Redesigned main window and first-run guide; light and dark mode; email sign-off is a setting.
- Also: streaming dictation, per-app writing styles, workplace tone guard, spreadsheets by voice,
  @mentions in Teams and Outlook, "Hey Parrot", read-aloud, voice commands, 13 tuned languages.
- **Answers appear as they are written:** the answer card fills in word by word instead of waiting for the whole
  answer.
- **Gemini, OpenAI and Grok first:** the three providers that do speech in, writing and speech out with one key
  lead the provider lists. Grok now also does speech-to-text and read-aloud.
- **History that stays quick:** history is kept in a small database, and entries older than the time you choose
  (Privacy → Keep history for; 3 months by default) are deleted automatically. Only text is kept, never audio.
- **Voice problems are said, not hidden:** if the cloud voice you chose stops working, Parrot tells you which
  voice model has the problem instead of switching to the computer's voice on its own. If another provider's
  voice is connected, that one reads and Parrot says so ("Voice is now via Google Gemini").
- **OpenAI's new voice:** OpenAI switches its older voice models off on 6 January 2027. Parrot already reads
  aloud with OpenAI's current one; nothing to change in Settings. Three voices (fable, nova, onyx) are replaced
  by their closest new ones, and verse, marin and cedar are new.
- **"Write my text in" is always obeyed:** with a language chosen, Hindi, Telugu, Tamil and mixed speech are
  translated too, on every provider, and short phrases as well.
- **No long waits when a provider is busy:** a model that does not answer is overtaken by the next one at every
  step, not only the first.
- **The parrot bends for every seed and bug:** it used to grab one now and then while standing upright, when
  it had to turn round first.
- **Ctrl+Space works as a shortcut on a Mac** unless macOS itself is using it to switch keyboard languages.
- **The answer card stays on your screen:** with a second display above the laptop it used to open there.
- **Long sentences are no longer cut inside a word** when Parrot splits them for transcription.
- **Private logs:** what you say, dictate or select is never written to the log file, only its size.
- **Updates and help:** Parrot checks for a new version at start and once a day; the notification and the About
  page's Download button open the download page. "Report a problem" (About) opens a GitHub issue pre-filled with
  the version, the system and the end of the log, with your home folder and any keys scrubbed; nothing is sent
  unless you press Submit in the browser.
