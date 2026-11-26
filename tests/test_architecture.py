"""The structure the code is meant to keep. These fail when a change mixes the layers again."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "parrot"


def _sources(folder: str):
    return [(p, p.read_text(encoding="utf-8")) for p in sorted((SRC / folder).rglob("*.py"))]


def test_the_backend_never_reaches_into_the_frontend():
    bad = [str(p.relative_to(SRC)) for p, s in _sources("backend") if re.search(r"parrot\.frontend", s)]
    assert bad == []


def test_only_the_os_layer_of_the_backend_uses_qt():
    bad = [str(p.relative_to(SRC)) for p, s in _sources("backend")
           if "PySide6" in s and "platform" not in p.relative_to(SRC).parts]
    assert bad == []


def test_the_frontend_asks_the_controller_not_the_services_behind_it():
    inner = re.compile(r"parrot\.backend\.(ai\.providers|ai\.transport|ai\.router|platform\.(macos|windows)|voice\.stt)")
    bad = [f"{p.relative_to(SRC)}: {m.group(0)}" for p, s in _sources("frontend") for m in [inner.search(s)] if m]
    assert bad == []


def test_every_instruction_to_an_ai_model_lives_in_the_prompts_package():
    opener = re.compile(r"""["'](You are |You edit |You route |You draft |You transform |Summarize this transcript|Extract a )""")
    bad = [str(p.relative_to(SRC)) for p, s in _sources("") if "prompts" not in p.parts and opener.search(s)]
    assert bad == []


def test_only_the_storage_package_opens_the_database_or_swaps_files():
    bad = [str(p.relative_to(SRC)) for p, s in _sources("")
           if "storage" not in p.parts and re.search(r"sqlite3\.connect|os\.replace\(|\.with_suffix\(\"\.tmp\"\)", s)]
    assert bad == []
