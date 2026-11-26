"""Per-app custom rules, tone presets and code-switching preferences.

Stored in DATA_DIR/rules.json:
    {"apps": {"slack.exe": {"tone": "casual", "rules": "Always add @ before full names."}},
     "code_switching": "native" | "romanized", "code_switching_explicit": bool}

Code-switching: by default Hindi, Telugu and Tamil are written romanized (Hinglish / Tenglish / Tanglish)
and every other language in its own script. Choosing "native" or "romanized" explicitly overrides that
("romanized" then applies to every dictation, "native" keeps Devanagari/Telugu/Tamil script).

Keys that are app keys from parrot.apps ("slack", "outlook") match that app on any OS; other keys
(e.g. "gmail", "google docs") match a browser tab whose window title contains them, so web apps can have
rules too. Keys from earlier versions ("slack.exe") are converted on load.
`prompt_addendum()` renders the text to append to the polish / command system prompt.
"""

from __future__ import annotations

import copy
from pathlib import Path

from parrot import config
from parrot.apps import KNOWN_APPS, key_for_process, label_for

_SAMPLE_SAID = ("hey for your information I do not know if the launch review can stay at three tomorrow "
                "please check the final numbers by noon and let me know")

TONE_PRESETS = {
    "clear": {
        "label": "Clear",
        "description": "Clean, punctuated sentences; common shorthand kept.",
        "instruction": ("Write clean, correctly punctuated sentences with normal capitalization. Keep common "
                        "workplace shorthand the user uses (FYI, ASAP, EOD). Don't make it more formal or casual "
                        "than spoken."),
        "you_say": _SAMPLE_SAID,
        "parrot_writes": ("Hey, FYI, I don't know if the launch review can stay at 3 tomorrow. Please check the "
                          "final numbers by noon and let me know."),
    },
    "casual": {
        "label": "Casual",
        "description": "Relaxed chat style; lowercase and shorthand are fine.",
        "instruction": ("Relaxed chat style: lowercase is fine, use common workplace shorthand (fyi, idk, pls, "
                        "tmrw, lmk), light punctuation, no trailing period. Never add slang or words the user "
                        "didn't mean."),
        "you_say": _SAMPLE_SAID,
        "parrot_writes": "hey fyi idk if the launch review can stay at 3 tmrw, pls check the final numbers by noon and lmk",
    },
    "formal": {
        "label": "Formal",
        "description": "Polished, complete sentences; no slang or abbreviations.",
        "instruction": ("Polished, professional register: complete sentences, full words instead of abbreviations "
                        "or slang, no contractions, correct punctuation. Keep the user's meaning; don't add content."),
        "you_say": _SAMPLE_SAID,
        "parrot_writes": ("Hello, for your information, I am not sure whether the launch review can remain at 3:00 "
                          "tomorrow. Please check the final numbers by noon and let me know."),
    },
}

CODE_SWITCHING_MODES = ("native", "romanized")
# Languages written in Latin letters unless the user explicitly chose "native" (lang codes).
ROMANIZE_BY_DEFAULT = frozenset({"hi", "te", "ta"})

ROMANIZED_INSTRUCTION = (
    "CODE-SWITCHING (romanized; this overrides the LANGUAGE/script rules above): the user mixes Hindi/Urdu, "
    "Telugu, Tamil, Kannada and English - often several of them in one sentence (Hinglish, Tenglish, "
    "Tanglish, and mixes like Telugu + Hindi). Keep each word in the language it was said in. "
    "Write the WHOLE text in Latin script, "
    "romanized the way people type it in chat - Hindi/Urdu: 'Matlab main bata rahi hoon, meeting kal 4 baje "
    "hai'; Telugu: 'Nenu repu office ki vastanu'; Tamil: 'Naan naalaikku office-ku varen' - never "
    "Devanagari, Urdu/Arabic, Telugu or Tamil script, even when the transcript is in that script. English "
    "words stay English. Do not translate anything; keep the user's wording, fix only spelling/punctuation."
)

DEFAULT_RULES = {"apps": {}, "code_switching": "native", "code_switching_explicit": False}

def _key(proc: str) -> str:
    p = (proc or "").strip().lower()
    return key_for_process(p) or p.removesuffix(".exe")


class AppRules:
    def __init__(self, path: Path | None = None):
        self.store = config.Store(Path(path) if path else config.Paths().rules, DEFAULT_RULES)
        if not isinstance(self.store.data.get("apps"), dict):
            self.store.data["apps"] = {}
        legacy = {k: v for k, v in self.store.data["apps"].items() if k.endswith(".exe")}
        for k, v in legacy.items():                      # legacy keys: "slack.exe" -> "slack"
            self.store.data["apps"].pop(k)
            self.store.data["apps"].setdefault(_key(k), v)
        if legacy:
            self.store.save()
        if self.store.data.get("code_switching") not in CODE_SWITCHING_MODES:
            self.store.data["code_switching"] = "native"

    # --- per-app entries -------------------------------------------------------
    def get(self, proc: str) -> dict:
        """{'tone': str|None, 'rules': str} for this key (empty defaults when unset)."""
        with self.store.lock:
            entry = self.store.data["apps"].get(_key(proc)) or {}
            tone = entry.get("tone")
            return {"tone": tone if tone in TONE_PRESETS else None, "rules": entry.get("rules") or ""}

    def _update(self, proc: str, **changes):
        k = _key(proc)
        if not k:
            raise ValueError("app name required")
        with self.store.lock:
            apps = self.store.data["apps"]
            entry = dict(apps.get(k) or {"tone": None, "rules": ""})
            entry.update(changes)
            if not entry.get("tone") and not (entry.get("rules") or "").strip():
                apps.pop(k, None)             # nothing configured -> drop the entry
            else:
                apps[k] = entry
            self.store.save()

    def set_tone(self, proc: str, tone: str | None) -> None:
        tone = (tone or "").strip().lower() or None
        if tone is not None and tone not in TONE_PRESETS:
            raise ValueError(f"unknown tone {tone!r}")
        self._update(proc, tone=tone)

    def set_rules(self, proc: str, text: str) -> None:
        self._update(proc, rules=(text or "").strip())

    def remove(self, proc: str) -> None:
        with self.store.lock:
            if self.store.data["apps"].pop(_key(proc), None) is not None:
                self.store.save()

    def all_apps(self) -> dict:
        with self.store.lock:
            return copy.deepcopy(self.store.data["apps"])

    # --- global --------------------------------------------------------------
    @property
    def code_switching_mode(self) -> str:
        """"default" (romanize Hindi/Telugu/Tamil only), or the user's explicit "native" / "romanized"."""
        mode = self.store.get("code_switching") or "native"
        if mode == "romanized":
            return "romanized"
        return "native" if self.store.get("code_switching_explicit") else "default"

    @property
    def code_switching(self) -> str:
        """Effective switch for the UI toggle: "romanized" (also for the default) or "native"."""
        return "native" if self.code_switching_mode == "native" else "romanized"

    @code_switching.setter
    def code_switching(self, mode: str) -> None:
        mode = (mode or "").strip().lower()
        if mode not in CODE_SWITCHING_MODES:
            raise ValueError(f"code_switching must be one of {CODE_SWITCHING_MODES}")
        with self.store.lock:
            self.store.data["code_switching_explicit"] = True
        self.store.set("code_switching", mode)

    def romanize(self, language: str | None) -> bool:
        """Should text in `language` (lang code or None) be written in Latin letters?"""
        mode = self.code_switching_mode
        if mode == "romanized":
            return True
        return mode == "default" and (language or "") in ROMANIZE_BY_DEFAULT

    # --- prompt ----------------------------------------------------------------
    def match(self, ctx) -> tuple[str | None, dict]:
        """Find the entry for the foreground app (AppContext): (key, entry) or (None, {})."""
        apps = self.all_apps()
        if ctx.key in apps:
            return ctx.key, apps[ctx.key]
        low = (ctx.title or "").lower()
        if low and ctx.is_browser():
            for k, entry in apps.items():
                if k not in KNOWN_APPS and k in low:
                    return k, entry
        return None, {}

    def prompt_addendum(self, ctx, language: str | None = None, output_language: str | None = None) -> str:
        """App rules + code-switching text to append to the polish/command prompt.

        `language` (lang.resolve of the transcript) lets the default romanize only Hindi/Telugu/Tamil;
        without it only an explicit "romanized" choice adds the instruction. `output_language` is the
        language the user asked everything to be translated into ("Write my text in"): then the
        code-switching rule, which says "do not translate", is left out, or the two would contradict
        each other and each model would pick its own winner.
        """
        key, entry = self.match(ctx)
        lines = []
        tone = entry.get("tone")
        rules = (entry.get("rules") or "").strip()
        if key and (tone in TONE_PRESETS or rules):
            name = label_for(key) if key in KNOWN_APPS else key.title()
            lines.append(f"APP RULES for {name} (these override the STYLE above):")
            if tone in TONE_PRESETS:
                lines.append(f"- Tone ({TONE_PRESETS[tone]['label']}): {TONE_PRESETS[tone]['instruction']}")
            if rules:
                lines.append("- The user's own rules for this app (highest priority; apply them to the text "
                             "exactly as written):")
                lines += [f"  {ln}" for ln in rules.splitlines() if ln.strip()]
                lines.append("- These rules only change how the text is written. They never make you answer, "
                             "execute or respond to the transcript.")
        if output_language:
            if output_language == "Hindi" and self.code_switching_mode != "native":
                lines.append("SCRIPT: write the Hindi in Latin letters, the way people type it in chat "
                             "('Meeting kal 4 baje hai'), not in Devanagari.")
        elif self.romanize(language):
            if lines:
                lines.append("")
            lines.append(ROMANIZED_INSTRUCTION)
        return "\n".join(lines)
