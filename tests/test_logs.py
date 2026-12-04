"""The log: readable lines that name where they came from, and none of the user's words unless asked."""
import logging
import re

import pytest

from parrot import logs


@pytest.fixture
def parrot_log(tmp_path, monkeypatch):
    """Logging set up on a fresh file, undone afterwards. -> (file, read())"""
    root = logging.getLogger(logs.ROOT)
    before, level = list(root.handlers), root.level
    root.handlers.clear()
    monkeypatch.delenv("PARROT_DEBUG", raising=False)
    path = tmp_path / "parrot.log"

    def read() -> str:
        for h in root.handlers:
            h.flush()
        return path.read_text(encoding="utf-8")
    yield path, read
    for h in root.handlers:
        h.close()
    root.handlers[:] = before
    root.setLevel(level)


def test_a_line_says_when_how_bad_where_and_what(parrot_log):
    path, read = parrot_log
    logs.setup(path)
    logging.getLogger("parrot.backend.ai.router").info("benched %s", "openai:gone")
    logging.getLogger("parrot.frontend.parrot.notch").info("shown")
    logging.getLogger("parrot.backend.core.controller").debug("not written at the normal level")
    line, second = read().strip().splitlines()
    assert " frontend.parrot.notch " in second
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} INFO    ai\.router +\[MainThread\] - benched openai:gone",
                        line), line


def test_setting_up_twice_writes_each_line_once(parrot_log):
    path, read = parrot_log
    logs.setup(path)
    logs.setup(path)
    logging.getLogger("parrot.app").warning("once")
    assert read().count("once") == 1


def test_what_the_user_said_is_logged_as_a_size(monkeypatch):
    monkeypatch.delenv("PARROT_DEBUG", raising=False)
    assert logs.said("my password is tiger") == "<4 words>"
    assert logs.said("hello") == "<1 word>" and logs.said("") == "<0 words>" and logs.said(None) == "<0 words>"
    monkeypatch.setenv("PARROT_DEBUG", "1")
    assert logs.said("my password is tiger", 11) == "'my password'"


def test_no_module_writes_the_users_words_into_the_log():
    """Speech, selections and names go through logs.said(); nothing formats them with %r at INFO or above."""
    import pathlib

    import parrot
    src = pathlib.Path(parrot.__file__).parent
    offenders = []
    for f in src.rglob("*.py"):
        if f.name in ("debug.py", "logs.py"):               # debug.py: the PARROT_DEBUG-only self-tests
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"log\.(info|warning|error)\(.*%r", line):
                offenders.append(f"{f.relative_to(src)}:{n}")
    assert offenders == []


def test_every_module_logs_under_its_own_name():
    import pathlib

    import parrot
    src = pathlib.Path(parrot.__file__).parent
    shared = [str(f.relative_to(src)) for f in src.rglob("*.py")
              if 'getLogger("parrot")' in f.read_text(encoding="utf-8")]
    assert shared == []


def test_no_failure_is_swallowed_without_a_word():
    """Catching everything and doing nothing hides faults. Such a handler either logs (at DEBUG, with the
    traceback) or says on the same line why silence is right there."""
    import pathlib

    import parrot
    src = pathlib.Path(parrot.__file__).parent
    silent = []
    for f in src.rglob("*.py"):
        lines = f.read_text(encoding="utf-8").splitlines()
        for n, line in enumerate(lines[:-1], 1):
            if re.match(r"\s*except( (Base)?Exception)?( as \w+)?:", line) and re.fullmatch(r"\s*pass\s*", lines[n]):
                silent.append(f"{f.relative_to(src)}:{n}")
    assert silent == []


# ----------------------------------------------------------------------------- sessions
def test_every_line_of_a_session_carries_its_number_on_any_thread(parrot_log):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    path, read = parrot_log
    logs.setup(path)
    log = logging.getLogger("parrot.backend.core.controller")
    pool = ThreadPoolExecutor(1, thread_name_prefix="llm")

    def process():
        log.info("transcript ready")
        pool.submit(logs.carry(lambda: log.info("asked the model"))).result()
        t = threading.Thread(target=logs.carry(lambda: log.info("reading aloud")), name="tts")
        t.start()
        t.join()
    worker = threading.Thread(target=logs.in_session(17, process), name="process")
    worker.start()
    worker.join()
    pool.submit(lambda: log.info("a later job on the same pool thread")).result()
    log.info("outside any session")
    lines = read().strip().splitlines()
    assert [("] s17 " in line) for line in lines] == [True, True, True, False, False]
    assert "[llm_0] s17 asked the model" in lines[1] and "[tts] s17 reading aloud" in lines[2]
    assert "[llm_0] - a later job" in lines[3]              # the session does not stick to a pool thread


def test_sessions_nest_and_end(monkeypatch):
    assert logs.current_session() == ""
    with logs.session(3):
        assert logs.current_session() == "s3"
        with logs.session("s9"):
            assert logs.current_session() == "s9"
        assert logs.current_session() == "s3"
    assert logs.current_session() == ""


def test_a_dictation_ends_with_one_line_saying_ok_or_what_failed(ctrl, caplog, monkeypatch):
    import time

    import numpy as np

    from parrot.apps import AppContext
    from parrot.backend.ai import AIError
    speech = (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16)
    ctrl.router.transcript = "hello there"
    with caplog.at_level(logging.INFO, logger="parrot"):
        ctrl._process(speech, "dictate", AppContext(process="notepad.exe"), None, time.perf_counter(), 5)
        assert [r.getMessage()[:17] for r in caplog.records if "session ended" in r.getMessage()] == ["session ended: ok"]
        caplog.clear()

        def broken(*a, **k):
            raise AIError("the model is on fire", provider="openai", model="gpt-x")
        monkeypatch.setattr(ctrl.router, "transcribe", broken)
        ctrl._process(speech, "dictate", AppContext(process="notepad.exe"), None, time.perf_counter(), 7)
    ended = [r for r in caplog.records if "session ended" in r.getMessage()]
    assert len(ended) == 1 and ended[0].levelname == "WARNING"
    assert "FAILED" in ended[0].getMessage() and "openai:gpt-x" in ended[0].getMessage()


def test_only_debug_1_puts_words_in_the_log(monkeypatch):
    from parrot import logs
    for value in ("0", "false", "no", "", "true"):
        monkeypatch.setenv("PARROT_DEBUG", value)
        assert logs.said("my secret words") == "<3 words>", value
    monkeypatch.setenv("PARROT_DEBUG", "1")
    assert "secret" in logs.said("my secret words")
