"""Read-aloud through OpenAI's Realtime API (a WebSocket): the voice models that replace /audio/speech.

    connect   wss://{host}/v1/realtime?model=...          Authorization: Bearer <key>
    <- session.created
    -> session.update            audio out only, 24 kHz PCM, the voice, the read-aloud instruction
    -> conversation.item.create  the text, as the user's message
    -> response.create
    <- response.output_audio.delta ...   base64 PCM
    <- response.done                     status and token counts

One connection per piece of text: nothing of an earlier sentence is in the conversation, so the model reads
and never replies. These are conversation models, so the instruction (prompts/speech.py) tells them to read
the message word for word; the transcript they send back is compared with the text, and a reading that is
clearly something else (an answer to the text instead of the text) is asked for once more.
"""

from __future__ import annotations

import base64
import difflib
import json
import logging
import re
import time

from parrot.backend.ai.providers.base import Usage
from parrot.backend.ai.transport import http
from parrot.backend.ai.transport.errors import AIError, NetworkError, RetryableError
from parrot.backend.prompts.speech import READ_ALOUD_SYSTEM

log = logging.getLogger(__name__)

RATE = 24000
MIME = f"audio/pcm;rate={RATE}"
VOICES = ("alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar")
MODEL = re.compile(r"(^|/)gpt-realtime-\d", re.I)          # the numbered generation; the unnumbered ones are retired
_STATUS = {"authentication_error": 401, "invalid_api_key": 401, "permission_error": 403, "not_found_error": 404,
           "model_not_found": 404, "insufficient_quota": 402, "rate_limit_error": 429, "rate_limit_exceeded": 429,
           "server_error": 500}


def is_realtime(model: str) -> bool:
    return bool(MODEL.search(model or ""))


def _url(base_url: str, model: str) -> str:
    base = re.sub(r"^http", "ws", base_url.rstrip("/"))
    return f"{base}/realtime?model={model}"


def _raise(error: dict, provider: str, model: str) -> None:
    """An error the server reported in an event -> the same AIError an HTTP answer would give."""
    status = _STATUS.get(str(error.get("code") or "")) or _STATUS.get(str(error.get("type") or "")) or 400
    http.raise_for_answer(status, json.dumps({"error": error}), provider, model)


def _words(s: str) -> list[str]:
    return re.sub(r"[^\w\s]+", " ", (s or "").lower()).split()


def reads_the_text(text: str, transcript: str) -> bool:
    """Is what was spoken the text itself? Loose on purpose: numbers and abbreviations are spoken differently
    from how they are written. Only a reading that shares almost nothing with the text fails."""
    want, got = _words(text), _words(transcript)
    if len(want) < 4 or not got:
        return True
    return difflib.SequenceMatcher(None, want, got, autojunk=False).ratio() >= 0.4


def _once(base_url: str, key: str, provider: str, model: str, text: str, voice: str,
          timeout: float) -> tuple[bytes, str, Usage]:
    import websocket  # websocket-client

    name = http.provider_display(provider)
    deadline = time.time() + timeout
    try:
        ws = websocket.create_connection(_url(base_url, model), header=[f"Authorization: Bearer {key}"],
                                         timeout=min(8.0, timeout))
    except websocket.WebSocketBadStatusException as e:
        body = e.resp_body.decode("utf-8", "replace") if isinstance(e.resp_body, bytes) else str(e.resp_body or "")
        http.raise_for_answer(int(e.status_code or 400), body, provider, model)
        raise AIError(f"{name} refused the voice connection.", provider=provider, model=model) from e
    except (OSError, websocket.WebSocketException) as e:           # timeouts included
        raise NetworkError(f"Can't reach {name}. Check your internet connection.", provider=provider,
                           model=model) from e
    pcm = bytearray()
    transcript = ""
    usage = Usage(characters=len(text))
    try:
        def send(event: dict) -> None:
            ws.send(json.dumps(event))

        sent = False
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise RetryableError(f"{name} took too long to answer.", provider=provider, model=model)
            ws.settimeout(left)
            raw = ws.recv()
            if not raw:
                raise RetryableError(f"{name} closed the voice connection early.", provider=provider, model=model)
            event = json.loads(raw)
            kind = event.get("type")
            if kind == "session.created" and not sent:
                sent = True
                send({"type": "session.update", "session": {
                    "type": "realtime", "output_modalities": ["audio"], "instructions": READ_ALOUD_SYSTEM,
                    "audio": {"output": {"format": {"type": "audio/pcm", "rate": RATE}, "voice": voice}}}})
                send({"type": "conversation.item.create", "item": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
                send({"type": "response.create", "response": {"output_modalities": ["audio"]}})
            elif kind == "response.output_audio.delta":
                pcm += base64.b64decode(event.get("delta") or "")
            elif kind == "response.output_audio_transcript.done":
                transcript = str(event.get("transcript") or "")
            elif kind == "error":
                _raise(event.get("error") or {}, provider, model)
            elif kind == "response.done":
                response = event.get("response") or {}
                u = response.get("usage") or {}
                usage.input_tokens = int(u.get("input_tokens") or 0)
                usage.output_tokens = int(u.get("output_tokens") or 0)
                if response.get("status") != "completed":
                    details = response.get("status_details") or {}
                    if details.get("error"):
                        _raise(details["error"], provider, model)
                    raise RetryableError(f"{name} did not finish reading ({details.get('reason') or 'no reason given'}).",
                                         provider=provider, model=model)
                break
    except (websocket.WebSocketTimeoutException, TimeoutError) as e:
        raise RetryableError(f"{name} took too long to answer.", provider=provider, model=model) from e
    except (OSError, websocket.WebSocketException, ValueError) as e:
        raise RetryableError(f"The voice connection to {name} broke off.", provider=provider, model=model) from e
    finally:
        try:
            ws.close()
        except Exception:
            log.debug("closing the voice connection failed", exc_info=True)
    if not pcm:
        raise RetryableError(f"{name} sent no audio.", provider=provider, model=model)
    return bytes(pcm), transcript, usage


def speak(base_url: str, key: str, provider: str, model: str, text: str, voice: str,
          timeout: float = 30) -> tuple[bytes, str]:
    """-> (24 kHz 16-bit mono PCM, mime type)."""
    t0 = time.perf_counter()
    pcm, transcript, usage = _once(base_url, key, provider, model, text, voice, timeout)
    if not reads_the_text(text, transcript):
        log.warning("%s:%s said something other than the text (%d words for %d); asking once more", provider, model,
                    len(_words(transcript)), len(_words(text)))
        left = timeout - (time.perf_counter() - t0)
        if left > 3:
            again, transcript2, usage = _once(base_url, key, provider, model, text, voice, left)
            if reads_the_text(text, transcript2):
                pcm = again
            else:
                raise RetryableError(f"{http.provider_display(provider)}'s voice did not read the text as written.",
                                     provider=provider, model=model)
    log.info("realtime voice %s:%s: %d characters -> %.1fs of audio in %.1fs (%d tokens in, %d out)", provider, model,
             len(text), len(pcm) / 2 / RATE, time.perf_counter() - t0, usage.input_tokens, usage.output_tokens)
    return pcm, MIME
