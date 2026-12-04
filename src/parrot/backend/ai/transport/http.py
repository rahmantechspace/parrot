"""One pooled HTTP session for every provider, and error mapping to parrot.backend.ai.transport.errors."""

from __future__ import annotations

import json
import logging
import re
import threading
import types
from collections.abc import Iterator
from typing import Any, cast

import requests
from requests.adapters import HTTPAdapter

from parrot import __version__
from parrot.backend.ai.transport.errors import (
    AIError,
    AuthError,
    ModelError,
    NetworkError,
    QuotaError,
    RateLimitError,
    RetryableError,
)

log = logging.getLogger(__name__)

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


_SETTING = re.compile(r"parameter|argument|unsupported value|max_(?:completion_|output_)?tokens|temperature|top_p|"
                      r"thinking|reasoning|budget|response_format|modalit")


def raise_for(r: requests.Response, provider: str, model: str = "") -> None:
    """Turn an HTTP error answer into the right AIError with a message a user can act on."""
    if r.ok:
        return
    body = r.text or ""
    detail = _message_from_body(body)
    low = detail.lower()
    kw: dict[str, Any] = {"status": r.status_code, "provider": provider, "model": model, "body": body}
    name = provider_display(provider)
    if r.status_code in (401, 403):
        if "model" in low and ("access" in low or "permission" in low or "not allowed" in low):
            raise ModelError(f"Your {name} key can't use {model}. Pick another model in Settings.", **kw)
        raise AuthError(f"{name} rejected the API key. Check it in Settings → AI providers.", **kw)
    names_model = "model" in low and (r.status_code == 404 or any(k in low for k in (
        "not found", "does not exist", "not supported", "unknown", "decommissioned", "no longer")))
    # "'max_tokens' is not supported with this model", "thinking level is not supported for this model": the
    # model is fine, one setting is not. That is a plain 400, which `adapt.send` answers by leaving it out.
    about_setting = r.status_code == 400 and bool(_SETTING.search(low))
    if names_model and not about_setting:
        raise ModelError(f"{name} doesn't offer {model or 'that model'} (or it was retired).", **kw)
    if r.status_code == 404:
        # Nothing about a model: the address itself is wrong (a custom URL saved without /v1, a gateway that
        # is down). The next route is asked, but the model is not written off as retired (`retired` below).
        raise ModelError(f"{name} has nothing at that address (404). Check its URL in Settings → AI providers.", **kw)
    # Out of credit: only on an explicit signal. Providers word rate limits and empty accounts alike ("exceeded
    # your current quota"), so the wording alone decides nothing.
    whole = body.lower()
    if r.status_code == 402 or any(k in whole for k in ("insufficient_quota", "billing_hard_limit", "billing_not_active",
                                                        "credit balance is too low", "payment required")):
        raise QuotaError(f"Your {name} account is out of credit. Top it up, or switch provider in Settings.", **kw)
    if r.status_code == 429:
        # A rate limit: this model is busy or over its limit for now, the account is fine. Rest it for as long
        # as the provider says (a header, or "retry in 34s" in the answer); daily limits rest for an hour.
        retry: float | None = None
        try:
            stated = (getattr(r, "headers", None) or {}).get("retry-after")
            retry = float(stated) if stated is not None else None
        except (TypeError, ValueError):
            pass
        if retry is None:
            m = re.search(r'"retrydelay":\s*"(\d+(?:\.\d+)?)s"', whole) or \
                re.search(r"(?:retry|try again) in (\d+(?:\.\d+)?)\s*s", whole)
            retry = float(m.group(1)) if m else 30.0
        if re.search(r"per ?day|daily", whole):
            retry = 3600.0
        raise RateLimitError(f"{name}'s limit for {model or 'this model'} is used up for now.",
                             retry_s=max(5.0, min(retry, 3600.0)), **kw)
    if r.status_code in (408, 409, 500, 502, 503, 504, 529):
        what = "is busy" if r.status_code in (529, 503) else "had a hiccup"
        raise RetryableError(f"{name} {what} ({r.status_code}). Trying again…", **kw)
    if r.status_code == 413:
        raise AIError(f"That was too long for {name} in one go.", **kw)
    raise AIError(f"{name} error {r.status_code}: {detail}", **kw)


def raise_for_answer(status: int, body: str, provider: str, model: str = "") -> None:
    """`raise_for` for an answer that did not arrive as an HTTP response: a refused socket handshake, an error
    event on a socket."""
    answer = types.SimpleNamespace(ok=status < 400, status_code=status, headers={}, text=body)
    raise_for(cast(requests.Response, answer), provider, model)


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


def post_events(url: str, body: dict, headers: dict, provider: str, model: str = "",
                timeout: float = 30) -> requests.Response:
    """POST for an answer that is streamed back as server-sent events; read it with `events`. Errors the
    provider reports before it starts writing are raised here, like any other request."""
    return request("POST", url, provider, model, timeout, json=body, headers={**headers, "Accept": "text/event-stream"},
                   stream=True)


def events(r: requests.Response, provider: str, model: str = "") -> Iterator[dict]:
    """The JSON objects of a server-sent event stream, each as soon as it arrives.

    Bytes are taken from the socket as they come (`iter_lines` would hold them back until its buffer fills,
    which is exactly the delay streaming is meant to remove)."""
    name = provider_display(provider)
    pending = b""
    try:
        for chunk in r.iter_content(chunk_size=None):
            pending += chunk
            *lines, pending = pending.split(b"\n")
            for raw in lines:
                line = raw.strip()
                if not line.startswith(b"data:"):
                    continue                                  # comments, event names, keep-alives
                data = line[5:].strip()
                if data == b"[DONE]":
                    return
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    if event.get("error"):
                        detail = _message_from_body(json.dumps(event))
                        raise RetryableError(f"{name} stopped while answering: {detail}", provider=provider,
                                             model=model)
                    yield event
    except requests.exceptions.Timeout as e:
        raise RetryableError(f"{name} took too long to answer.", provider=provider, model=model) from e
    except requests.exceptions.RequestException as e:
        raise RetryableError(f"{name} stopped while answering.", provider=provider, model=model) from e
    finally:
        r.close()


def provider_display(provider_id: str) -> str:
    try:
        from parrot.backend.ai.models.catalog import SPECS
        spec = SPECS.get(provider_id)
        return spec.name if spec else (provider_id or "The AI service")
    except Exception:
        return provider_id or "The AI service"
