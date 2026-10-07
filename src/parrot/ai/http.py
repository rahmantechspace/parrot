"""One pooled HTTP session for every provider, and error mapping to parrot.ai.errors."""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

import requests
from requests.adapters import HTTPAdapter

from .. import __version__
from .errors import AIError, AuthError, ModelError, NetworkError, QuotaError, RateLimitError, RetryableError

log = logging.getLogger("parrot")

_local = threading.local()
_shared: requests.Session | None = None
_lock = threading.Lock()


def session() -> requests.Session:
    """A keep-alive session (TLS handshakes are the slowest part of a short request)."""
    global _shared
    with _lock:
        if _shared is None:
            s = requests.Session()
            adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0)
            s.mount("https://", adapter)
            s.mount("http://", adapter)
            s.headers["User-Agent"] = f"Parrot/{__version__}"
            _shared = s
        return _shared


def _message_from_body(text: str) -> str:
    try:
        data = json.loads(text)
    except Exception:
        return (text or "").strip()[:200]
    if isinstance(data, list) and data:
        data = data[0]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or err)[:200]
    if isinstance(err, str):
        return err[:200]
    if isinstance(data, dict) and data.get("message"):
        return str(data["message"])[:200]
    return (text or "")[:200]


def raise_for(r: requests.Response, provider: str, model: str = "") -> None:
    """Turn an HTTP error answer into the right AIError with a message a user can act on."""
    if r.ok:
        return
    body = r.text or ""
    detail = _message_from_body(body)
    low = detail.lower()
    kw = {"status": r.status_code, "provider": provider, "model": model, "body": body}
    name = provider_display(provider)
    if r.status_code in (401, 403):
        if "model" in low and ("access" in low or "permission" in low or "not allowed" in low):
            raise ModelError(f"Your {name} key can't use {model}. Pick another model in Settings.", **kw)
        raise AuthError(f"{name} rejected the API key. Check it in Settings → AI providers.", **kw)
    if r.status_code == 404 or ("model" in low and ("not found" in low or "does not exist" in low
                                                    or "not supported" in low or "unknown" in low)):
        raise ModelError(f"{name} doesn't offer {model or 'that model'} (or it was retired).", **kw)
    # Out of credit: only on an explicit signal. Providers word rate limits and empty accounts alike ("exceeded
    # your current quota"), so the wording alone decides nothing.
    whole = body.lower()
    if r.status_code == 402 or any(k in whole for k in ("insufficient_quota", "billing_hard_limit", "billing_not_active",
                                                        "credit balance is too low", "payment required")):
        raise QuotaError(f"Your {name} account is out of credit. Top it up, or switch provider in Settings.", **kw)
    if r.status_code == 429:
        # A rate limit: this model is busy or over its limit for now, the account is fine. Rest it for as long
        # as the provider says (a header, or "retry in 34s" in the answer); daily limits rest for an hour.
        import re as _re
        retry = None
        try:
            retry = float((getattr(r, "headers", None) or {}).get("retry-after"))
        except (TypeError, ValueError):
            pass
        if retry is None:
            m = _re.search(r'"retrydelay":\s*"(\d+(?:\.\d+)?)s"', whole) or \
                _re.search(r"(?:retry|try again) in (\d+(?:\.\d+)?)\s*s", whole)
            retry = float(m.group(1)) if m else 30.0
        if _re.search(r"per ?day|daily", whole):
            retry = 3600.0
        raise RateLimitError(f"{name}'s limit for {model or 'this model'} is used up for now.",
                             retry_s=max(5.0, min(retry, 3600.0)), **kw)
    if r.status_code in (408, 409, 429, 500, 502, 503, 504, 529):
        what = "is busy" if r.status_code in (429, 529, 503) else "had a hiccup"
        raise RetryableError(f"{name} {what} ({r.status_code}). Trying again…", **kw)
    if r.status_code == 413:
        raise AIError(f"That was too long for {name} in one go.", **kw)
    raise AIError(f"{name} error {r.status_code}: {detail}", **kw)


def request(method: str, url: str, provider: str, model: str = "", timeout: float = 30, **kw) -> requests.Response:
    try:
        r = session().request(method, url, timeout=(6, timeout), **kw)
    except requests.exceptions.ConnectTimeout as e:
        raise NetworkError(f"Can't reach {provider_display(provider)}. Check your internet connection.",
                           provider=provider, model=model) from e
    except requests.exceptions.Timeout as e:
        raise RetryableError(f"{provider_display(provider)} took too long to answer.", provider=provider,
                             model=model) from e
    except requests.exceptions.SSLError as e:
        raise NetworkError(f"Secure connection to {provider_display(provider)} failed (a proxy or firewall?).",
                           provider=provider, model=model) from e
    except requests.exceptions.ConnectionError as e:
        raise NetworkError(f"Can't reach {provider_display(provider)}. Check your internet connection.",
                           provider=provider, model=model) from e
    raise_for(r, provider, model)
    return r


def post_json(url: str, body: dict, headers: dict, provider: str, model: str = "", timeout: float = 30) -> Any:
    r = request("POST", url, provider, model, timeout, json=body, headers=headers)
    try:
        return r.json()
    except ValueError as e:
        raise AIError(f"{provider_display(provider)} sent an answer Parrot couldn't read.", provider=provider,
                      model=model) from e


def provider_display(provider_id: str) -> str:
    try:
        from .catalog import SPECS
        spec = SPECS.get(provider_id)
        return spec.name if spec else (provider_id or "The AI service")
    except Exception:
        return provider_id or "The AI service"
