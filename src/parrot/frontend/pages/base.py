"""Page scaffolding for the main window: scrollable content with a title, subtitle and cards."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

from parrot.frontend.widgets import Card, label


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
        self.build()
        self.content.addStretch(1)

    # pages override
    def build(self) -> None:
        pass

    def refresh(self) -> None:
        pass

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
