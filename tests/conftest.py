import os
import sys
import tempfile

# Keep tests away from the user's real data folder and keychain.
os.environ["PARROT_DATA_DIR"] = tempfile.mkdtemp(prefix="parrot-test-")
os.environ["PARROT_NO_KEYRING"] = "1"
os.environ["PARROT_NO_MODEL_REFRESH"] = "1"          # never call providers' APIs from tests
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import numpy as np
import pytest

SR = 16000


def tone(seconds, amp=0.2, freq=220.0, seed=0):
    """Speech-like signal: a harmonic tone with some noise."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(SR * seconds)) / SR
    sig = amp * (np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(2 * np.pi * 2 * freq * t)) / 1.5
    sig += rng.normal(0, amp * 0.05, t.size)
    return (sig * 32767).astype(np.int16)


def silence(seconds, noise=0.001, seed=1):
    rng = np.random.default_rng(seed)
    return (rng.normal(0, noise, int(SR * seconds)) * 32767).astype(np.int16)


def chunks(samples, size=800):
    for i in range(0, samples.size, size):
        yield samples[i:i + size]


@pytest.fixture(autouse=True)
def _silent(monkeypatch):
    """No test may make a sound on the developer's machine."""
    import sounddevice
    monkeypatch.setattr(sounddevice, "play", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _yes_to_questions(monkeypatch):
    """No test may open a real "are you sure?" window (it would wait for a click for ever)."""
    from parrot.frontend import widgets
    monkeypatch.setattr(widgets, "confirm", lambda parent, title, question: True)


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch):
    """No test may press a real key or paste into whatever app is in front on the developer's machine."""
    if sys.platform == "darwin":
        import Quartz
        monkeypatch.setattr(Quartz, "CGEventPost", lambda *a, **k: None)
    elif sys.platform == "win32":
        from parrot.backend.platform.windows import input as win_input
        monkeypatch.setattr(win_input, "_send", lambda inputs: True)


@pytest.fixture
def audio_helpers():
    return {"tone": tone, "silence": silence, "chunks": chunks}


@pytest.fixture
def ctx():
    """Build an AppContext quickly: ctx("outlook.exe", "Inbox")."""
    from parrot.apps import AppContext

    def make(process="", title="", bundle_id=""):
        return AppContext(process=process, title=title, bundle_id=bundle_id)
    return make


@pytest.fixture
def ctrl(tmp_path, monkeypatch):
    """A real Controller wired to a fake platform, a fake AI router and a recording UI."""
    sys.path.insert(0, os.path.dirname(__file__))
    from fakes import FakePlatform, FakeRecorder, FakeRouter, RecordingUI
    from parrot import config
    from parrot.backend.core import controller as core
    from parrot.backend.core import rules as app_rules
    from parrot.backend.core import state
    paths = config.Paths(tmp_path)
    settings, personas, memory, history = config.load_all(paths)
    settings.data["onboarded"] = True
    plat = FakePlatform()
    c = core.Controller(settings, personas, memory, history, paths, RecordingUI(), plat)
    c.router = FakeRouter()
    c.recorder = FakeRecorder()
    c.rules = app_rules.AppRules(tmp_path / "rules.json")
    c.plat = plat
    c.cues = []
    monkeypatch.setattr(state, "play_cue", lambda name, style="": c.cues.append(name))
    return c
