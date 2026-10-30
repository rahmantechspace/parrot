"""Parrot application: Qt app, logging, single instance, tray / menu bar, and wiring between the controller
(background threads) and the UI (main thread)."""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import signal
import sys
import threading
import time

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCursor, QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import APP_NAME, __version__, config, qtutil
from . import platform as _platform
from .core import support
from .ui import theme
from .ui.floating import native_windows

log = logging.getLogger("parrot")
INSTANCE_KEY = f"parrot-voice-{os.getuid() if hasattr(os, 'getuid') else os.environ.get('USERNAME', 'user')}"


# =========================================================================== logging
def setup_logging() -> None:
    logger = logging.getLogger("parrot")
    if logger.handlers:
        return
    logger.setLevel(logging.DEBUG if os.environ.get("PARROT_DEBUG") else logging.INFO)
    fh = logging.handlers.RotatingFileHandler(config.log_dir() / "parrot.log", maxBytes=2_000_000, backupCount=3,
                                              encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s"))
    logger.addHandler(fh)
    if sys.stderr and os.environ.get("PARROT_DEBUG"):
        logger.addHandler(logging.StreamHandler())
    sys.excepthook = lambda *exc: logger.critical("uncaught exception", exc_info=exc)
    threading.excepthook = lambda a: logger.critical("uncaught exception in %s", a.thread and a.thread.name,
                                                     exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


# =========================================================================== bridge
class Bridge(QObject):
    """Implements the controller's UIBridge with queued signals: safe to call from any thread."""

    s_show = Signal(str, str, str, object)
    s_hide = Signal()
    s_live = Signal(str)
    s_thinking = Signal(str, str, str)
    s_answer = Signal(str, str)
    s_progress = Signal(str)
    s_error = Signal(str)
    s_history = Signal()
    s_notify = Signal(str, str)
    s_permission = Signal(str, str)
    s_celebrate = Signal(str)

    def show(self, state, title, sub="", duration=None):
        self.s_show.emit(state, title, sub or "", duration)

    def hide(self):
        self.s_hide.emit()

    def live(self, text):
        self.s_live.emit(text or "")

    def answer_thinking(self, question, app_label, preview=""):
        self.s_thinking.emit(question or "", app_label or "", preview or "")

    def answer(self, text, kind="answer"):
        self.s_answer.emit(text or "", kind)

    def answer_progress(self, text):
        self.s_progress.emit(text or "")

    def answer_error(self, message):
        self.s_error.emit(message or "")

    def history_changed(self):
        self.s_history.emit()

    def notify(self, title, message):
        self.s_notify.emit(title, message)

    def need_permission(self, name, why):
        self.s_permission.emit(name, why)

    def celebrate(self, kind):
        self.s_celebrate.emit(kind)


# =========================================================================== application
class ParrotApp(QObject):
    def __init__(self, qapp: QApplication, background: bool = False):
        super().__init__()
        self.qapp = qapp
        self.paths = config.Paths()
        self.settings, self.personas, self.memory, self.history = config.load_all(self.paths)
        theme.set_mode(self.settings.get("theme") or "system")
        theme.apply_palette(qapp)
        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _s: self.apply_theme())
        except Exception:
            pass
        self.platform = _platform.get()
        self.bridge = Bridge()
        self._connect_bridge()
        from .core.controller import Controller
        self.controller = Controller(self.settings, self.personas, self.memory, self.history, self.paths,
                                     self.bridge, self.platform)
        self.parrot = None
        self.notch = None
        self.menu = None
        self.latest_release: tuple[str, str] | None = None   # (version, download page) once a newer one is known
        self._update_told = ""
        self._notify_url: str | None = None
        self.card = None
        self.window = None
        self.onboarding = None
        self._asked_permissions: set = set()
        from .ui.bubble import Bubble
        self.bubble = Bubble()
        self._build_companion()
        self._watch_screens()
        self._build_tray()
        self.controller.app_display_name = "Parrot" if self._permission_app_name().startswith("the app") \
            else self._permission_app_name()
        self.controller.start()
        if sys.platform == "darwin" and native_windows() and hasattr(self.platform, "set_dock_visible"):
            self.platform.set_dock_visible(False)
        if not self.settings.get("onboarded"):
            QTimer.singleShot(300, self.open_onboarding)
        elif not background and not self.controller.router.can("stt"):
            QTimer.singleShot(300, lambda: self.open_main("providers"))
        else:
            hk = self._fmt(self.settings.get("hotkey"))
            err = self.controller.hotkey_errors.get("dictate")
            QTimer.singleShot(900, lambda: self.status("info", "Parrot is ready", err or f"Press {hk} and speak",
                                                       duration=3.5))
        if sys.platform == "darwin" and native_windows():
            typing_ok = self.platform.permissions().get("accessibility") == "granted"
            log.info("macOS: typing into apps (Accessibility) is %s for %s", "allowed" if typing_ok else "NOT allowed",
                     self._permission_app_name())
            if not typing_ok and self.settings.get("onboarded"):
                QTimer.singleShot(1500, lambda: self.ask_typing_permission())
            if self.settings.get("screen_context"):
                log.info("macOS: looking at the screen (Screen Recording) is %s for %s",
                         "allowed" if self.platform.permissions().get("screen") == "granted" else "NOT allowed",
                         self._permission_app_name())
        QTimer.singleShot(8000, self._daily_summary)
        self._schedule_update_checks()
        self._first_hotkey_hint = True

    @staticmethod
    def _fmt(combo):
        from .platform.hotkeys import format_combo
        return format_combo(combo or "")

    # ------------------------------------------------------------------ companions
    def _use_notch(self) -> bool:
        return sys.platform == "darwin" and bool(self.settings.get("notch_mode")) and native_windows() and \
            self.platform.notch() is not None

    def _build_companion(self):
        if self._use_notch():
            if self.notch is None:
                from .ui.notch import NotchIsland
                self.notch = NotchIsland(self)
                self.notch.clicked.connect(self._open_menu_from_notch)
                self.notch.double_clicked.connect(lambda: self.controller.start_hands_free())
            self.notch.place()
        elif self.notch is not None:
            self.notch.hide()
        if self.parrot is None:
            from .ui.parrot import DesktopParrot
            self.parrot = DesktopParrot(self)
            self.parrot.clicked.connect(self.toggle_menu)
            self.parrot.double_clicked.connect(lambda: self.controller.start_hands_free())
            self.parrot.hold_started.connect(lambda: self.controller.manual_start("dictate"))
            self.parrot.hold_ended.connect(self.controller.manual_finish)
            self.parrot.file_dropped.connect(self.controller.transcribe_file)
            self.parrot.nest_changed.connect(self._on_nest_changed)
            self.parrot.nest_landing.connect(self._on_nest_landing)
        want_parrot = bool(self.settings.get("desktop_parrot", True))
        if self.parrot.user_hidden == want_parrot:
            self.parrot.set_user_hidden(not want_parrot, remember=False)
        # nest mode: the notch is the parrot's home; it flies out to work and forage, and back in
        self.parrot.set_nest(self._nest_point if (self._use_notch() and want_parrot) else None)

    def _watch_screens(self):
        """Displays come and go (external monitor, lid closed, resolution / 'More Space' scaling): re-read the
        notch and rebuild the nest, a moment after things settle."""
        self._screen_timer = QTimer(self, singleShot=True, interval=900)
        self._screen_timer.timeout.connect(self._screens_changed)

        def watch(screen):
            screen.geometryChanged.connect(lambda *_: self._screen_timer.start())
        for sc in QGuiApplication.screens():
            watch(sc)
        QGuiApplication.instance().screenAdded.connect(lambda sc: (watch(sc), self._screen_timer.start()))
        QGuiApplication.instance().screenRemoved.connect(lambda *_: self._screen_timer.start())

    def _screens_changed(self):
        log.info("displays changed: notch now %s", self.platform.notch() if native_windows() else None)
        if self.notch is not None:
            self.notch.stop()
            self.notch.deleteLater()
            self.notch = None
        self._build_companion()

    def _nest_point(self, side: int = 1):
        """Where the flying parrot lands on its nest beside the notch (side 0: the notch's bottom centre), and the
        notch bird's size, so the flyer can shrink to match it exactly."""
        n = self.notch
        if n is None or not n.isVisible():
            return None
        return n.landing_point(side), n.frame

    @Slot(int)
    def _on_nest_landing(self, side: int):
        if self.notch is not None:
            self.notch.prepare_landing(side)

    @Slot(bool)
    def _on_nest_changed(self, home: bool):
        if self.notch is not None:
            self.notch.set_occupied(home)

    def _anchor(self) -> tuple[QPoint, str]:
        if self.parrot is not None and self.parrot.active and self.parrot.isVisible():
            return self.parrot.anchor()
        if self.notch is not None and self.notch.isVisible():
            return self.notch.anchor()
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        r = scr.availableGeometry()
        return QPoint(r.center().x(), r.bottom() - 30), "above"

    # ------------------------------------------------------------------ bridge slots
    def _connect_bridge(self):
        b = self.bridge
        q = Qt.ConnectionType.QueuedConnection
        b.s_show.connect(self._on_show, q)
        b.s_hide.connect(self._on_hide, q)
        b.s_live.connect(self._on_live, q)
        b.s_thinking.connect(self._on_thinking, q)
        b.s_answer.connect(self._on_answer, q)
        b.s_progress.connect(self._on_progress, q)
        b.s_error.connect(self._on_answer_error, q)
        b.s_history.connect(self._on_history, q)
        b.s_notify.connect(self._on_notify, q)
        b.s_permission.connect(self._on_permission, q)
        b.s_celebrate.connect(self._on_celebrate, q)

    def status(self, state, title, sub="", duration=None):
        self._on_show(state, title, sub, duration)

    @Slot(str, str, str, object)
    def _on_show(self, state, title, sub, duration):
        if self.notch is not None and self.notch.isVisible() and (self.parrot is None or not self.parrot.active):
            self.notch.set_status(state, title, sub, duration)   # no flying parrot: it hangs out of the notch
        if self.parrot is not None and self.parrot.active:
            self.parrot.set_status(state, title, sub, duration)
        if not self.settings.get("show_overlay", True) and state not in ("error",):
            return
        anchor, side = self._anchor()
        self.bubble.set_anchor(anchor, side, 64 if side in ("left", "right") else 18)
        self.bubble.show_status(state, title, sub, duration)

    @Slot()
    def _on_hide(self):
        self.bubble.dismiss()
        if self.parrot is not None:
            self.parrot.clear_status()
        if self.notch is not None:
            self.notch.clear_status()

    @Slot(str)
    def _on_live(self, text):
        self.bubble.update_live(text)

    def _card_obj(self):
        if self.card is None:
            from .ui.answercard import AnswerCard
            self.card = AnswerCard(self)
        anchor, side = self._anchor()
        self.card.set_anchor(anchor, side)
        return self.card

    @Slot(str, str, str)
    def _on_thinking(self, question, app_label, preview):
        self._card_obj().show_thinking(question, app_label, preview)

    @Slot(str, str)
    def _on_answer(self, text, kind):
        self._card_obj().show_answer(text, kind)

    @Slot(str)
    def _on_progress(self, text):
        if self.card is not None:
            self.card.show_progress(text)

    @Slot(str)
    def _on_answer_error(self, msg):
        self._card_obj().show_error(msg)

    @Slot()
    def _on_history(self):
        if self.window is not None and self.window.isVisible():
            self.window.refresh()

    @Slot(str, str)
    def _on_notify(self, title, message):
        self._notify_url = None
        if self.tray is not None and QSystemTrayIcon.supportsMessages():
            self.tray.showMessage(title, message, QIcon(str(config.resource_path("app_icon.png"))), 6000)

    @Slot(str, str)
    def _on_permission(self, name, why):
        if name == "provider":
            self.open_main("providers")
            return
        if name == "screen":                              # asked for explicitly each time: reopen (not in a burst)
            if time.time() - getattr(self, "_screen_asked_at", 0) < 20:
                return
            self._screen_asked_at = time.time()
            self.request_permission(name)
            return
        if name in self._asked_permissions:
            return
        self._asked_permissions.add(name)
        self.request_permission(name)

    @Slot(str)
    def _on_celebrate(self, kind):
        if self.parrot is not None and self.parrot.active and self.parrot.isVisible():
            self.parrot.celebrate(kind)
        elif self.notch is not None and self.notch.isVisible():
            self.notch.celebrate(kind)

    # ------------------------------------------------------------------ menu
    def toggle_menu(self):
        if self.menu is not None and self.menu.alive:
            self.menu.close_menu()
            return
        from .ui.quickmenu import QuickMenu
        anchor, side = self.parrot.anchor()
        self.parrot.menu_open = True
        self.menu = QuickMenu(self, anchor, side)

    def _open_menu_from_notch(self):
        if self.menu is not None and self.menu.alive:
            self.menu.close_menu()
            return
        from .ui.quickmenu import QuickMenu
        anchor, _ = self.notch.anchor()
        self.menu = QuickMenu(self, anchor, "below")

    def menu_closed(self):
        if self.parrot is not None:
            self.parrot.menu_open = False

    # ------------------------------------------------------------------ windows
    def open_main(self, page: str | None = None):
        if self.window is None:
            from .ui.main_window import MainWindow
            self.window = MainWindow(self)
        self.window.present(page)

    def open_onboarding(self):
        if self.onboarding is None:
            from .ui.onboarding import Onboarding
            self.onboarding = Onboarding(self, on_done=self._onboarding_done)
        if hasattr(self.platform, "set_dock_visible") and native_windows():
            self.platform.set_dock_visible(True)
        self.onboarding.present()

    def _onboarding_done(self):
        self.onboarding = None
        if hasattr(self.platform, "set_dock_visible") and native_windows() and \
                not (self.window is not None and self.window.isVisible()):
            self.platform.set_dock_visible(False)
        self.status("done", "You're all set", f"Press {self._fmt(self.settings.get('hotkey'))} anywhere and speak",
                    duration=5)
        self._on_celebrate("done")

    # ------------------------------------------------------------------ settings hooks used by the UI
    def apply_settings(self) -> dict:
        errors = self.controller.apply_settings()
        self._refresh_tray()
        return errors

    def _daily_summary(self):
        """Once a day: yesterday's dictations, words and estimated cost (and what's left of the budget)."""
        try:
            usage = self.controller.usage
            if self.settings.get("daily_usage_summary", True) and usage.should_show_daily_summary():
                self.status("info", "Daily usage", usage.daily_summary() or "", duration=7)
        except Exception:
            log.exception("daily summary failed")

    def set_default_provider(self, pid: str | None):
        """Use this provider for everything it can do (None = automatic). Others stay as backup."""
        from .ai.catalog import SPECS
        self.settings.set("default_provider", pid or None)
        self.controller.router.reload()
        name = SPECS[pid].name if pid in SPECS else "Automatic"
        self.status("info", f"Using {name}" if pid else "Choosing the provider automatically",
                    self.controller.router.describe("polish"), duration=2.5)
        self.refresh_ui()

    def refresh_ui(self):
        if self.window is not None and self.window.isVisible():
            self.window.refresh()
        self._refresh_tray()

    def apply_theme(self):
        theme.set_mode(self.settings.get("theme") or "system")
        theme.apply_palette(self.qapp)
        if self.window is not None:
            self.window.rebuild()
        for w in (self.parrot, self.notch, self.bubble):
            if w is not None:
                w.update()

    def set_enabled(self, enabled: bool):
        self.controller.set_enabled(enabled)
        self._refresh_tray()
        self.status("info", "Dictation resumed" if enabled else "Dictation paused", duration=1.6)
        self.refresh_ui()

    def toggle_parrot(self):
        self.set_parrot_visible(not self.settings.get("desktop_parrot", True))

    def set_parrot_visible(self, on: bool):
        self.settings.set("desktop_parrot", bool(on))
        if self.parrot is not None:
            self.parrot.set_user_hidden(not on)
            self.parrot.set_nest(self._nest_point if (self._use_notch() and on) else None)
        self._refresh_tray()

    def set_parrot_style(self, style: str):
        self.settings.set("parrot_style", style)
        if self.parrot is not None:
            self.parrot.set_style(style)
        if self.notch is not None:
            self.notch.set_style(style)
        mascot = getattr(self.window, "mascot", None) if self.window is not None else None
        if mascot is not None:
            mascot.set_style(style)

    def set_notch_mode(self, on: bool):
        self.settings.set("notch_mode", bool(on))
        self._build_companion()
        if not on and self.notch is not None:
            self.notch.hide()

    @staticmethod
    def _permission_app_name() -> str:
        """The app macOS shows in Privacy & Security for this Parrot (dev launcher, packaged app, or terminal)."""
        if os.environ.get("PARROT_APP_NAME"):
            return os.environ["PARROT_APP_NAME"]
        if getattr(sys, "frozen", False):
            return "Parrot"
        try:                                               # started by dev/Parrot Dev.app?
            import subprocess
            parent = subprocess.run(["ps", "-o", "comm=", "-p", str(os.getppid())], capture_output=True, text=True,
                                    timeout=2).stdout
            if "Parrot Dev.app" in parent:
                return "Parrot Dev"
        except Exception:
            pass
        return "the app you started Parrot from"

    def ask_typing_permission(self):
        """macOS blocks typing into other apps until the user switches Parrot on under Accessibility, silently.
        Ask, open the exact Settings page, say which switch, and notice the moment it's on (no restart)."""
        if self.platform.permissions().get("accessibility") == "granted":
            return
        name = self._permission_app_name()
        self.platform.request_permission("accessibility")
        QTimer.singleShot(700, lambda: self.platform.open_permission_settings("accessibility"))
        self.status("error", "Let Parrot type for you",
                    f"In the Accessibility list that opens, switch on “{name}”. Until then I copy the text "
                    f"for you to paste.", duration=14)
        if getattr(self, "_perm_timer", None) is None:
            self._perm_timer = QTimer(self)
            self._perm_timer.setInterval(1500)
            self._perm_timer.timeout.connect(self._check_typing_permission)
        self._perm_waited = 0
        self._perm_timer.start()

    def _check_typing_permission(self):
        self._perm_waited += 1
        if self.platform.permissions().get("accessibility") == "granted":
            self._perm_timer.stop()
            log.info("macOS: Accessibility granted; Parrot can type now")
            self.status("done", "Parrot can type now", "Dictate anywhere and the words land where your cursor is.",
                        duration=4)
            self._on_celebrate("thanks")
        elif self._perm_waited > 400:                         # ~10 minutes: stop watching
            self._perm_timer.stop()

    def debug_command(self, msg: dict):
        """Developer self-tests (PARROT_DEBUG=1 only): report state, press the real shortcut, type a test text."""
        cmd = msg.get("cmd")
        ctrl, plat = self.controller, self.platform
        if cmd == "diag":
            fg = plat.foreground()
            log.info("diag: enabled=%s can_stt=%s hotkey_errors=%s permissions=%s rec=%s front=%s/%r parrot(visible=%s "
                     "in_nest=%s mode=%s) notch=%s", ctrl.enabled, ctrl.router.can("stt"), ctrl.hotkey_errors,
                     plat.permissions(), ctrl.rec, fg.key, fg.title[:40],
                     self.parrot.isVisible() if self.parrot else None,
                     self.parrot.life.in_nest if self.parrot else None, self.parrot.mode if self.parrot else None,
                     (self.notch.phase, round(self.notch.out, 2)) if self.notch else None)
            role = sub = None
            if sys.platform == "darwin":
                import ApplicationServices as AS

                from .platform.macos import ax
                el = ax.focused_element(fg.pid)
                role, sub = ax.role(el) if el is not None else None, ax.attr(el, AS.kAXSubroleAttribute)
            log.info("diag field: %s (role=%s subrole=%s) app=%s bundle=%s known=%s cats=%s", plat.field_kind(fg), role,
                     sub, fg.process, fg.bundle_id, fg.known, sorted(fg.categories))
            if self.parrot is not None:
                b, lf = self.parrot, self.parrot.life
                log.info("diag parrot: pos=(%d,%d) flown=%s hover=%s target=%s going_home=%s foraging=%s nest_mode=%s "
                         "scale=%.2f since_mode=%.1fs since_activity=%.1fs opacity=%.2f", b.x(), b.y(), b.flown,
                         b.hover, (b.flight_target.x(), b.flight_target.y()) if b.flight_target else None,
                         lf.going_home, lf.foraging, lf.nest_mode, lf.scale(), time.time() - b.mode_since,
                         time.time() - b._last_activity, b.windowOpacity())
                log.info("diag life: activity=%s seeds=%d bug=%s carrying=%s pending=%s peck=%s pose=%s idle=%.1fs",
                         lf.activity, len(lf.seeds), (round(lf.bug.x), lf.bug.caught) if lf.bug else None, lf.carrying,
                         lf._pending is not None, lf._peck is not None,
                         getattr(b.bird, "pose_now", None) if b.bird else None, lf.idle_seconds())
        elif cmd == "hotkey" and sys.platform == "darwin":
            from .platform.hotkeys import parse_combo
            from .platform.macos import input as mi
            from .platform.macos.hotkeys import KEYCODES
            mods, key = parse_combo(ctrl.hotkey_combo(msg.get("name") or "dictate"))
            mi.kVK.setdefault(key, KEYCODES[key])
            flags = 0
            for m in mods:
                flags |= {"cmd": mi.CMD, "shift": mi.SHIFT, "alt": mi.ALT, "ctrl": mi.CTRL}[m]
            log.info("debug: posting %s+%s -> %s", "+".join(mods), key, mi.send_key(key, flags))
        elif cmd == "key" and sys.platform == "darwin":       # e.g. {"cmd":"key","key":"l","mods":["cmd"]}
            from .platform.macos import input as mi
            from .platform.macos.hotkeys import KEYCODES
            key = str(msg.get("key"))
            mi.kVK.setdefault(key, KEYCODES[key])
            flags = 0
            for m in msg.get("mods") or []:
                flags |= {"cmd": mi.CMD, "shift": mi.SHIFT, "alt": mi.ALT, "ctrl": mi.CTRL}[m]
            mi.send_key(key, flags)
        elif cmd == "say":                                   # read a sentence aloud with the current voice
            eng = "cloud" if (self.settings.get("voice_engine") == "cloud" and ctrl.router.can("tts")) else "system"
            log.info("debug say: engine=%s route=%s", eng, ctrl.router.describe("tts") if eng == "cloud" else "-")
            ctrl.speaker().preview(None, eng, str(msg.get("text") or "Hi! I'm Parrot. This is how I sound."))
        elif cmd == "dictate":                               # run a transcript through the real pipeline (no mic)
            def run(text=str(msg.get("text") or ""), mode=str(msg.get("mode") or "dictate"),
                    want=str(msg.get("app") or "")):
                import numpy as np
                front = plat.foreground().key
                if not want or front != want:               # never type into whatever happens to be in front
                    log.warning("debug dictate skipped: front app is %s, expected %s", front, want or "(not given)")
                    return
                t = np.arange(16000) / 16000.0
                loud = (np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16)
                orig = ctrl._transcript
                ctrl._transcript = lambda samples, live: (text, 1)
                ctrl.target = plat.foreground()
                ctrl._locate_caret()
                try:
                    ctrl._process_inner(loud, mode, ctrl.target, None, time.perf_counter())
                except Exception:
                    log.exception("debug dictate failed")
                finally:
                    ctrl._transcript = orig
            threading.Thread(target=run, daemon=True).start()
        elif cmd in ("quick", "paste_last"):                 # a quick action on the selection / paste last
            want, front = str(msg.get("app") or ""), plat.foreground().key
            if not want or front != want:
                log.warning("debug %s skipped: front app is %s, expected %s", cmd, front, want or "(not given)")
            elif cmd == "quick":
                ctrl.quick_action(str(msg.get("id") or ""))
            else:
                ctrl.paste_last()
        elif cmd == "read":                                  # what is in the focused text field now
            fg = plat.foreground()
            log.info("debug read: app=%s text=%r", fg.key, (plat.focused_text(fg) or "")[-int(msg.get("n") or 300):])
        elif cmd == "capture":                               # can Parrot capture the front window?
            fg = plat.foreground()
            img = plat.capture_window(fg)
            log.info("debug capture: app=%s window=%s permission=%s -> %s", fg.key, fg.window,
                     plat.permissions().get("screen"), img.size if img is not None else None)
        elif cmd == "ask":                                   # a typed command, as if spoken
            threading.Thread(target=lambda: ctrl._run_command(str(msg.get("text") or ""), None, plat.foreground(),
                                                              1.0, time.perf_counter()), daemon=True).start()
        elif cmd == "forage" and self.parrot is not None:
            lf = self.parrot.life
            lf._last_activity = "bug" if msg.get("what", "seeds") == "seeds" else "seeds"
            lf._last_forage = -1e9
            lf._demo_until = time.time() + 60               # keep going while the developer watches
            lf._start_forage(time.time())
            log.info("debug: forage %s started; seeds=%d bug=%s", lf.activity, len(lf.seeds), lf.bug is not None)
        elif cmd == "type":
            def work():
                fg = plat.foreground()
                if sys.platform == "darwin":
                    import ApplicationServices as AS

                    from .platform.macos import ax
                    el = ax.focused_element(fg.pid)
                    rng = ax.attr(el, AS.kAXSelectedTextRangeAttribute)
                    try:
                        got = AS.AXValueGetValue(rng, AS.kAXValueCFRangeType, None)
                    except Exception as e:
                        got = repr(e)
                    log.info("debug caret: role=%s range=%r decoded=%r before=%r", ax.role(el), rng, got,
                             ax.char_before_caret(el))
                before = plat.focused_text(fg)
                res = plat.insert_text(str(msg.get("text") or "Parrot typing test"), ctx=fg)
                time.sleep(0.5)
                after = plat.focused_text(fg)
                log.info("debug type: app=%s result=%s field before=%r after=%r", fg.key, res,
                         (before or "")[-40:], (after or "")[-60:])
            threading.Thread(target=work, daemon=True).start()

    def request_permission(self, name: str):
        if name == "accessibility" and sys.platform == "darwin":
            self.ask_typing_permission()
            return
        perms = self.platform.permissions()
        if perms.get(name) == "denied" and name in ("accessibility", "screen"):
            self.platform.request_permission(name)          # shows the system prompt the first time
            QTimer.singleShot(600, lambda: self.platform.open_permission_settings(name))
        else:
            self.platform.request_permission(name)
            if perms.get(name) == "denied":
                self.platform.open_permission_settings(name)

    # ------------------------------------------------------------------ tray / menu bar
    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        from .ui import mark
        icon = QIcon()
        if sys.platform == "darwin":
            pm = mark.pixmap(18, "#000000", 2.0)
            icon.addPixmap(pm)
            icon.setIsMask(True)                     # template image: adapts to light/dark menu bar
        else:
            icon = QIcon(str(config.resource_path("app_icon.png")))
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip(f"{APP_NAME}: voice dictation")
        self.tray_menu = QMenu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.messageClicked.connect(self._tray_message_clicked)
        self._refresh_tray()
        self.tray.show()

    def _refresh_tray(self):
        if self.tray is None:
            return
        m = self.tray_menu
        m.clear()
        st = "Paused" if not self.controller.enabled else \
            ("Ready · " + self._fmt(self.settings.get("hotkey"))) if self.controller.router.can("stt") else "Setup needed"
        a = QAction(st, m)
        a.setEnabled(False)
        m.addAction(a)
        m.addSeparator()
        m.addAction("Dictate now", lambda: self.controller.start_hands_free("dictate"))
        m.addAction("Ask Parrot…", lambda: self.controller.start_hands_free("command"))
        m.addSeparator()
        from .ai.catalog import SPECS
        router = self.controller.router
        connected = router.configured()
        if len(connected) > 1:                              # switch provider in two clicks
            current = router.default_provider()
            sub = m.addMenu("AI provider")
            auto = sub.addAction("Automatic", lambda: self.set_default_provider(None))
            auto.setCheckable(True)
            auto.setChecked(current is None)
            sub.addSeparator()
            for pid in connected:
                act = sub.addAction(SPECS[pid].name, lambda p=pid: self.set_default_provider(p))
                act.setCheckable(True)
                act.setChecked(pid == current)
            m.addSeparator()
        m.addAction("Open Parrot", lambda: self.open_main())
        if not self._use_notch():
            m.addAction("Hide desktop parrot" if self.settings.get("desktop_parrot", True) else "Show desktop parrot",
                        self.toggle_parrot)
        m.addAction("Resume dictation" if not self.controller.enabled else "Pause dictation",
                    lambda: self.set_enabled(not self.controller.enabled))
        m.addSeparator()
        m.addAction(f"Quit {APP_NAME}", self.quit)

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger and sys.platform != "darwin":
            self.open_main()

    # ------------------------------------------------------------------ updates
    UPDATE_EVERY_MS = 24 * 60 * 60 * 1000            # re-check once a day while Parrot keeps running

    def check_updates(self, manual: bool = False, on_result=None):
        """Ask the release feed in the background; on_result(ok, message, download_url) on the main thread.
        An automatic check tells the user once per new version (tray notification; clicking it opens the
        download page); the About page shows a Download button as long as a newer version is known."""
        url = self.settings.get("update_url") or config.UPDATE_FEED
        if not url:                                  # a company build: updates come from whoever hands Parrot out
            if on_result:
                on_result(True, f"Version {__version__}. Updates are handed out by whoever gave you Parrot.", "")
            return

        def work():
            res = support.fetch_release(url, __version__, config.HOMEPAGE)
            if not manual and not res.ok:
                return                               # a quiet failure in the background is nobody's business

            def done():
                if res.url:
                    self.latest_release = (res.tag, res.url)
                    if not manual and res.tag != self._update_told:
                        self._update_told = res.tag
                        self._notify_update(res.tag, res.url)
                if on_result:
                    on_result(res.ok, res.message, res.url)
            qtutil.call_on_main(done)
        threading.Thread(target=work, daemon=True, name="updates").start()

    def _schedule_update_checks(self):
        if not self.settings.get("check_updates", True):
            return
        QTimer.singleShot(15000, lambda: self.check_updates(manual=False))
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(self.UPDATE_EVERY_MS)
        self._update_timer.timeout.connect(
            lambda: self.settings.get("check_updates", True) and self.check_updates(manual=False))
        self._update_timer.start()

    def _notify_update(self, tag: str, url: str):
        self._notify_url = url
        if self.tray is not None and QSystemTrayIcon.supportsMessages():
            self.tray.showMessage("Parrot update available", f"Version {tag} is ready. Click to download.",
                                  QIcon(str(config.resource_path("app_icon.png"))), 10000)

    def _tray_message_clicked(self):
        url, self._notify_url = self._notify_url, None
        if url:
            self.platform.open_url(url)

    # ------------------------------------------------------------------ lifecycle
    def quit(self):
        try:
            self.controller.shutdown()
        except Exception:
            log.exception("shutdown failed")
        if self.tray is not None:
            self.tray.hide()
        self.qapp.quit()


# =========================================================================== single instance
def _already_running() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if sock.waitForConnected(400):
        sock.write(json.dumps({"cmd": "show"}).encode())
        sock.flush()
        sock.waitForBytesWritten(400)
        sock.disconnectFromServer()
        return True
    return False


def _serve_instance(app: ParrotApp) -> QLocalServer:
    QLocalServer.removeServer(INSTANCE_KEY)
    server = QLocalServer()
    server.listen(INSTANCE_KEY)

    def on_conn():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(300)
        try:
            msg = json.loads(bytes(conn.readAll()).decode("utf-8") or "{}")
        except ValueError:
            msg = {}
        conn.disconnectFromServer()
        cmd = msg.get("cmd") if isinstance(msg, dict) else None
        if cmd in (None, "show"):
            app.open_main()
        elif os.environ.get("PARROT_DEBUG") == "1":        # developer self-tests; never on in normal runs
            app.debug_command(msg)
    server.newConnection.connect(on_conn)
    return server


# =========================================================================== main
def main(argv: list | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    setup_logging()
    log.info("Parrot %s starting on %s (Python %s)", __version__, sys.platform, sys.version.split()[0])
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(argv)
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationDisplayName(APP_NAME)
    qapp.setApplicationVersion(__version__)
    qapp.setOrganizationName(APP_NAME)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(QIcon(str(config.resource_path("app_icon.png"))))
    if _already_running():
        log.info("another Parrot is running; asked it to show itself")
        return 0
    qtutil.install()
    signal.signal(signal.SIGINT, signal.SIG_DFL)          # Ctrl+C in a terminal quits during development
    try:
        app = ParrotApp(qapp, background="--background" in argv)
    except Exception:
        log.critical("startup failed", exc_info=True)
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, APP_NAME, f"Parrot couldn't start. Details are in:\n{config.log_dir() / 'parrot.log'}")
        return 1
    server = _serve_instance(app)
    qapp.aboutToQuit.connect(server.close)
    return qapp.exec()
