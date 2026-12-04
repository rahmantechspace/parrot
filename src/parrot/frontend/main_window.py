"""The main Parrot window: sidebar navigation + pages. Opens from the parrot's gear, the tray / menu bar,
or on first run. Pages are built on first visit so the window opens instantly."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parrot import __version__, config
from parrot.frontend import icons
from parrot.frontend.floating import native_windows
from parrot.frontend.theme import p
from parrot.frontend.widgets import Pill, label

log = logging.getLogger(__name__)

NAV = [
    ("home", "Home", "home"),
    ("history", "History", "history"),
    ("styles", "Writing styles", "palette"),
    ("apps", "Apps", "apps"),
    ("dictionary", "Dictionary", "book"),
    (None, None, None),
    ("providers", "AI providers", "key"),
    ("voice", "Voice & sounds", "volume"),
    ("shortcuts", "Shortcuts", "keyboard"),
    ("general", "General", "settings"),
    ("privacy", "Privacy", "shield"),
    ("usage", "Usage", "chart"),
    ("about", "About", "info"),
]


def _page_class(key):
    from parrot.frontend.pages import (
        about,
        apps,
        dictionary,
        general,
        history,
        home,
        privacy,
        providers,
        shortcuts,
        styles,
        usage,
        voice,
    )
    return {"home": home.HomePage, "apps": apps.AppsPage, "history": history.HistoryPage, "styles": styles.StylesPage,
            "dictionary": dictionary.DictionaryPage, "providers": providers.ProvidersPage,
            "voice": voice.VoicePage, "shortcuts": shortcuts.ShortcutsPage, "general": general.GeneralPage,
            "privacy": privacy.PrivacyPage, "usage": usage.UsagePage, "about": about.AboutPage}[key]


class MainWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("Root")
        self.setWindowTitle("Parrot")
        self.setWindowIcon(QIcon(str(config.resource_path("app_icon.png"))))
        self.resize(980, 700)
        self.setMinimumSize(820, 560)
        self.pages: dict[str, QWidget] = {}
        self.current = None
        self._rebuild_due = False
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # sidebar
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(224)
        sl = QVBoxLayout(side)
        top_pad = 40 if sys.platform == "darwin" else 18
        sl.setContentsMargins(12, top_pad, 12, 14)
        sl.setSpacing(2)
        brand = QHBoxLayout()
        brand.setContentsMargins(8, 0, 0, 12)
        brand.setSpacing(10)
        from parrot.frontend.parrot.liveparrot import LiveParrot
        self.mascot = LiveParrot(38, style=app.settings.get("parrot_style") or "classic")
        self.mascot.setToolTip("Hi! I'm Parrot.")
        brand.addWidget(self.mascot)
        name = label("Parrot", "headline")
        name.setStyleSheet("font-size: 16px; font-weight: 700;")
        brand.addWidget(name)
        brand.addStretch(1)
        sl.addLayout(brand)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text, icon_name in NAV:
            if key is None:
                sl.addSpacing(10)
                continue
            b = QPushButton("  " + text.replace("&", "&&"))
            b.setProperty("kind", "nav")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setIconSize(QSize(17, 17))
            b.icon_name = icon_name
            b.clicked.connect(lambda _c, k=key: self.show_page(k))
            self.group.addButton(b)
            self.nav_buttons[key] = b
            sl.addWidget(b)
        sl.addStretch(1)
        self.state_pill = Pill("", "accent")
        foot = QHBoxLayout()
        foot.setContentsMargins(8, 0, 0, 0)
        foot.addWidget(self.state_pill)
        foot.addStretch(1)
        foot.addWidget(label(f"v{__version__}", "caption"))
        sl.addLayout(foot)
        made = label("Built with ♥ by Rahman", "caption")
        made.setContentsMargins(8, 2, 0, 0)
        sl.addWidget(made)
        root.addWidget(side)
        self.stack = QStackedWidget()
        self.stack.setObjectName("Pages")
        root.addWidget(self.stack, 1)
        self._paint_nav()
        self.show_page("home")

    # ------------------------------------------------------------------ navigation
    def _paint_nav(self):
        c = p()
        for b in self.nav_buttons.values():
            b.setIcon(icons.icon(b.icon_name, c.accent if b.isChecked() else c.text2, 17))

    def show_page(self, key: str):
        if self._rebuild_due and self.current != key:
            self.rebuild(force=True)                    # the theme changed while a page was being edited
        if key not in self.pages:
            try:
                page = _page_class(key)(self.app)
            except Exception:
                log.exception("page %s failed to build", key)
                return
            self.pages[key] = page
            self.stack.addWidget(page)
        page = self.pages[key]
        if self.current != key:
            try:
                page.refresh()
            except Exception:
                log.exception("page %s refresh failed", key)
            self.stack.setCurrentWidget(page)
            self._fade_in(page)
        self.current = key
        self.nav_buttons[key].setChecked(True)
        self._paint_nav()
        self.refresh_status()

    def _fade_in(self, w):
        eff = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", w)
        anim.setDuration(170)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: w.setGraphicsEffect(None))
        anim.start()
        self._anim = anim

    def refresh(self):
        """Settings changed elsewhere: refresh the visible page, unless the user is in the middle of editing it."""
        page = self.pages.get(self.current) if self.current else None
        if page is not None and not page.has_unsaved_edits():
            if self._rebuild_due:
                self.rebuild()
                return
            try:
                page.refresh()
            except Exception:
                log.exception("refresh failed")
        self.refresh_status()

    def rebuild(self, force: bool = False):
        """Theme changed: rebuild all pages with the new colours. A page with unsaved typing is left alone until
        it is saved or left; the colours follow then."""
        page = self.pages.get(self.current) if self.current else None
        self._rebuild_due = not force and page is not None and page.has_unsaved_edits()
        if self._rebuild_due:
            return
        cur = self.current or "home"
        for page in self.pages.values():
            self.stack.removeWidget(page)
            page.deleteLater()
        self.pages.clear()
        self.current = None
        self._paint_nav()
        self.show_page(cur)

    def refresh_status(self):
        ctrl = self.app.controller
        if not ctrl.router.can("stt"):
            self.state_pill.setText("Setup needed")
            self.state_pill.set_tone("warn")
        elif not ctrl.enabled:
            self.state_pill.setText("Paused")
            self.state_pill.set_tone("neutral")
        else:
            self.state_pill.setText("● Ready")
            self.state_pill.set_tone("accent")

    # ------------------------------------------------------------------ window
    def present(self, page: str | None = None):
        if page:
            self.show_page(page)
        from parrot.backend import platform as _platform
        plat = _platform.get()
        if hasattr(plat, "set_dock_visible") and native_windows():
            plat.set_dock_visible(True)
        self.show()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(0, self._native_chrome)

    def _native_chrome(self):
        """macOS: content under a transparent title bar (sidebar runs to the top, traffic lights inset).
        Windows 11: dark title bar in dark mode."""
        if not native_windows():
            return
        try:
            if sys.platform == "darwin":
                import objc
                win = objc.objc_object(c_void_p=int(self.winId())).window()
                win.setTitlebarAppearsTransparent_(True)
                win.setTitleVisibility_(1)
                win.setStyleMask_(win.styleMask() | (1 << 15))     # full-size content view
                win.setMovableByWindowBackground_(True)
            elif sys.platform == "win32":
                import ctypes
                val = ctypes.c_int(1 if p().dark else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(int(self.winId()), 20, ctypes.byref(val), 4)
        except Exception:
            log.debug("native chrome failed", exc_info=True)

    def closeEvent(self, e):
        e.ignore()
        self.hide()
        from parrot.backend import platform as _platform
        plat = _platform.get()
        if hasattr(plat, "set_dock_visible") and native_windows():
            plat.set_dock_visible(False)
