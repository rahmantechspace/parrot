"""API keys: kept in the OS keychain (Windows Credential Manager / macOS Keychain), never in settings.json.

Lookup order for a provider's key:
    1. environment: PARROT_<ID>_API_KEY, then the provider's conventional variable (OPENAI_API_KEY, ...)
    2. keys.json in Parrot's data folder (only used when the keychain refused a key, see below)
    3. the OS keychain (service "Parrot", account = provider id)

macOS ties a keychain item to the exact app that created it, and asks the user for permission whenever
any other app (or another build of Parrot) reads it. Only a release signed with an Apple Developer ID keeps
the same identity across updates. So on macOS the keychain is used only by signed releases; running from
source or an unsigned / ad-hoc build, keys live in keys.json in Parrot's data folder, readable only by the
user's account (mode 600). Either way: no permission prompts, and a saved key stays until the user removes
it. If a signed build's keychain still refuses a key, the key file is the fallback.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

SERVICE = "Parrot"
_memory: dict[str, str] = {}
_lock = threading.Lock()
_keyring_ok: bool | None = None

ENV_VARS = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "groq": ("GROQ_API_KEY",),
    "xai": ("XAI_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "mistral": ("MISTRAL_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "azure": ("AZURE_OPENAI_API_KEY",),
}


@lru_cache(maxsize=1)
def _signed_release() -> bool:
    """Is this a packaged Parrot signed with a Developer ID (a stable identity the keychain trusts)?"""
    if not getattr(sys, "frozen", False):
        return False
    try:
        out = subprocess.run(["codesign", "-dv", "--verbose=2", sys.executable], capture_output=True, text=True,
                             timeout=5)
        info = out.stderr + out.stdout
        team = next((ln.split("=", 1)[1].strip() for ln in info.splitlines() if ln.startswith("TeamIdentifier=")),
                    "")
        return bool(team) and team.lower() != "not set"
    except Exception:
        return False


def _keyring():
    global _keyring_ok
    if _keyring_ok is False or os.environ.get("PARROT_NO_KEYRING"):
        return None
    if sys.platform == "darwin" and not _signed_release():
        if _keyring_ok is None:
            log.info("unsigned build: API keys are kept in Parrot's private key file (no keychain prompts)")
        _keyring_ok = False
        return None
    try:
        import keyring
        from keyring.backends import fail
        if isinstance(keyring.get_keyring(), fail.Keyring):
            raise RuntimeError("no keyring backend")
        _keyring_ok = True
        return keyring
    except Exception as e:
        if _keyring_ok is None:
            log.warning("OS keychain unavailable (%s); API keys are kept for this session only", e)
        _keyring_ok = False
        return None


def _file() -> Path:
    from parrot.config import data_dir
    return data_dir() / "keys.json"


def _file_keys() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _file_set(provider_id: str, key: str) -> bool:
    try:
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        keys = _file_keys()
        if key:
            keys[provider_id] = key
        else:
            keys.pop(provider_id, None)
        if not keys:
            f.unlink(missing_ok=True)
            return True
        tmp = f.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(keys, fh, indent=1)
        os.replace(tmp, f)
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
        return True
    except OSError as e:
        log.warning("could not save the key for %s: %s", provider_id, e)
        return False


def env_key(provider_id: str) -> str | None:
    for var in (f"PARROT_{provider_id.upper()}_API_KEY", *ENV_VARS.get(provider_id, ())):
        v = os.environ.get(var)
        if v:
            return v.strip()
    return None


def get_key(provider_id: str) -> str | None:
    v = env_key(provider_id)
    if v:
        return v
    with _lock:
        if provider_id in _memory:
            return _memory[provider_id] or None
    v = _file_keys().get(provider_id)
    if v:
        with _lock:
            _memory[provider_id] = v
        return v
    kr = _keyring()
    if kr is not None:
        try:
            v = kr.get_password(SERVICE, provider_id)
        except Exception as e:
            log.warning("keychain read failed for %s: %s", provider_id, e)
            v = None
        with _lock:
            _memory[provider_id] = v or ""      # cache: the keychain can be slow (and prompt on macOS)
        return v or None
    return None


def set_key(provider_id: str, key: str | None) -> None:
    key = (key or "").strip()
    with _lock:
        _memory[provider_id] = key
    kr = _keyring()
    if not key:
        _file_set(provider_id, "")
        if kr is not None:
            try:
                kr.delete_password(SERVICE, provider_id)
            except Exception:
                log.debug("keychain: nothing deleted", exc_info=True)
        return
    if kr is not None:
        try:
            kr.set_password(SERVICE, provider_id, key)
            if kr.get_password(SERVICE, provider_id) == key:        # really stored and readable by us
                _file_set(provider_id, "")
                return
        except Exception as e:
            log.warning("keychain refused the key for %s (%s): keeping it in Parrot's private key file",
                        provider_id, e)
    if not os.environ.get("PARROT_NO_KEYRING") or os.environ.get("PARROT_KEY_FILE"):
        _file_set(provider_id, key)


def has_key(provider_id: str) -> bool:
    return bool(get_key(provider_id))


def mask(key: str | None) -> str:
    if not key:
        return ""
    return key[:3] + "…" + key[-4:] if len(key) > 10 else "••••"
