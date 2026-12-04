"""Writing styles: how Parrot writes in each kind of app (Email, Messaging, Developer…), all editable."""

from __future__ import annotations

import copy
import uuid

from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit

from parrot import config
from parrot.frontend import icons, widgets
from parrot.frontend.pages.base import Page
from parrot.frontend.theme import p
from parrot.frontend.widgets import Button, Card, Segmented, SettingRow, Toggle, label

ICONS = {"code": "code", "chat": "message", "email": "mail", "docs": "pencil", "ai": "sparkles"}


class StylesPage(Page):
    title = "Writing styles"
    subtitle = ("Parrot writes differently in email, chat and code. It picks the style from the app you're in "
                "(and the browser tab). Edit any style or add your own.")
    icon = "palette"

    def build(self):
        row = QHBoxLayout()
        row.setSpacing(16)
        left = Card(padding=10, spacing=6)
        self.list = QListWidget()
        self.list.setMinimumWidth(200)
        self.list.currentRowChanged.connect(self._load)
        left.add(self.list)
        btns = QHBoxLayout()
        btns.addWidget(Button("New", "secondary", "plus", self._new))
        btns.addWidget(Button("Reset all…", "ghost", "refresh", self._reset))
        left.add(btns)
        row.addWidget(left, 1)
        self.editor = Card(spacing=10)
        e = self.editor
        self.name = QLineEdit()
        self.enabled = Toggle(True, lambda on: self._save())
        e.add(SettingRow("Enabled", "", self.enabled))
        e.add(label("Name", "overline"))
        e.add(self.name)
        e.add(label("How to write", "overline"))
        self.instructions = QPlainTextEdit()
        self.instructions.setMinimumHeight(120)
        e.add(self.instructions)
        e.add(label("Apps", "overline"))
        self.apps = QLineEdit()
        self.apps.setPlaceholderText("e.g. outlook, mail, thunderbird")
        e.add(self.apps)
        e.add(label("App names as you know them, separated by commas. A browser counts as one app; use the "
                    "tab titles below to tell its sites apart.", "caption", wrap=True))
        e.add(label("Browser tabs whose title contains", "overline"))
        self.titles = QLineEdit()
        self.titles.setPlaceholderText("e.g. gmail, compose")
        e.add(self.titles)
        foot = QHBoxLayout()
        foot.addWidget(Button("Delete", "danger", "trash", self._delete))
        foot.addStretch(1)
        foot.addWidget(Button("Save", "primary", "check", self._save))
        e.add(foot)
        row.addWidget(self.editor, 2)
        self.content.addLayout(row)
        # code-switching
        cs = self.card("Indian languages in English letters",
                       "Hindi, Telugu and Tamil are written the way people type them in chat (Hinglish, Tenglish…). "
                       "Switch to native script if you prefer.")
        self.rules = self.app.controller.rules       # one shared instance: edits apply immediately
        seg = Segmented([("romanized", "English letters"), ("native", "Native script")], self.rules.code_switching)
        seg.changed.connect(lambda v: setattr(self.rules, "code_switching", v))
        cs.add(SettingRow("Hindi / Telugu / Tamil", "", seg))
        self.refresh()

    def _personas(self):
        return self.app.personas.data.setdefault("personas", [])

    def refresh(self):
        cur = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for persona in self._personas():
            it = QListWidgetItem(icons.icon(ICONS.get(persona.get("id"), "sparkles"),
                                            p().accent if persona.get("enabled", True) else p().text3, 16),
                                 persona.get("name", "Style"))
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.list.setCurrentRow(max(0, min(cur, self.list.count() - 1)))
        self._load(self.list.currentRow())

    def _cur(self):
        i = self.list.currentRow()
        ps = self._personas()
        return ps[i] if 0 <= i < len(ps) else None

    def _load(self, _i):
        persona = self._cur()
        self.editor.setEnabled(persona is not None)
        if persona is None:
            return
        self.name.setText(persona.get("name", ""))
        self.enabled.set_silently(bool(persona.get("enabled", True)))
        self.instructions.setPlainText(persona.get("instructions", ""))
        self.apps.setText(", ".join(persona.get("apps", [])))
        self.titles.setText(", ".join(persona.get("titles", [])))
        self.apps.setCursorPosition(0)             # a long list shows its start, not its last word
        self.titles.setCursorPosition(0)

    def _save(self):
        persona = self._cur()
        if persona is None:
            return
        persona["name"] = self.name.text().strip() or "Style"
        persona["enabled"] = self.enabled.isChecked()
        persona["instructions"] = self.instructions.toPlainText().strip()
        persona["apps"] = [a.strip().lower() for a in self.apps.text().split(",") if a.strip()]
        persona["titles"] = [t.strip().lower() for t in self.titles.text().split(",") if t.strip()]
        self.app.personas.save()
        self.refresh()
        self.app.refresh_ui()

    def _new(self):
        self._personas().append({"id": "custom-" + uuid.uuid4().hex[:6], "name": "New style", "enabled": True,
                                 "apps": [], "titles": [], "instructions": "Describe how Parrot should write here."})
        self.app.personas.save()
        self.refresh()
        self.list.setCurrentRow(self.list.count() - 1)
        self.name.setFocus()
        self.name.selectAll()

    def _delete(self):
        i = self.list.currentRow()
        ps = self._personas()
        if 0 <= i < len(ps):
            if not widgets.confirm(self, "Delete style", f"Delete the style “{ps[i].get('name', 'Style')}”?"):
                return
            del ps[i]
            self.app.personas.save()
            self.refresh()

    def _reset(self):
        if not widgets.confirm(self, "Reset all styles", "Put back Parrot's own styles? Styles you made and "
                               "changes to the built-in ones will be lost."):
            return
        self.app.personas.set("personas", copy.deepcopy(config.DEFAULT_PERSONAS))
        self.refresh()
        self.app.refresh_ui()

