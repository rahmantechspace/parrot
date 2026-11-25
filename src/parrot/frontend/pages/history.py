"""History: everything Parrot typed or answered, searchable, with copy / fix & learn / delete."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from parrot.frontend import icons
from parrot.frontend.pages.base import Page
from parrot.frontend.theme import p
from parrot.frontend.widgets import Button, Card, IconButton, Pill, clear_layout, label

MODE = {"dictate": ("mic", "Dictation"), "command": ("sparkles", "Command"), "answer": ("message", "Answer"),
        "action": ("zap", "Action"), "remember": ("book", "Learned"), "transcript": ("file-audio", "Transcript")}


def _when(ts: float) -> str:
    t = time.localtime(ts)
    today = time.localtime()
    if t.tm_yday == today.tm_yday and t.tm_year == today.tm_year:
        return time.strftime("Today %H:%M", t)
    return time.strftime("%d %b %H:%M", t)


class FixDialog(QDialog):
    def __init__(self, parent, item, ctrl):
        super().__init__(parent)
        self.setWindowTitle("Fix & learn")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(10)
        lay.addWidget(label("Correct the text and Parrot learns the words you change.", "body2", wrap=True))
        self.edit = QPlainTextEdit(item.get("text") or "")
        self.edit.setMinimumHeight(140)
        lay.addWidget(self.edit)
        self.result = label("", "callout", wrap=True)
        lay.addWidget(self.result)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(Button("Cancel", "secondary", None, self.reject))
        row.addWidget(Button("Learn", "primary", "check", lambda: self._learn(item, ctrl)))
        lay.addLayout(row)

    def _learn(self, item, ctrl):
        fixes = ctrl.learn_correction(item.get("text") or "", self.edit.toPlainText())
        if not fixes:
            self.result.setText("No word changes found.")
            return
        item["text"] = self.edit.toPlainText()
        ctrl.history.save()
        self.accept()


class HistoryPage(Page):
    title = "History"
    subtitle = "Everything Parrot typed or answered for you. Stored only on this computer."
    icon = "history"

    def build(self):
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search history")
        self.search.addAction(icons.icon("search", p().text3, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(lambda _t: self.refresh())
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        self.content.addLayout(top)
        self.list = QVBoxLayout()
        self.list.setSpacing(8)
        self.content.addLayout(self.list)
        self.refresh()

    def refresh(self):
        clear_layout(self.list)
        q = self.search.text().strip().lower()
        items = self.app.history.get("items") or []
        shown = 0
        for item in items:
            if q and q not in (item.get("text") or "").lower() and q not in (item.get("raw") or "").lower():
                continue
            self.list.addWidget(self._row(item))
            shown += 1
            if shown >= 150:
                break
        if not shown:
            self.list.addWidget(label("Nothing here yet." if not q else "No matches.", "callout"))

    def _row(self, item) -> QWidget:
        c = p()
        card = Card(padding=14, spacing=6)
        head = QHBoxLayout()
        head.setSpacing(8)
        icon_name, kind = MODE.get(item.get("mode"), ("mic", "Dictation"))
        ic = label()
        ic.setPixmap(icons.pixmap(icon_name, 15, c.accent))
        head.addWidget(ic)
        head.addWidget(Pill(kind, "neutral"))
        if item.get("app"):
            head.addWidget(label(item["app"], "callout"))
        if item.get("persona"):
            head.addWidget(label("· " + item["persona"], "callout"))
        head.addStretch(1)
        meta = _when(item.get("ts", 0))
        if item.get("total_ms"):
            meta += f" · {item['total_ms'] / 1000:.1f}s"
        head.addWidget(label(meta, "caption"))
        head.addWidget(IconButton("copy", "Copy", lambda: QGuiApplication.clipboard().setText(item.get("text") or ""),
                                  size=26, icon_size=14))
        if item.get("mode") == "dictate":
            head.addWidget(IconButton("pencil", "Fix & learn", lambda: self._fix(item), size=26, icon_size=14))
        head.addWidget(IconButton("trash", "Delete", lambda: self._delete(item), size=26, icon_size=14))
        card.add(head)
        body = label((item.get("text") or "")[:1200], wrap=True, selectable=True)
        body.setStyleSheet("font-size: 13.5px;")
        card.add(body)
        if item.get("raw") and item.get("raw") != item.get("text") and item.get("mode") == "dictate":
            raw = label("You said: " + item["raw"][:400], "caption", wrap=True)
            card.add(raw)
        return card

    def _fix(self, item):
        if FixDialog(self, item, self.ctrl).exec():
            self.refresh()
            self.app.refresh_ui()

    def _delete(self, item):
        items = self.app.history.get("items") or []
        if item in items:
            items.remove(item)
            self.app.history.save()
        self.refresh()


_ = Qt
