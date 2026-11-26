"""Test doubles: a platform that records what Parrot would type/press, an AI router with canned answers, and a
UI bridge that records what the user would see. No microphone, network, hotkeys or windows involved."""

from __future__ import annotations

import time

import numpy as np

from parrot.apps import AppContext
from parrot.backend.platform.base import HotkeyBackend, InsertResult, Platform
from parrot.backend.platform.hotkeys import HotkeyError, parse_combo


class FakeHotkeys(HotkeyBackend):
    def __init__(self):
        self.registered: dict = {}
        self.on_down = self.on_up = None

    def start(self, on_down, on_up):
        self.on_down, self.on_up = on_down, on_up

    def register(self, name, combo, allow_bare=False):
        try:
            parse_combo(combo, allow_bare=allow_bare)
        except HotkeyError as e:
            return str(e)
        self.registered[name] = combo
        return None

    def unregister(self, name):
        self.registered.pop(name, None)


class FakePlatform(Platform):
    name = "fake"

    def __init__(self):
        self.hk = FakeHotkeys()
        self.ctx = AppContext(process="notepad.exe", title="Untitled")
        self.inserted: list[str] = []
        self.keys: list[str] = []
        self.selected = ""
        self.clipboard = None
        self.insert_result = InsertResult.OK
        self.captures = []
        self.opened: list[str] = []
        self.mic_busy = False

    def hotkeys(self):
        return self.hk

    def foreground(self):
        return self.ctx

    def insert_text(self, text, restore=True, verify=True, ctx=None):
        self.inserted.append(text)
        return self.insert_result

    def get_selected_text(self):
        return self.selected

    def get_clipboard(self):
        return self.clipboard

    def set_clipboard(self, text, html=None):
        self.clipboard = text
        return True

    def send_key_action(self, action):
        self.keys.append(action)
        return True

    def paste_plain(self, text):
        self.inserted.append(text)
        return True

    def type_text(self, text):
        self.inserted.append(text)
        return True

    def capture_window(self, ctx, max_side=1600):
        self.captures.append(ctx)
        from PIL import Image
        return Image.new("RGB", (40, 30), "white")

    def mic_busy_elsewhere(self):
        return self.mic_busy

    def open_url(self, url):
        self.opened.append(url)
        return True

    def open_app(self, name):
        if name.lower() in ("slack", "notes"):
            self.opened.append("app:" + name)
            return True
        return False

    def open_file(self, path):
        self.opened.append(str(path))
        return True

    def user_full_name(self):
        return "Test User"


class FakeRouter:
    """Stands in for AIRouter: canned answers per job, and a log of every call."""

    def __init__(self, transcript="", polish=None, command="Done.", can=True):
        self.transcript = transcript
        self.polish = polish                 # None: echo the transcript back
        self.command = command
        self._can = can
        self.calls: list[tuple] = []
        self.json_reply: dict = {}

    def can(self, job):
        return self._can

    def describe(self, job):
        return "Fake · model"

    def configured(self):
        return ["openai"]

    def is_configured(self, pid):
        from parrot import secrets
        return bool(secrets.get_key(pid))        # as the real router: connected once a key is saved

    def default_provider(self):
        return None

    def able(self, job):
        return ["openai"]

    def job_override(self, job):
        return None

    def chain(self, job):
        from parrot.backend.ai.router import Route
        return [Route("openai", "fake-model")]

    def default_model(self, pid, job):
        return "fake-model"

    def transcribe(self, wav, language_hint=None, language_codes=None, timeout=30):
        self.calls.append(("stt", language_hint))
        return self.transcript

    last_route: dict = {}

    def chat(self, job, system, user, max_tokens=2000, timeout=45, history=None, image=None, on_text=None):
        self.calls.append((job, system, user, image is not None))
        if on_text is not None:                  # streamed like the real router: the answer so far, twice
            half = len(self.command) // 2
            on_text(self.command[:half])
            on_text(self.command)
        return self.command

    def chat_hedged(self, job, system, user, max_tokens=2000, timeout=25, hedge=True):
        self.calls.append((job, system, user, False))
        if self.polish is not None:
            return self.polish, "fake:polish"
        return user.replace("<transcript>", "").replace("</transcript>", "").strip(), "fake:polish"

    def chat_json(self, job, system, user, timeout=30):
        self.calls.append((job, system, user, False))
        return dict(self.json_reply)

    def warm(self, idle_s=25.0):
        pass

    def reachable(self, timeout=4.0):
        return True

    def reload(self):
        pass

    def speak(self, *a, **k):
        raise RuntimeError("no voice in tests")


class RecordingUI:
    def __init__(self):
        self.events: list[tuple] = []

    def __getattr__(self, name):
        def rec(*a, **k):
            self.events.append((name, *a))
        return rec

    def shown(self, state=None):
        return [e for e in self.events if e[0] == "show" and (state is None or e[1] == state)]

    def answers(self):
        return [e[1] for e in self.events if e[0] == "answer"]


class FakeRecorder:
    def __init__(self):
        self.active = False
        self.level = 0.0
        self.last_voice = 0.0
        self.device = None
        self.samples = np.zeros(16000, dtype=np.int16)

    def start(self, on_block=None):
        self.active = True
        self.last_voice = 0.0

    def stop(self):
        self.active = False
        return self.samples

    def snapshot(self):
        return self.samples


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False
