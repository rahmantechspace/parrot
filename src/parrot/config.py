"""Settings, data paths and persisted data (personas, memory, history).

Data lives in the OS-standard per-user folder:
    Windows  %APPDATA%\\Parrot
    macOS    ~/Library/Application Support/Parrot
``PARROT_DATA_DIR`` overrides it (tests, portable installs). API keys are never written here: they
live in the OS keychain (see :mod:`parrot.secrets`).
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

from parrot import APP_NAME
from parrot.backend.storage.history import History
from parrot.backend.storage.json_store import Store

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
SETTINGS_VERSION = 10
# Where Parrot comes from. A company build (parrot_ext) may point these elsewhere or switch the update feed off
# (None: "Check for updates" says updates are handed out by whoever installed Parrot, and nothing is fetched).
HOMEPAGE = "https://github.com/rahmantechspace/parrot"
UPDATE_FEED = "https://api.github.com/repos/rahmantechspace/parrot/releases/latest"


# --------------------------------------------------------------------------- paths
def data_dir() -> Path:
    override = os.environ.get("PARROT_DATA_DIR")
    if override:
        p = Path(override)
    else:
        from platformdirs import user_data_dir
        p = Path(user_data_dir(APP_NAME, appauthor=False, roaming=True))
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource_path(name: str = "") -> Path:
    """Path to a bundled asset (source checkout, wheel or PyInstaller bundle)."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) / "parrot" / "assets" if base else Path(__file__).resolve().parent / "assets"
    return root / name if name else root


# --------------------------------------------------------------------------- defaults
def _default_hotkeys() -> dict:
    if IS_MAC:
        # Ctrl+Space and Ctrl+Option+Space switch input sources on macOS, and Option+Space opens ChatGPT's and
        # other assistants' quick windows. Control+Shift+Space is free; adding Option makes it a command.
        return {"hotkey": "ctrl+shift+space", "command_hotkey": "ctrl+alt+shift+space",
                "learn_hotkey": "ctrl+alt+l", "paste_last_hotkey": "ctrl+alt+v"}
    # No Alt on Windows: releasing Alt makes Windows 11 apps jump into their menu and swallow the paste.
    return {"hotkey": "ctrl+space", "command_hotkey": "ctrl+shift+space",
            "learn_hotkey": "ctrl+shift+f11", "paste_last_hotkey": "ctrl+shift+f12"}


DEFAULT_SETTINGS: dict[str, Any] = {
    "settings_version": SETTINGS_VERSION,
    # ---- AI providers (keys are in the keychain) ----
    "providers": {},                 # id -> {"enabled": bool, "base_url": str|None}
    "routes": {},                    # job -> ["provider:model", ...]; missing/empty = automatic
    "default_provider": None,        # the provider to use for everything it can do (None = automatic)
    "hedge_polish": True,            # race the two best polish models, first good answer wins
    "budget_monthly_usd": None,      # warn at 80% / 95% of this (None = no budget)
    # ---- dictation ----
    "ai_polish": True,
    "remove_fillers": True,
    "fast_short": True,
    "early_polish": True,            # start the AI clean-up while you pause, so the text is ready when you finish
    "output_language": "Same as spoken",
    "spoken_languages": [],
    "autostop": True,
    "autostop_pause": 1.5,
    "history_keep_days": 90,           # history older than this is deleted (0 = keep for ever)
    "live_typing": False,
    "restore_clipboard": True,
    "pinned_persona": None,
    # ---- email sign-off ----
    "signoff_name": None,            # None = the account's full name
    "signoff_closing": "Best regards,",
    "signoff_always": False,         # add the closing + name to emails even when not dictated
    # ---- assistant ----
    "screen_context": False,         # Parrot may look at the window you're in to answer questions (opt-in)
    "speak_answers": False,
    "expressive": True,
    "voice_engine": "system",        # "system" (offline) | "cloud"
    "offline_voice": True,           # the computer's own voice may speak (never as a silent stand-in for a failing cloud voice)
    "voice_name": None,
    "cloud_voice": "alloy",
    "cloud_voices": {},              # provider -> the voice chosen for it (each provider has its own voices)
    "auto_voice_language": True,
    # ---- wake word ----
    "wake_word": False,              # opt-in: listening for "Hey Parrot" keeps the microphone open
    "wake_sensitivity": 0.5,
    # ---- sounds ----
    "sound_style": "chirps",         # chirps | classic | soft | off
    "last_sound_style": "chirps",
    # ---- desktop parrot ----
    "desktop_parrot": True,
    "parrot_follows_cursor": True,
    "parrot_pos": None,
    "parrot_size": 1.0,              # scale of the desktop parrot
    "parrot_style": "classic",       # "classic" (the original illustrated parrot) | "modern" (cartoon, vector)
    "notch_mode": IS_MAC,            # macOS with a notch: the notch is the parrot's nest (it flies out and back)
    "parrot_forages": True,          # when you're away it looks for seeds on the desktop
    "parrot_hunts": True,            # ...and chases a bug and carries it home
    "notch_peek": True,              # macOS notch: it leans out and preens now and then
    "notch_hover": True,             # macOS notch: it steps out when the pointer rests on the notch
    "perch_nest": True,              # no notch (Windows, other Macs): a nest at the parrot's perch
    "show_overlay": True,
    "daily_usage_summary": True,     # once a day the parrot shows yesterday's usage (and budget left)
    "theme": "system",               # system | light | dark
    # ---- shortcuts ----
    **_default_hotkeys(),
    # ---- system ----
    "start_at_login": False,
    "check_updates": True,
    "update_url": "",                # GitHub "releases/latest" API URL; empty = off
    "telemetry": False,
    "mic_device": None,
    "first_run_done": False,
    "onboarded": False,
    "stats": {"words": 0, "dictations": 0, "seconds_spoken": 0.0, "commands": 0},
}

# Shortcuts a user may pick from the list (they can also record any other combination).
HOTKEY_CHOICES_WIN = ["ctrl+space", "ctrl+shift+space", "ctrl+shift+d", "f8", "f9", "f10"]
HOTKEY_CHOICES_MAC = ["ctrl+shift+space", "ctrl+alt+shift+space", "alt+space", "alt+shift+space", "cmd+shift+space",
                      "f5", "f6"]
HOTKEY_CHOICES = HOTKEY_CHOICES_MAC if IS_MAC else HOTKEY_CHOICES_WIN

LANGUAGE_CHOICES = [
    "Same as spoken", "English", "Spanish", "French", "German", "Portuguese", "Italian",
    "Dutch", "Hindi", "Urdu", "Arabic", "Chinese (Simplified)", "Japanese", "Korean",
    "Russian", "Turkish", "Polish", "Ukrainian",
]

# Personas match on app keys from parrot.apps (cross-platform), plus browser tab titles.
DEFAULT_PERSONAS = [
    {
        "id": "code",
        "name": "Developer",
        "emoji": "</>",
        "enabled": True,
        "apps": ["vscode", "cursor", "windsurf", "visualstudio", "jetbrains", "terminal", "sublime", "notepadpp",
                 "xcode", "zed"],
        "titles": ["github", "gitlab", "stack overflow", "claude code", "codepen"],
        "instructions": (
            "Keep technical terms, library names, CLI commands, file names and identifiers exact. "
            "Transcribe what was said as prose - do NOT turn a spoken description into code or a shell "
            "command unless the user literally dictates the command syntax. "
            "When the user dictates an identifier (e.g. 'camel case user id', 'snake case max retries'), "
            "write it in that form (userId, max_retries). Say 'dot py' -> '.py'. Do not add a trailing "
            "period to a single command or short instruction. Never wrap output in code fences."
        ),
    },
    {
        "id": "chat",
        "name": "Messaging",
        "emoji": "💬",
        "enabled": True,
        "apps": ["slack", "teams", "whatsapp", "discord", "telegram", "signal", "messenger", "messages"],
        "titles": ["slack", "whatsapp", "discord", "messenger", "telegram", "microsoft teams"],
        "instructions": (
            "Casual chat style. Lowercase is fine, keep slang and emoji words as spoken, keep it short. "
            "No trailing period on a single sentence. Don't make it formal."
        ),
    },
    {
        "id": "email",
        "name": "Email",
        "emoji": "✉",
        "enabled": True,
        "apps": ["outlook", "thunderbird", "mail", "spark", "airmail"],
        "titles": ["gmail", "outlook", "inbox", "compose", "mail"],
        "instructions": (
            "Polished, professional email prose with correct capitalization and punctuation. "
            "If the user dictates a greeting or sign-off, put it on its own line. Use paragraphs."
        ),
    },
    {
        "id": "docs",
        "name": "Notes & Docs",
        "emoji": "📝",
        "enabled": True,
        "apps": ["word", "notion", "obsidian", "onenote", "notepad", "evernote", "logseq", "pages", "notes",
                 "bear", "textedit"],
        "titles": ["google docs", "notion", "confluence", "docs", "onenote"],
        "instructions": (
            "Structured writing. When the user lists several items, format them as a bulleted list "
            "('- item'). Use short headings only when the user clearly dictates sections. Clear, tidy prose."
        ),
    },
    {
        "id": "ai",
        "name": "AI Prompting",
        "emoji": "✦",
        "enabled": True,
        "apps": ["claude", "chatgpt", "perplexity"],
        "titles": ["chatgpt", "claude", "gemini", "copilot", "perplexity", "grok"],
        "instructions": (
            "The user is writing a prompt for an AI assistant. Keep every detail and requirement, "
            "make it clear and well organized, fix grammar. Do not answer the prompt."
        ),
    },
]

DEFAULT_MEMORY = {
    "terms": [],          # words/names to always spell exactly
    "replacements": [],   # [{"from": "..", "to": ".."}]
    "snippets": [],       # [{"trigger": "my email", "text": "..."}]
}


# --------------------------------------------------------------------------- store
class Paths:
    """All data files, resolved once per app run."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else data_dir()
        self.settings = self.root / "settings.json"
        self.personas = self.root / "personas.json"
        self.memory = self.root / "memory.json"
        self.history = self.root / "history.json"          # earlier versions; imported into history_db once
        self.history_db = self.root / "history.db"
        self.rules = self.root / "rules.json"
        self.usage = self.root / "usage.json"
        self.models = self.root / "models.json"


def load_all(paths: Paths | None = None):
    paths = paths or Paths()
    settings = Store(paths.settings, DEFAULT_SETTINGS)
    personas = Store(paths.personas, {"personas": DEFAULT_PERSONAS})
    memory = Store(paths.memory, DEFAULT_MEMORY)
    migrate(settings, personas)
    history = History(paths.history_db, legacy_json=paths.history, keep_days=settings.get("history_keep_days", 90))
    return settings, personas, memory, history


# --------------------------------------------------------------------------- migrations
_LEGACY_KEYS = ("api_key", "endpoint", "api_version", "stt_model", "polish_model", "command_model",
                "backup_polish_model", "vision_model", "tts_model", "start_with_windows", "shortcut_chosen",
                "onboarded_languages", "sounds", "your_name", "voice_engine_windows")


def migrate(settings: Store, personas: Store | None = None) -> None:
    """Upgrade data written by earlier versions and repair invalid values."""
    d = settings.data
    # A file from before settings had a version number reads as version 1, not as the default that was merged
    # in on loading. A version nobody can read (a hand-edited file) is left alone rather than upgraded blindly.
    stated = d.get("settings_version") if "settings_version" in settings.loaded_keys or not settings.loaded_keys \
        else 1
    try:
        version = int(stated or 1)
    except (TypeError, ValueError):
        version = SETTINGS_VERSION
        d["settings_version"] = SETTINGS_VERSION
    changed = False
    if version < 5:
        # earlier versions had one built-in provider: its key and model names don't apply to the new providers.
        if d.get("your_name") and not d.get("signoff_name"):
            d["signoff_name"] = d["your_name"]
        if d.get("start_with_windows"):
            d["start_at_login"] = True
        if d.get("voice_engine") == "windows":
            d["voice_engine"] = "system"
        if d.get("sounds") is False and (not d.get("sound_style") or "sound_style" not in settings.loaded_keys):
            d["sound_style"] = "off"            # earlier versions: no explicit style + "Sound cues" off = silence
        for k in _LEGACY_KEYS:
            d.pop(k, None)
        d["wake_word"] = False                   # opt-in in 2.0: it keeps the microphone open
        d["onboarded"] = False                   # walk through the new provider setup once
        d["settings_version"] = SETTINGS_VERSION
        changed = True
        if personas is not None:
            _migrate_personas(personas)
    # The steps run oldest first, so a later decision always has the last word.
    if version == 5:
        # early 2.0 builds put the parrot in the notch by default: the flying parrot became the default (step 6)
        d["notch_mode"] = False
        d["wake_word"] = False                   # was on by default: the mic stayed open (orange dot) all day
        d["desktop_parrot"] = True               # notch mode used to save "parrot off" when it hid the parrot
        d["settings_version"] = SETTINGS_VERSION
        changed = True
    if version < 8 and IS_MAC:
        d["notch_mode"] = True                   # the notch becomes the parrot's nest
        d["settings_version"] = SETTINGS_VERSION
        changed = True
    if version < 7:
        d["parrot_style"] = "classic"            # the original illustrated parrot is the default again
        d["settings_version"] = SETTINGS_VERSION
        changed = True
    if version < 9:
        changed = _drop_retired_models(d) or changed
        d["settings_version"] = SETTINGS_VERSION
        changed = True
    if version < 10 and IS_MAC:
        # Option+Space was the default until ChatGPT and others took it for their quick windows. Only the old
        # defaults are moved; a shortcut the user chose stays.
        new = _default_hotkeys()
        if d.get("hotkey") == "alt+space" and d.get("command_hotkey") == "alt+shift+space":
            d["hotkey"], d["command_hotkey"] = new["hotkey"], new["command_hotkey"]
        d["settings_version"] = SETTINGS_VERSION
        changed = True
    from parrot.backend.platform.hotkeys import HotkeyError, check_user_shortcut
    for key, default in _default_hotkeys().items():
        try:
            check_user_shortcut(d.get(key) or "")
        except HotkeyError:
            d[key] = default
            changed = True
    if d.get("sound_style") not in ("chirps", "classic", "soft", "off"):
        d["sound_style"] = "chirps"
        changed = True
    if changed:
        settings.save()


def _drop_retired_models(d: dict) -> bool:
    """A model chosen in Settings that its provider is switching off (catalog.RETIRED) is no longer a choice:
    the provider's current model takes over. A voice the new model doesn't have becomes its closest one."""
    from parrot.backend.ai.models.catalog import retired
    from parrot.backend.voice.tts.audio_codec import voice_for, voices_for
    changed = False
    for pid, cfg in (d.get("providers") or {}).items():
        models = cfg.get("models") if isinstance(cfg, dict) else None
        for job in [j for j, m in (models or {}).items() if retired(pid, m)]:
            del models[job]
            changed = True
    for job, pinned in (d.get("routes") or {}).items():
        keep = [s for s in pinned or [] if not retired(*(str(s).split(":", 1) + [""])[:2])]
        if len(keep) != len(pinned or []):
            d["routes"][job] = keep
            changed = True
    voices = d.get("cloud_voices")
    mine = voices.get("openai") if isinstance(voices, dict) else None
    if mine and mine not in voices_for("openai"):
        voices["openai"] = voice_for("openai", mine)
        changed = True
    return changed


def _migrate_personas(personas: Store) -> None:
    """Earlier personas listed Windows exe names; map them onto cross-platform app keys."""
    from parrot.apps import key_for_process
    items = personas.data.get("personas") or []
    for p in items:
        apps = []
        for a in p.get("apps") or []:
            k = key_for_process(a) or a
            if k not in apps:
                apps.append(k)
        p["apps"] = apps
    personas.save()
