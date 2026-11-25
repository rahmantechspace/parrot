"""AI errors, shared by every provider. Messages are written for the user (they appear in the parrot's bubble)."""

from __future__ import annotations


class AIError(Exception):
    """Something went wrong with an AI request. `str(e)` is safe to show to the user."""

    retryable = False
    network = False
    status: int | None = None
    provider: str = ""
    model: str = ""

    def __init__(self, message: str, *, status: int | None = None, provider: str = "", model: str = "",
                 body: str = ""):
        super().__init__(message)
        self.status = status
        self.provider = provider
        self.model = model
        self.body = body[:500] if body else ""


class RetryableError(AIError):
    """Timeouts, 429 rate limits, 5xx: worth retrying (with backoff) or trying another model."""
    retryable = True


class RateLimitError(RetryableError):
    """This model's rate limit (per minute or per day, e.g. a free tier) is used up for now: try another model
    and come back to this one after `retry_s` seconds. The account itself is fine."""

    def __init__(self, message: str, *, retry_s: float = 60.0, **kw):
        super().__init__(message, **kw)
        self.retry_s = float(retry_s)


class NetworkError(RetryableError):
    """The provider can't be reached at all (offline, DNS, proxy, firewall)."""
    network = True


class AuthError(AIError):
    """The key is missing, wrong or not allowed to use this model."""


class QuotaError(AIError):
    """The account is out of credit / over its plan: other models of this provider won't work either."""


class ModelError(AIError):
    """This model doesn't exist or doesn't support this request: try another model."""


class RefusalError(AIError):
    """The model declined the request (safety)."""


def is_model_problem(e: Exception) -> bool:
    """Should the router skip this model for a while and try the next one?"""
    return isinstance(e, (ModelError, QuotaError, AuthError, RefusalError)) or (
        isinstance(e, RetryableError) and not isinstance(e, NetworkError))
