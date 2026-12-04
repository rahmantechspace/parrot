"""Page scaffolding for the main window: scrollable content with a title, subtitle and cards."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLineEdit, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from parrot.frontend.widgets import Card, Toggle, label


class Page(QScrollArea):
    title = ""
    subtitle = ""
    icon = "home"

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("Page")
        self.setWidget(inner)
        self.content = QVBoxLayout(inner)
        self.content.setContentsMargins(36, 30, 36, 36)
        self.content.setSpacing(16)
        if self.title:
            t = label(self.title, "display")
            self.content.addWidget(t)
        if self.subtitle:
            s = label(self.subtitle, "body2", wrap=True)
            s.setStyleSheet("font-size: 13.5px;")
            self.content.addWidget(s)
            self.content.addSpacing(6)
        self._toggles: list[tuple[Toggle, str, bool]] = []
        self.build()
        self.content.addStretch(1)

    # pages override
    def build(self) -> None:
        pass

    def refresh(self) -> None:
        self.sync_toggles()

    def setting_toggle(self, key: str, default: bool = False, changed=None) -> Toggle:
        """A switch for one on/off setting. It saves when flipped, and `sync_toggles` shows the saved value
        again when the setting was changed somewhere else (the parrot's menu, the tray)."""
        def flipped(on: bool) -> None:
            self.settings.set(key, on)
            if changed is not None:
                changed(on)
        return self.track(Toggle(bool(self.settings.get(key, default)), flipped), key, default)

    def track(self, toggle: Toggle, key: str, default: bool = False) -> Toggle:
        """Keep a switch that saves in its own way in step with its setting too."""
        self._toggles.append((toggle, key, default))
        return toggle

    def sync_toggles(self) -> None:
        for toggle, key, default in self._toggles:
            toggle.set_silently(bool(self.settings.get(key, default)))

    def has_unsaved_edits(self) -> bool:
        """The user has typed into a field of this page and not saved it yet. While that is so the window does
        not refresh the page behind their back: a dictation that finishes, or the system changing to dark mode,
        would fill the fields from disk again and what they typed (or just dictated) would be gone."""
        return (any(e.isModified() for e in self.findChildren(QLineEdit))
                or any(e.document().isModified() for e in self.findChildren(QPlainTextEdit)))

    # helpers
    def card(self, title: str = "", subtitle: str = "") -> Card:
        c = Card()
        if title:
            c.add(label(title, "headline"))
        if subtitle:
            s = label(subtitle, "callout", wrap=True)
            c.add(s)
        self.content.addWidget(c)
        return c

    @property
    def settings(self):
        return self.app.settings

    @property
    def ctrl(self):
        return self.app.controller
