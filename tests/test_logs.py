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
    logging.getLogger("parrot.frontend.notch").info("shown")
    logging.getLogger("parrot.backend.core.controller").debug("not written at the normal level")
    line, second = read().strip().splitlines()
    assert " frontend.notch " in second
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} INFO    ai\.router +\[MainThread\] benched openai:gone",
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
        if f.name in ("app.py", "logs.py"):                 # app.py: the PARROT_DEBUG-only self-tests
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
