# Changelog

## Unreleased

- **Windows: a damaged history file no longer stops Parrot from starting.** The file is put aside as
  `history.db.broken`, but the failed attempt to open it had left it open, and Windows does not move an open
  file. Found by the first automatic test run on Windows, 6 Dec. macOS was not affected.

## 2.0.0 (6 Dec 2026)

Parrot rebuilt as a vendor-neutral, cross-platform app. Released for macOS (Apple silicon, macOS 13 or
later), signed and notarised. Windows follows once the installer has been tried on real PCs.

- **Windows and macOS** from one codebase (Qt); this release is the macOS app. On MacBooks the parrot can live
  in the camera notch.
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
- **"Change it" works on what was just typed:** right after a dictation, say "change it to Friday", "make it
  shorter" or "try again" and Parrot rewrites the text it just typed, in place, with nothing selected. After
  "Hey Parrot" any edit that points at the text works ("replace Tuesday with Friday"). If the cursor has moved
  or the app does not let Parrot select the text, the words are typed as before. Switch: Voice & sounds →
  Change what I just dictated. English instructions only for now.
- **Parrot no longer "learns a correction" from its own rewrite:** after it changed text it had typed (a
  rewrite, "change it", "scratch that"), the check that learns from your edits took Parrot's change for
  yours. Found in the live walk-through on 4 Dec.
- **The parrot's menu has a close button**, and a click anywhere else closes it reliably. That click was
  looked for every 60 ms, so a quick click or a trackpad tap, over in less time, was missed and the menu
  stayed open until the parrot was clicked again. Clicks are now counted, however short.
- **Instructions are read for what they mean, not only matched against fixed phrases:** "Open YouTube, search
  for Tata EV cars", "YouTube. Tata EV cars.", "play lo-fi on YouTube", "opening mail" and "Open Outlook and
  send an email to Priya saying we are ready" now do the thing. On 5 Dec they were typed into the page or
  answered with a link, because only exact wordings started an action. When the fixed phrases and the rules
  cannot tell, the quick model is asked once (about 0.6 to 0.9 s; the old one-word question took 2 to 4 s)
  and may only choose among what Parrot already does; each choice is checked again before anything happens,
  nothing is launched over selected text, and after 5 s without an answer Parrot carries on as before.
  A pause in the middle ("Search YouTube for. Sourdough.") no longer ends up in the search, an email draft
  opens in the mail app that was named, and an app that cannot be found is reported instead of typed.
- **The app's ID is `app.heyparrot.desktop`** (was `com.parrot.voice`, a domain that is not ours). Anyone who
  ran an earlier build grants Microphone and Accessibility once more; settings, history and keys are kept.
- **Faster default models, measured on 5 Dec with Parrot's own prompts:** OpenAI clean-up moves from
  `gpt-6-luna` (1.5 s) to `gpt-5.4-mini` (0.9 s), with the same text from both. Grok instructions move from
  `grok-4.3` (11 to 15 s for "rewrite this email with action items") to `grok-4.20-0309-non-reasoning`
  (1.0 s). A model chosen by hand in Settings is not changed. The quicker OpenAI model costs more per
  token ($0.75 in and $4.50 out per million, against $0.10 and $0.50): about 7 cents instead of 1 cent per
  100 dictations.
- **The log names the speech-to-text model** for every recognition ("recognised by openai:gpt-transcribe"),
  as it already did for clean-up and commands, and says in which app a mention was or was not tagged.
- **No second recognition when it cannot help:** speech that came back in an Indian script was recognised a
  second time to get English letters. OpenAI's recogniser returns the same script again (11 of 11 on 5 Dec,
  1 to 3.5 s lost each time), and the clean-up writes the English letters anyway. After two such tries a
  one-phrase dictation is no longer sent twice; speech in several phrases still is, because recognising
  it as one clip mends words cut at the pauses.
- **A microphone that does not stop no longer freezes Parrot:** stopping the recording waited for the audio
  device, and on 5 Dec the device never answered: nothing was typed and every further shortcut press was
  queued behind it until Parrot was restarted. A session now waits 0.7 s at most and goes on with what was
  recorded.
- **Every Indian language comes out in English letters, with every provider:** the rule knew only Hindi,
  Telugu and Tamil. Kannada, Gujarati, Marathi, Malayalam, Punjabi, Bengali and Odia speech was typed in its
  own script whenever the recogniser wrote it that way (OpenAI did, Gemini did not, so the same sentence
  looked different per provider). The rule now looks at the text itself. Checked on 5 Dec with the real
  OpenAI and Gemini models. "Native script" on the Writing styles page still switches it off.
  Two more things from the same check: the instruction no longer quotes whole example sentences (one model
  typed the quoted Telugu sentence for a Malayalam one with the same meaning), and when a model still
  answers in the script, Parrot asks once more for Latin letters before typing.
- **A damaged history file no longer stops Parrot from starting:** it is put aside as `history.db.broken`
  and a new history begins. A dictation whose history entry cannot be saved (full disk) is still typed and
  no longer reported as a failure.
- **Rewrites keep what the text says:** an instruction on selected text, or on what Parrot just typed
  ("rewrite with action points", "make it formal"), now tells every model to keep each fact, name, number,
  date, request and decision unless you ask to shorten or remove. What the model is told about an app (your
  rules, the work-app tone, the email layout) is built in one place for dictation and commands.
- **Translation is named as translation:** "Write my text in" on the General page is now "Translate what I
  dictate", and its first choice is "Don't translate". The old name was read as "in English letters", and
  with English chosen every Hindi or Tamil dictation came out translated. The Translate button's language
  says that it never changes dictation.
- **Point at the notch and the parrot comes out:** rest the pointer on the camera notch and the parrot steps
  out beside it; click it for its menu, double-click to dictate. It goes back in when the pointer leaves.
  Pointing below or beside the notch does nothing. Switch: General → Come out when I point at the notch.
- **The desktop nest has its switch on notch Macs too:** with "Nest in the notch" off, the parrot sits in a
  nest where you put it on the desktop, as on Windows. Switch: General → A nest at its perch.
- **New default shortcut on the Mac:** Control+Shift+Space to dictate, and with Option added for a command.
  Option+Space opened ChatGPT's quick window. A shortcut you chose yourself is kept.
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
- **What you say is what gets typed** (4 Dec audit): ordinary sentences are no longer deleted ("There is no
  clear answer."), taken for "Hey Parrot" ("Hi Barrett, thanks for the update."), turned into a web search or
  a calendar entry ("find the typos in this paragraph", "add a call to action at the end"), an @mention ("Did
  she mention Ravi yesterday?") or a screen question ("The error on my screen says ..."). "ER" and "5 mm" stay,
  "a new line of products" stays, and a short last word after a long sentence is no longer dropped.
- **Names are not swear words:** the work-app filter no longer stops "Shital", French "retard" or "Picsart",
  never flags a word from your dictionary, and a dictation it does hold back is kept in History.
- **First run:** the provider list fills the "Connect your AI" step, a provider that cannot do speech-to-text
  no longer leaves you stuck (the step says what is missing and offers "Set up later"), and the guide fits
  small screens.
- **Settings stay as you left them:** a finished dictation or a change to dark mode no longer wipes text you
  were typing into Apps, Writing styles or AI providers; switches follow changes made from the parrot's menu;
  newly learned words and a newly plugged-in microphone appear; the microphone is remembered by name.
- **The answer card stays closed** when you close it while the answer is still coming, and opens web links only.
- **Privacy:** "Clear history" removes the text from every file on disk; only `PARROT_DEBUG=1` puts words in
  the log; spreadsheet cells and file names stay out of it; "Report a problem" also scrubs keys that have no
  known prefix; pasted dictations are kept out of clipboard history (Windows) and clipboard managers (macOS).
- **Windows:** reading the selection never presses Ctrl+C in a terminal (it stopped the running program); a
  copied screenshot, copied files and rich text come back to the clipboard after Parrot pastes.
- **AI providers:** a setting a model rejects is left out instead of the model being written off; a wrong
  server address no longer hides its models for 30 days; offline, a model on this computer still answers
  commands; a long answer that is being written is not asked for twice; OpenRouter costs are counted;
  Anthropic rate limits are waited out for as long as Anthropic says.
- **Spreadsheets:** formulas that reach outside the workbook are refused however they start (`+`, `-`, `@`),
  "revenue that is in Q4" is not read as cell Q4, and a cell with a line break stays one cell (Excel for Mac).
- **Needs macOS 13 or later** on Apple silicon (the app said 12, which the bundled Qt does not support).
