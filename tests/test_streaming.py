"""Answers that arrive while they are written: the event reader, each provider's stream, the router's
one-answer-at-a-time rule, and the card that shows the words as they come."""
import json
import types

import pytest
import requests

from parrot.backend.ai.models import catalog, model_cache
from parrot.backend.ai.providers.base import Message
from parrot.backend.ai.router import AIRouter, Route, _LiveText
from parrot.backend.ai.transport import http
from parrot.backend.ai.transport.errors import AIError, ModelError, RefusalError, RetryableError


@pytest.fixture(autouse=True)
def _own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    model_cache._last_note.clear()


class _Stream:
    """A streamed HTTP answer: `chunks` are the byte blocks as the network would deliver them."""

    ok, status_code, headers = True, 200, {}

    def __init__(self, chunks, fail=None):
        self.chunks, self.fail, self.closed = chunks, fail, False

    def iter_content(self, chunk_size=None):
        yield from self.chunks
        if self.fail:
            raise self.fail

    def close(self):
        self.closed = True


def _sse(*events):
    return b"".join(b"data: " + (e if isinstance(e, bytes) else json.dumps(e).encode()) + b"\n\n" for e in events)


def _capture(monkeypatch, answer):
    """Route http.request to `answer(method, url, kwargs)`; -> the list of requests made."""
    sent = []

    def request(method, url, provider, model="", timeout=30, **kw):
        sent.append(types.SimpleNamespace(method=method, url=url, **kw))
        return answer(method, url, kw)
    monkeypatch.setattr(http, "request", request)
    return sent


# ----------------------------------------------------------------------------- reading the event stream
def test_events_are_read_whole_however_the_network_cuts_them():
    data = _sse({"n": 1}, {"n": 2}) + b": keep-alive\n\nevent: note\ndata: not json\n\n" + _sse({"n": 3}, b"[DONE]",
                                                                                            {"n": 4})
    for size in (1, 7, len(data)):
        r = _Stream([data[i:i + size] for i in range(0, len(data), size)])
        assert [e["n"] for e in http.events(r, "openai", "m")] == [1, 2, 3]       # nothing after [DONE]
        assert r.closed


def test_a_stream_that_breaks_or_reports_an_error_can_be_retried():
    broken = _Stream([_sse({"n": 1})], fail=requests.exceptions.ChunkedEncodingError("cut"))
    with pytest.raises(RetryableError):
        list(http.events(broken, "openai", "m"))
    assert broken.closed
    with pytest.raises(RetryableError, match="overloaded"):
        list(http.events(_Stream([_sse({"error": {"message": "overloaded"}})]), "openai", "m"))
    with pytest.raises(RetryableError, match="too long"):
        list(http.events(_Stream([], fail=requests.exceptions.ReadTimeout()), "openai", "m"))


# ----------------------------------------------------------------------------- providers
def test_openai_style_answers_arrive_piece_by_piece(monkeypatch):
    sent = _capture(monkeypatch, lambda *_: _Stream([_sse(
        {"choices": [{"delta": {"role": "assistant"}}]},
        {"choices": [{"delta": {"content": "Hello"}}]},
        {"choices": [{"delta": {"content": [{"type": "text", "text": " there"}]}}]},
        {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
        b"[DONE]")]))
    pieces = []
    p = catalog.build(catalog.SPECS["groq"], "gsk_key")
    res = p.chat_stream("llama-3.3-70b-versatile", "system", [Message("user", "hi")], pieces.append)
    assert pieces == ["Hello", " there"] and res.text == "Hello there"
    assert (res.usage.input_tokens, res.usage.output_tokens) == (7, 2)
    body = sent[0].json
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True} and sent[0].stream is True
    assert sent[0].url.endswith("/chat/completions")


def test_a_server_without_stream_options_is_asked_again_without_them(monkeypatch):
    def answer(method, url, kw):
        if "stream_options" in kw["json"]:
            raise AIError("Unknown parameter: stream_options", status=400)
        return _Stream([_sse({"choices": [{"delta": {"content": "ok"}}]})])
    sent = _capture(monkeypatch, answer)
    p = catalog.build(catalog.SPECS["custom"], None, "http://localhost:9/v1")
    assert p.chat_stream("m", "", [Message("user", "hi")], lambda _: None).text == "ok"
    assert p.chat_stream("m", "", [Message("user", "hi")], lambda _: None).text == "ok"
    assert len(sent) == 3 and "stream_options" not in sent[2].json          # learned: asked once the second time


def test_openai_reasoning_models_are_told_not_to_think_long(monkeypatch):
    sent = _capture(monkeypatch, lambda *_: _Stream([_sse({"choices": [{"delta": {"content": "x"}}]})]))
    p = catalog.build(catalog.SPECS["openai"], "sk-key")
    for model, job, effort in (("gpt-6-luna", "polish", "low"), ("gpt-6.1-terra", "command", "low"),
                               ("gpt-5-mini", "polish", "minimal"), ("gpt-4.1-mini", "polish", None)):
        p.chat_stream(model, "", [Message("user", "hi")], lambda _: None, job=job)
        assert sent[-1].json.get("reasoning_effort") == effort, model


def test_gemini_answers_arrive_piece_by_piece_without_the_thinking(monkeypatch):
    def part(text, **extra):
        return {"candidates": [{"content": {"parts": [{"text": text, **extra}]}}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": len(text)}}
    sent = _capture(monkeypatch, lambda *_: _Stream([_sse(part("planning", thought=True), part("Namaste"),
                                                         part(", world"))]))
    pieces = []
    p = catalog.build(catalog.SPECS["gemini"], "AIza-key")
    res = p.chat_stream("gemini-flash-latest", "sys", [Message("user", "hi")], pieces.append)
    assert pieces == ["Namaste", ", world"] and res.text == "Namaste, world"
    assert res.usage.output_tokens == len(", world")                         # the last event's totals
    assert sent[0].url.endswith("/models/gemini-flash-latest:streamGenerateContent?alt=sse")
    assert sent[0].json["systemInstruction"] == {"parts": [{"text": "sys"}]}


def test_gemini_refusing_mid_stream_is_a_refusal(monkeypatch):
    _capture(monkeypatch, lambda *_: _Stream([_sse({"promptFeedback": {"blockReason": "SAFETY"}})]))
    with pytest.raises(RefusalError):
        catalog.build(catalog.SPECS["gemini"], "AIza-key").chat_stream("gemini-flash-latest", "", [Message("user", "x")],
                                                                      lambda _: None)


def test_a_provider_without_streaming_answers_in_one_piece():
    from parrot.backend.ai.providers.base import ChatResult, Provider

    class Plain(Provider):
        def chat(self, model, system, messages, max_tokens=2000, timeout=45, job="command"):
            return ChatResult("All at once.", model, self.id)
    pieces = []
    res = Plain(catalog.SPECS["custom"]).chat_stream("m", "", [Message("user", "hi")], pieces.append)
    assert pieces == ["All at once."] and res.text == "All at once."


# ----------------------------------------------------------------------------- Grok speech
def test_grok_transcribes_and_speaks_through_its_own_endpoints(monkeypatch):
    def answer(method, url, kw):
        if url.endswith("/stt"):
            return types.SimpleNamespace(json=lambda: {"text": " hello parrot ", "language": "en", "duration": 1.0})
        return types.SimpleNamespace(content=b"\x01\x00" * 10, headers={"Content-Type": "audio/pcm"})
    sent = _capture(monkeypatch, answer)
    p = catalog.build(catalog.SPECS["xai"], "xai-key")
    wav = b"RIFF" + b"\x00" * 40 + b"\x00" * 32000
    res = p.transcribe(wav, "grok-voice-transcribe-2.0", language_code="en")
    assert res.text == "hello parrot" and res.usage.audio_seconds == pytest.approx(1.0)
    assert sent[0].url == "https://api.x.ai/v1/stt"
    assert [name for name, _ in sent[0].files] == ["language", "file"]         # the file goes last
    assert sent[0].headers == {"Authorization": "Bearer xai-key"}

    audio, mime = p.speak("Hi there", "grok-tts", voice="nova", speed=3.0)
    assert sent[1].url == "https://api.x.ai/v1/tts"
    assert sent[1].json == {"text": "Hi there", "voice_id": "eve", "language": "auto", "speed": 1.5,
                            "output_format": {"codec": "pcm", "sample_rate": 24000}}
    from parrot.backend.voice.tts.audio_codec import decode_audio
    pcm, rate = decode_audio(audio, mime)
    assert rate == 24000 and pcm.size == 10


def test_grok_is_a_full_voice_provider_and_lists_its_speech_models(monkeypatch):
    spec = catalog.SPECS["xai"]
    assert {"stt", "tts", "polish", "command", "vision"} <= spec.jobs
    _capture(monkeypatch, lambda *_: types.SimpleNamespace(json=lambda: {"data": [{"id": "grok-4-fast-non-reasoning"}]}))
    models = {m.id: m.jobs for m in catalog.build(spec, "xai-key").list_models()}
    assert models["grok-voice-transcribe-2.0"] == {"stt"} and models["grok-tts"] == {"tts"}
    assert "polish" in models["grok-4-fast-non-reasoning"]


def test_voices_carry_over_between_all_three_voice_providers():
    from parrot.backend.voice.tts.audio_codec import voice_for, voices_for
    assert voices_for("xai") == ("eve", "ara", "rex", "sal", "leo")
    assert voice_for("xai", "rex") == "rex" and voice_for("xai", "onyx") == "rex"
    assert voice_for("xai", "Fenrir") == "rex"                     # Gemini's deep voice -> Grok's
    assert voice_for("gemini", "rex") in voices_for("gemini")
    assert voice_for("openai", "eve") in voices_for("openai")
    assert voice_for("xai", None) == "eve" and voice_for("xai", "???") == "eve"


def test_the_voice_providers_come_first():
    for seq in (catalog.ORDER, catalog.ONBOARDING, catalog.GROUPS["main"]):
        assert seq[:3] == ["gemini", "openai", "xai"]
    for pid in catalog.ORDER[:3]:
        assert {"stt", "polish", "command", "vision", "tts"} <= catalog.SPECS[pid].jobs


def test_speech_to_speech_models_are_not_offered_for_file_requests():
    from parrot.backend.ai.providers.openai_compat import classify_model
    for model in ("gpt-live-transcribe", "gpt-realtime-whisper", "gpt-live-1.1", "gpt-realtime-mini"):
        assert classify_model(model) == frozenset(), model
    assert classify_model("gpt-realtime-2.1-mini") == {"tts"}        # the one job it has here: reading aloud
    assert classify_model("gpt-transcribe") == {"stt"}


# ----------------------------------------------------------------------------- the router shows one answer
def test_live_text_reports_the_whole_answer_so_far():
    seen = []
    live = _LiveText(seen.append)

    def attempt(write):
        for piece in ("One", " two", " three"):
            write(piece)
        return "done"
    assert live.attempt(attempt) == "done"
    assert seen == ["One", "One two", "One two three"]


def test_live_text_starts_again_after_a_failed_attempt_and_stops_when_closed():
    seen = []
    live = _LiveText(seen.append)

    def failing(write):
        write("Half an ans")
        raise RetryableError("cut off")
    with pytest.raises(RetryableError):
        live.attempt(failing)
    writers = []
    live.attempt(lambda write: (write("Full"), write(" answer"), writers.append(write)))
    assert seen == ["Half an ans", "Full", "Full answer"]            # the second attempt replaces the first
    live.close()
    writers[0](" and a late piece")
    assert seen[-1] == "Full answer"


def test_live_text_ignores_a_second_route_writing_at_the_same_time():
    seen = []
    live = _LiveText(seen.append)
    held = {}
    live.attempt(lambda write: (write("First"), held.setdefault("first", write)))
    live.attempt(lambda write: write("Second route"))                # the first still holds the stream
    held["first"](" route")
    assert seen == ["First", "First route"]


class _Settings(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def test_a_streamed_answer_fails_over_like_any_other(monkeypatch):
    from parrot import secrets
    monkeypatch.setattr(secrets, "get_key", lambda pid: "key")
    router = AIRouter(_Settings(providers={"openai": {"enabled": True}, "gemini": {"enabled": True}},
                                provider_order=["openai", "gemini"]))
    monkeypatch.setattr(router, "chain", lambda job: [Route("openai", "gone"), Route("gemini", "g")])

    class P:
        def __init__(self, pid):
            self.id = pid

        def chat_stream(self, model, system, messages, on_text, max_tokens, timeout, job):
            from parrot.backend.ai.providers.base import ChatResult
            if self.id == "openai":
                raise ModelError("retired", status=404, provider="openai", model=model)
            on_text("Hi")
            on_text(" there")
            return ChatResult("Hi there", model, self.id)
    monkeypatch.setattr(router, "provider", lambda pid: P(pid))
    seen = []
    assert router.chat("polish", "sys", "user", on_text=seen.append) == "Hi there"
    assert seen == ["Hi", "Hi there"] and router.last_route["polish"] == "gemini:g"


# ----------------------------------------------------------------------------- the assistant and the card
def test_the_assistant_shows_a_streamed_answer_as_it_will_finally_look():
    from parrot.backend.core.assistant import AssistantSession

    class AI:
        def chat(self, model, system, user, max_tokens=700, timeout=30.0, on_text=None):
            on_text("## Title\nIt is 5")
            on_text("## Title\nIt is 5 \u2014 really.")
            return "## Title\nIt is 5 \u2014 really."
    seen = []
    answer = AssistantSession(AI(), "m").ask("What is 2 + 3?", on_text=seen.append)
    assert seen[0] == "Title\nIt is 5" and seen[-1] == answer and "\u2014" not in answer


def test_the_card_grows_with_the_answer_and_then_gets_its_buttons(qapp):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QPushButton

    from parrot.frontend.answercard import AnswerCard
    app = types.SimpleNamespace(controller=types.SimpleNamespace(stop_speaking=lambda: None))
    c = AnswerCard(app)
    c.set_anchor(QPoint(300, 300), "left")
    c.show_writing("too early")                         # nothing was asked: ignored
    assert c.state == "idle"
    c.show_thinking("Why is the sky blue?", "Chrome")
    c.show_writing("Because")
    view, short = c._view, c.height()
    assert c.state == "writing"
    c.show_writing("Because the air scatters blue light more than red.\n\n" + "More. " * 80)
    assert c._view is view and c.height() > short       # same view, grown in place
    c.show_answer("Because the air scatters blue light.")
    assert c.state == "answer" and {b.text().strip() for b in c.findChildren(QPushButton)} >= {"Copy", "Insert"}
    c.show_writing("a late piece")                      # the answer is final: ignored
    assert c.answer == "Because the air scatters blue light."


def test_a_question_is_answered_on_the_card_while_the_answer_is_written(ctrl):
    import time

    from parrot.apps import AppContext
    ctrl.plat.selected = "Month\tSales\nApril\t112"
    ctrl.router.command = "April had the highest sales, at 112."
    ctrl.assistant.ai.router = ctrl.router
    ctrl._run_command("which month had the highest sales?", None, AppContext(process="chrome.exe", title="Numbers"),
                      1.0, time.perf_counter())
    shown = [(e[0], e[1]) for e in ctrl.ui.events if e[0] in ("answer_writing", "answer")]
    assert shown[0] == ("answer_writing", "April had the high")              # the first words, at once
    assert shown[-1] == ("answer", "April had the highest sales, at 112.")   # then the finished answer
