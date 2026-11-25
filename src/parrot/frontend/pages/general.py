"""General: appearance, the parrot, languages, email sign-off, startup."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QPushButton, QWidget

from parrot import config
from parrot.backend.core import lang
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import Segmented, SettingRow, Toggle, label


class LanguageChips(QWidget):
    """Multi-select chips for the languages the user speaks."""

    def __init__(self, selected: list, on_change):
        super().__init__()
        from PySide6.QtWidgets import QGridLayout
        self.on_change = on_change
        self.selected = list(selected)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.buttons = {}
        for i, (code, (en, native)) in enumerate(lang.LANGS.items()):
            b = QPushButton(en if en == native else f"{en} · {native}")
            b.setCheckable(True)
            b.setChecked(code in self.selected)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, cd=code: self._toggle(cd))
            self.buttons[code] = b
            grid.addWidget(b, i // 3, i % 3)
        self._paint()

    def _toggle(self, code):
        if code in self.selected:
            self.selected.remove(code)
        else:
            self.selected.append(code)
        self._paint()
        self.on_change(self.selected)

    def _paint(self):
        from parrot.frontend.theme import p
        c = p()
        for code, b in self.buttons.items():
            on = code in self.selected
            b.setChecked(on)
            b.setStyleSheet(f"QPushButton {{ border-radius: 9px; min-height: 32px; font-size: 12.5px; "
                            f"background: {c.accent_soft if on else c.surface}; color: {c.text}; "
                            f"border: 1px solid {c.accent if on else c.border_strong}; font-weight: {600 if on else 400}; }}"
                            f"QPushButton:hover {{ border-color: {c.accent}; }}")


class GeneralPage(Page):
    title = "General"
    subtitle = "How Parrot looks and behaves."
    icon = "settings"

    def build(self):
        s = self.settings
        you = self.card("About you")
        name = QLineEdit(s.get("signoff_name") or "")
        name.setPlaceholderText(self.ctrl.platform.user_full_name() or "Your name")
        name.setFixedWidth(220)
        name.editingFinished.connect(lambda: s.set("signoff_name", name.text().strip() or None))
        you.add(SettingRow("Your name", "Parrot greets you by it and signs your emails with it. Empty: the name "
                           "on this computer's account.", name))
        look = self.card("Appearance")
        seg = Segmented([("system", "System"), ("light", "Light"), ("dark", "Dark")], s.get("theme") or "system")
        seg.changed.connect(lambda v: (s.set("theme", v), self.app.apply_theme()))
        look.add(SettingRow("Theme", "Follow your system, or pick one.", seg))
        look.add(SettingRow("Show the desktop parrot", "A little parrot that shows what Parrot is doing. Click it "
                            "for quick actions; drag it anywhere.",
                            Toggle(bool(s.get("desktop_parrot", True)), lambda on: self.app.set_parrot_visible(on))))
        style = Segmented([("classic", "Original"), ("modern", "Cartoon")], s.get("parrot_style") or "classic")
        style.changed.connect(lambda v: (s.set("parrot_style", v), self.app.set_parrot_style(v)))
        look.add(SettingRow("Parrot style", "Original is the illustrated parrot. Cartoon is a simpler drawn "
                            "character.", style))
        look.add(SettingRow("Fly to my cursor", "When you press the shortcut, the parrot flies next to where the "
                            "text will appear (or to your pointer).", Toggle(bool(s.get("parrot_follows_cursor", True)),
                                                   lambda on: s.set("parrot_follows_cursor", on))))
        look.add(SettingRow("Status bubble", "The small bubble that shows Listening, Polishing and the result.",
                            Toggle(bool(s.get("show_overlay", True)), lambda on: s.set("show_overlay", on))))
        look.add(SettingRow("Daily usage note", "Once a day: yesterday's dictations, words and estimated cost.",
                            Toggle(bool(s.get("daily_usage_summary", True)),
                                   lambda on: s.set("daily_usage_summary", on))))
        has_notch = config.IS_MAC and self.ctrl.platform.notch() is not None
        life = self.card("The parrot's life", "Little things the parrot does on its own. Switch off anything you "
                         "don't want; it always gets out of your way the moment you touch the mouse or keyboard.")
        if has_notch:
            life.add(SettingRow("Nest in the notch", "The camera notch is the parrot's home. It flies out to your "
                                "cursor when you dictate and back in when it's done. Off: it rests where you last "
                                "put it on the desktop.",
                                Toggle(bool(s.get("notch_mode", True)), lambda on: self.app.set_notch_mode(on))))
            life.add(SettingRow("Peek out of the notch", "Every minute or two it leans out of the notch, preens its "
                                "feathers and goes back in.",
                                Toggle(bool(s.get("notch_peek", True)), lambda on: s.set("notch_peek", on))))
        else:
            life.add(SettingRow("A nest at its perch", "The parrot sits in a little nest where you put it, and the "
                                "nest stays there while it flies to your cursor.",
                                Toggle(bool(s.get("perch_nest", True)), lambda on: s.set("perch_nest", on))))
        life.add(SettingRow("Eat seeds when I'm away", "After a minute and a half without input it flies down, "
                            "scatters a few seeds and pecks them up.",
                            Toggle(bool(s.get("parrot_forages", True)), lambda on: s.set("parrot_forages", on))))
        life.add(SettingRow("Chase bugs when I'm away", "A ladybird or beetle runs along the bottom of the screen; "
                            "the parrot catches it and carries it home.",
                            Toggle(bool(s.get("parrot_hunts", True)), lambda on: s.set("parrot_hunts", on))))
        langs = self.card("Languages", "Pick every language you dictate in. Parrot keeps mixed speech "
                          "(like Hinglish) exactly as you speak it.")
        langs.add(LanguageChips(lang.spoken_languages(s), lambda sel: s.set("spoken_languages", list(sel))))
        out = QComboBox()
        out.addItems(config.LANGUAGE_CHOICES)
        out.setCurrentText(s.get("output_language") or "Same as spoken")
        out.currentTextChanged.connect(lambda v: s.set("output_language", v))
        out.setFixedWidth(220)
        langs.add(SettingRow("Write my text in", "Translate everything you dictate into one language.", out))
        tr = QComboBox()
        tr.addItems([x for x in config.LANGUAGE_CHOICES if x != "Same as spoken"])
        tr.setCurrentText(s.get("translate_to") or "English")
        tr.currentTextChanged.connect(lambda v: s.set("translate_to", v))
        tr.setFixedWidth(220)
        langs.add(SettingRow("Translate quick action", "The language for Translate in the parrot's menu.", tr))
        mail = self.card("Email sign-off", "Used when you dictate emails in Outlook, Gmail, Mail…")
        closing = QComboBox()
        closing.setEditable(True)
        closing.addItems(["Best regards,", "Kind regards,", "Thanks,", "Many thanks,", "Cheers,", "Best,",
                          "Regards,", "Warm regards,"])
        closing.setCurrentText(s.get("signoff_closing") or "Best regards,")
        closing.currentTextChanged.connect(lambda v: s.set("signoff_closing", v.strip()))
        closing.setFixedWidth(220)
        mail.add(SettingRow("Closing", "", closing))
        mail.add(SettingRow("Always add the sign-off", "Add it to full emails even if you didn't say it.",
                            Toggle(bool(s.get("signoff_always")), lambda on: s.set("signoff_always", on))))
        start = self.card("Startup & updates")
        start.add(SettingRow("Start Parrot when I log in", "",
                             Toggle(bool(s.get("start_at_login")), lambda on: (s.set("start_at_login", on),
                                                                              self.app.apply_settings()))))
        start.add(SettingRow("Check for updates", "Parrot tells you when a new version is available.",
                             Toggle(bool(s.get("check_updates", True)), lambda on: s.set("check_updates", on))))


_ = (QHBoxLayout, label)
