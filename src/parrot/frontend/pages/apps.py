"""Apps: how you sound, app by app. A tone and your own rules for Teams, Slack, Outlook, any app or website."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QVBoxLayout

from parrot.apps import KNOWN_APPS, AppContext, label_for
from parrot.backend.core import styles
from parrot.backend.core.rules import TONE_PRESETS
from parrot.frontend import icons
from parrot.frontend.pages.base import Page
from parrot.frontend.theme import p
from parrot.frontend.widgets import Button, Card, Pill, StatusLine, label

# Shown even before you've used them: the apps people most often want to tune.
STARTERS = ("teams", "slack", "outlook", "whatsapp", "word", "vscode", "chrome")
CATEGORY_ICONS = {"email": "mail", "chat": "message", "code": "code", "docs": "pencil", "ai": "sparkles",
                  "browser": "globe", "sheet": "table", "slides": "slides"}
EXAMPLES = ('Always add @ before a person\'s full name so they get tagged.\n'
            'Write "PR" not "pull request". Keep it under three sentences.')


def app_name(key: str) -> str:
    return label_for(key) if key in KNOWN_APPS else key.title()


def context_for(key: str) -> AppContext:
    """A stand-in context for an app key, or a website keyword (matched against the browser tab title)."""
    if key in KNOWN_APPS:
        return AppContext(process=key)
    return AppContext(process="chrome.exe", title=key)


class ToneCard(QFrame):
    """One selectable tone preset with an example of what Parrot writes."""
    picked = Signal(str)

    def __init__(self, key: str, preset: dict):
        super().__init__()
        self.key = key
        self.setObjectName("ToneCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 12, 12)
        lay.setSpacing(14)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(label(preset["label"], "headline"))
        desc = label(preset["description"], "caption", wrap=True)
        col.addWidget(desc)
        col.addStretch(1)
        side = QFrame()
        side.setFixedWidth(170)
        side.setLayout(col)
        side.setStyleSheet("background: transparent;")
        lay.addWidget(side)
        sample = label(preset["parrot_writes"], "callout", wrap=True)
        sample.setObjectName("ToneSample")
        lay.addWidget(sample, 1)
        self.set_selected(False)

    def set_selected(self, on: bool):
        c = p()
        self.setStyleSheet(
            f"#ToneCard {{ background: {c.accent_soft if on else c.surface2}; border-radius: 12px;"
            f" border: 1.5px solid {c.accent if on else c.border}; }}"
            f"#ToneSample {{ background: {c.surface}; border-radius: 8px; padding: 8px; color: {c.text}; }}")

    def mousePressEvent(self, e):
        self.picked.emit(self.key)


class AppsPage(Page):
    title = "Apps"
    subtitle = ("How you sound, app by app. Pick a tone for Teams, Slack, Outlook or any app or website, and add "
                "your own rules. Parrot follows them every time you dictate there.")
    icon = "apps"

    def build(self):
        self.rules = self.app.controller.rules
        self.sel = None
        self.tone = None
        row = QHBoxLayout()
        row.setSpacing(16)
        # ------------------------------------------------------------ app list
        left = Card(padding=10, spacing=8)
        left.add(label("YOUR APPS", "overline"))
        self.list = QListWidget()
        self.list.setMinimumWidth(220)
        self.list.currentRowChanged.connect(self._picked_row)
        left.add(self.list)
        self.add_box = QComboBox()
        self.add_box.setEditable(True)
        self.add_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.add_box.lineEdit().setPlaceholderText("Add an app or website…")
        names = sorted((n for k, (n, *_rest) in KNOWN_APPS.items() if k not in ("desktop", "remote")), key=str.lower)
        self.add_box.addItems(names)
        self.add_box.setCurrentIndex(-1)
        self.add_box.lineEdit().returnPressed.connect(self._add)
        self.add_box.activated.connect(lambda _i: self._add())
        left.add(self.add_box)
        left.add(label("Websites work too: type a word from the tab title, like gmail or jira.", "caption",
                       wrap=True))
        row.addWidget(left, 1)
        # ------------------------------------------------------------ editor
        ed = Card(spacing=12)
        head = QHBoxLayout()
        self.name = label("", "title")
        head.addWidget(self.name)
        head.addStretch(1)
        self.style_pill = Pill("", "neutral")
        head.addWidget(self.style_pill)
        ed.add(head)
        ed.add(label("TONE", "overline"))
        tones = QVBoxLayout()
        tones.setSpacing(8)
        self.tone_cards = {}
        for k, preset in TONE_PRESETS.items():
            tc = ToneCard(k, preset)
            tc.picked.connect(self._pick_tone)
            tones.addWidget(tc)
            self.tone_cards[k] = tc
        ed.add(tones)
        self.tone_hint = label("", "caption", wrap=True)
        ed.add(self.tone_hint)
        ed.add(label("YOUR RULES", "overline"))
        ed.add(label("Tell Parrot exactly what to do in this app. One rule per line.", "caption", wrap=True))
        self.rules_box = QPlainTextEdit()
        self.rules_box.setPlaceholderText(EXAMPLES)
        self.rules_box.setMinimumHeight(110)
        ed.add(self.rules_box)
        foot = QHBoxLayout()
        self.status = StatusLine()
        foot.addWidget(self.status, 1)
        foot.addWidget(Button("Reset app", "ghost", "refresh", self._reset))
        foot.addWidget(Button("Save", "primary", "check", self._save))
        ed.add(foot)
        self.editor = ed
        row.addWidget(ed, 2)
        self.content.addLayout(row)
        self.refresh()

    # ---------------------------------------------------------------- data
    def _apps(self) -> list[str]:
        keys = list(self.rules.all_apps().keys())
        for used in self.app.history.apps() if hasattr(self.app, "history") else []:
            k = used.strip().lower()
            if k and k in KNOWN_APPS and k not in keys and k not in ("desktop",):
                keys.append(k)
        for k in STARTERS:
            if k not in keys:
                keys.append(k)
        if self.sel and self.sel not in keys:
            keys.insert(0, self.sel)
        return keys[:24]

    def _style_for(self, key: str):
        return styles.match_persona(self.app.personas.data.get("personas", []), context_for(key))

    # ---------------------------------------------------------------- list
    def refresh(self):
        keys = self._apps()
        self._keys = keys
        if self.sel not in keys:
            self.sel = keys[0] if keys else None
        self.list.blockSignals(True)
        self.list.clear()
        configured = self.rules.all_apps()
        for k in keys:
            info = KNOWN_APPS.get(k)
            cats = info[3] if info else frozenset({"browser"})
            icon = next((CATEGORY_ICONS[c] for c in ("email", "chat", "code", "docs", "ai", "sheet", "slides",
                                                      "browser") if c in cats), "apps")
            text = app_name(k) + ("   •" if k in configured else "")
            it = QListWidgetItem(icons.icon(icon if icon in icons.names() else "apps", p().text2, 16), text)
            it.setToolTip("Customized" if k in configured else "Using its writing style")
            self.list.addItem(it)
        self.list.setCurrentRow(keys.index(self.sel) if self.sel in keys else -1)
        self.list.blockSignals(False)
        self._load()

    def has_unsaved_edits(self) -> bool:
        picked_tone = bool(self.sel) and self.tone != self.rules.get(self.sel).get("tone")
        return picked_tone or super().has_unsaved_edits()

    def _picked_row(self, i: int):
        if 0 <= i < len(self._keys):
            self.sel = self._keys[i]
            self.status.clear()
            self._load()

    def _load(self):
        self.editor.setEnabled(self.sel is not None)
        if not self.sel:
            return
        cfg = self.rules.get(self.sel)
        self.name.setText(app_name(self.sel))
        style = self._style_for(self.sel)
        self.style_pill.setText(f"{style['name']} style" if style else "Default style")
        self.style_pill.setToolTip("The writing style Parrot uses here. Edit it in Writing styles.")
        self._show_tone(cfg.get("tone"))
        self.rules_box.setPlainText(cfg.get("rules") or "")

    # ---------------------------------------------------------------- tone
    def _show_tone(self, tone):
        self.tone = tone
        for k, tc in self.tone_cards.items():
            tc.set_selected(k == tone)
        if tone:
            self.tone_hint.setText(f"{TONE_PRESETS[tone]['label']} in {app_name(self.sel)}. "
                                   "Click it again to go back to the writing style's own tone.")
        else:
            style = self._style_for(self.sel)
            self.tone_hint.setText(f"No tone picked: Parrot writes in the {style['name']} style here."
                                   if style else "No tone picked: Parrot writes naturally, as you speak.")

    def _pick_tone(self, key: str):
        self._show_tone(None if self.tone == key else key)

    # ---------------------------------------------------------------- actions
    def _save(self):
        if not self.sel:
            return
        self.rules.set_tone(self.sel, self.tone)
        self.rules.set_rules(self.sel, self.rules_box.toPlainText())
        self.status.ok(f"Saved. Parrot uses this next time you dictate in {app_name(self.sel)}.")
        self.refresh()

    def _reset(self):
        if not self.sel:
            return
        self.rules.remove(self.sel)
        self.status.ok(f"{app_name(self.sel)} is back to its writing style.")
        self.refresh()

    def _add(self):
        text = self.add_box.currentText().strip()
        if not text:
            return
        key = next((k for k, (n, *_r) in KNOWN_APPS.items() if n.lower() == text.lower() or k == text.lower()),
                   None)
        if key is None:
            from parrot.apps import key_for_process
            key = key_for_process(text.lower()) or text.lower().removesuffix(".exe")
        self.add_box.setCurrentIndex(-1)
        self.add_box.clearEditText()
        self.sel = key
        self.refresh()
        self.rules_box.setFocus()
