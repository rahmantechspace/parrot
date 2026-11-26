"""One way of sending a request for every provider: optional settings adapt to what the model accepts.

Providers and models differ in the optional settings ("knobs") they take: a temperature, a reasoning or
thinking switch, a token-limit name, a prompt for speech recognition. Instead of knowing each provider's
rules in advance, Parrot sends its preferred request and, if the provider answers "400, I don't accept
that", drops the knob it complained about (or all optional ones), sends the bare request, and remembers the
lesson for that model. Nothing is ever sent just to test: it learns only from real requests.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from parrot.backend.ai.models import model_cache
from parrot.backend.ai.transport.errors import AIError, ModelError

log = logging.getLogger(__name__)


def _get(body: dict, path: str) -> tuple[dict | None, str]:
    """The dict that holds the last key of a dotted path ("generationConfig.thinkingConfig"), and that key."""
    node: Any = body
    parts = path.split(".")
    for p in parts[:-1]:
        node = node.get(p) if isinstance(node, dict) else None
        if node is None:
            return None, parts[-1]
    return (node if isinstance(node, dict) else None), parts[-1]


def _has(body: dict, path: str) -> bool:
    holder, key = _get(body, path)
    return holder is not None and key in holder


def without(body: dict, knobs, swap: dict | None = None) -> dict:
    """A copy of `body` with these optional knobs removed (a swapped knob moves its value to its other name)."""
    import copy
    out = copy.deepcopy(body)
    for path in knobs:
        holder, key = _get(out, path)
        if holder is None or key not in holder:
            continue
        value = holder.pop(key)
        other = (swap or {}).get(path)
        if other and other not in holder:
            holder[other] = value
    return out


def _named(message: str, knobs) -> list[str]:
    """The knobs an error message mentions ("Unsupported parameter: 'temperature'", "thinking level is not...")."""
    low = message.lower()
    hit = []
    for path in knobs:
        leaf = path.split(".")[-1]
        words = {leaf.lower(), re.sub(r"(?<!^)(?=[A-Z])", "_", leaf).lower(),
                 re.sub(r"(config|_config)$", "", leaf, flags=re.I).lower()}
        if any(w and w in low for w in words):
            hit.append(path)
    return hit


def send(call: Callable[[dict], Any], body: dict, knobs: list[str], provider: str, model: str,
         swap: dict | None = None) -> Any:
    """call(body) with the knobs this model is known to reject left out; on a 400 about a knob, drop it, try
    once more and remember. Any other error is raised unchanged."""
    known = [k for k in knobs if k in model_cache.quirks(provider, model)]
    first = without(body, known, swap) if known else body
    try:
        return call(first)
    except AIError as e:
        if getattr(e, "status", None) != 400 or isinstance(e, ModelError):
            raise
        left = [k for k in knobs if k not in known and _has(first, k)]
        if not left:
            raise
        drop = _named(str(e) + " " + getattr(e, "body", ""), left) or left
        try:
            result = call(without(first, drop, swap))
        except AIError:
            raise e from None                               # the knobs weren't the problem: the first error stands
        model_cache.add_quirks(provider, model, drop)
        log.info("%s:%s doesn't take %s; left out from now on", provider, model, ", ".join(drop))
        return result
