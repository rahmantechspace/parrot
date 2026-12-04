"""Dictionary: words to always spell right, automatic replacements, and voice snippets."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from parrot.frontend import icons
from parrot.frontend.pages.base import Page
from parrot.frontend.theme import p
from parrot.frontend.widgets import Button, IconButton, clear_layout, label


class _ListEditor(QWidget):
    """Rows of entries with a remove button, plus an add row."""

    def __init__(self, fields: list[tuple[str, str]], items: list, on_change, empty: str):
        super().__init__()
        self.fields, self.items, self.on_change, self.empty = fields, items, on_change, empty
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        self.lay.addLayout(self.rows)
        add = QHBoxLayout()
        add.setSpacing(8)
        self.edits = []
        for key, placeholder in fields:
            e = QLineEdit()
            e.setPlaceholderText(placeholder)
            e.returnPressed.connect(self._add)
            self.edits.append((key, e))
            add.addWidget(e, 1)
        add.addWidget(Button("Add", "secondary", "plus", self._add))
        self.lay.addLayout(add)
        self._render()

    def _render(self):
        clear_layout(self.rows)
        if not self.items:
            self.rows.addWidget(label(self.empty, "callout"))
        for idx, item in enumerate(self.items):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 4, 4, 4)
            rl.setSpacing(10)
            if isinstance(item, str):
                rl.addWidget(label(item), 1)
            else:
                vals = [str(item.get(k, "")) for k, _ in self.fields]
                rl.addWidget(label(vals[0]), 1)
                arrow = label()
                arrow.setPixmap(icons.pixmap("chevron-right", 14, p().text3))
                rl.addWidget(arrow)
                t = label(vals[1].replace("\n", " ")[:80])
                t.setStyleSheet("font-weight: 600;")
                rl.addWidget(t, 2)
            rl.addWidget(IconButton("trash", "Remove", lambda i=idx: self._remove(i), size=26, icon_size=14))
            row.setStyleSheet(f"QWidget {{ background: {p().surface2}; border-radius: 8px; }}")
            self.rows.addWidget(row)

    def _add(self):
        vals = {k: e.text().strip() for k, e in self.edits}
        if not all(vals.values()):
            return
        item = vals[self.fields[0][0]] if len(self.fields) == 1 else vals
        self.items.append(item)
        for _, e in self.edits:
            e.clear()
        self.edits[0][1].setFocus()
        self._render()
        self.on_change()

    def _remove(self, i):
        del self.items[i]
        self._render()
        self.on_change()


class DictionaryPage(Page):
    title = "Dictionary"
    subtitle = ("Teach Parrot your words. You can also just say “remember the name Siobhan”, or correct its text "
                "and let it learn.")
    icon = "book"

    def build(self):
        mem = self.app.memory
        save = mem.save
        terms = self.card("Words to spell exactly", "Names, products and jargon. Parrot always uses these spellings.")
        self._editors = []
        terms.add(self._editor([("term", "e.g. Siobhan, Kubernetes, GPT-4o")], "terms", save, "No words yet."))
        reps = self.card("Replacements", "When Parrot hears or writes the left side, it types the right side. "
                         "Corrections it learns from you appear here too.")
        reps.add(self._editor([("from", "When it writes…"), ("to", "…type this")], "replacements", save,
                              "No replacements yet."))
        snips = self.card("Voice snippets", "Say the trigger on its own and Parrot types the text.")
        snips.add(self._editor([("trigger", "Say… (e.g. “my address”)"), ("text", "…to type this")], "snippets",
                               save, "No snippets yet."))

    def _editor(self, fields, key: str, save, empty: str) -> _ListEditor:
        editor = _ListEditor(fields, self.app.memory.data.setdefault(key, []), save, empty)
        self._editors.append((editor, key))
        return editor

    def refresh(self):
        """Show what Parrot learned meanwhile (a correction it picked up, "remember the name ...")."""
        super().refresh()
        for editor, key in self._editors:
            editor.items = self.app.memory.data.setdefault(key, [])
            editor._render()
