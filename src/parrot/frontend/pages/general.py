"""General: appearance, the parrot, languages, email sign-off, startup."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton, QWidget

from parrot import config
from parrot.backend.core import lang
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import Segmented, SettingRow, Toggle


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
        you.add(SettingRow("Your name", "Used for greetings and email sign-offs. Leave it empty to use the "
                           "name on this computer's account.", name))
        look = self.card("Appearance")
        seg = Segmented([("system", "System"), ("light", "Light"), ("dark", "Dark")], s.get("theme") or "system")
        seg.changed.connect(lambda v: (s.set("theme", v), self.app.apply_theme()))
        look.add(SettingRow("Theme", "Follow your system, or pick one.", seg))
        look.add(SettingRow("Show the desktop parrot", "A little parrot that shows what Parrot is doing. Click it "
                            "for quick actions; drag it anywhere.",
                            self.track(Toggle(bool(s.get("desktop_parrot", True)),
                                              lambda on: self.app.set_parrot_visible(on)), "desktop_parrot", True)))
        style = Segmented([("classic", "Original"), ("modern", "Cartoon")], s.get("parrot_style") or "classic")
        style.changed.connect(lambda v: (s.set("parrot_style", v), self.app.set_parrot_style(v)))
        look.add(SettingRow("Parrot style", "Original is the illustrated parrot. Cartoon is a simpler drawn "
                            "character.", style))
        look.add(SettingRow("Fly to my cursor", "When you press the shortcut, the parrot flies next to where the "
                            "text will appear (or to your pointer).", self.setting_toggle("parrot_follows_cursor", True)))
        look.add(SettingRow("Status bubble", "The small bubble that shows Listening, Polishing and the result.",
                            self.setting_toggle("show_overlay", True)))
        look.add(SettingRow("Daily usage note", "Once a day: yesterday's dictations, words and estimated cost.",
                            self.setting_toggle("daily_usage_summary", True)))
        has_notch = config.IS_MAC and self.ctrl.platform.notch() is not None
        life = self.card("The parrot's life", "Little things the parrot does on its own. Switch off anything you "
                         "don't want; it always gets out of your way the moment you touch the mouse or keyboard.")
        if has_notch:
            life.add(SettingRow("Nest in the notch", "The camera notch is the parrot's home. It flies out to your "
                                "cursor when you dictate and back in when it's done. Off: it rests where you last "
                                "put it on the desktop.",
                                self.track(Toggle(bool(s.get("notch_mode", True)),
                                                  lambda on: self.app.set_notch_mode(on)), "notch_mode", True)))
            life.add(SettingRow("Peek out of the notch", "Every minute or two it leans out of the notch, preens its "
                                "feathers and goes back in.",
                                self.setting_toggle("notch_peek", True)))
            life.add(SettingRow("Come out when I point at the notch", "Rest the pointer on the notch and the "
                                "parrot steps out. Click it for its menu, double-click to dictate.",
                                self.setting_toggle("notch_hover", True)))
        life.add(SettingRow("A nest at its perch", "When the parrot lives on the desktop, it sits in a little "
                            "nest where you put it, and the nest stays there while it flies to your cursor."
                            if has_notch else
                            "The parrot sits in a little nest where you put it, and the nest stays there while "
                            "it flies to your cursor.",
                            self.setting_toggle("perch_nest", True)))
        life.add(SettingRow("Eat seeds when I'm away", "After a minute and a half without input it flies down, "
                            "scatters a few seeds and pecks them up.",
                            self.setting_toggle("parrot_forages", True)))
        life.add(SettingRow("Chase bugs when I'm away", "A ladybug or beetle runs along the bottom of the screen; "
                            "the parrot catches it and carries it home.",
                            self.setting_toggle("parrot_hunts", True)))
        langs = self.card("Languages", "Pick every language you dictate in. Parrot keeps mixed speech "
                          "(like Hinglish) exactly as you speak it.")
        langs.add(LanguageChips(lang.spoken_languages(s), lambda sel: s.set("spoken_languages", list(sel))))
        out = QComboBox()
        for choice in config.LANGUAGE_CHOICES:               # saved as before: "Same as spoken" means no translation
            out.addItem("Don't translate" if choice == "Same as spoken" else f"Translate to {choice}", choice)
        out.setCurrentIndex(max(0, out.findData(s.get("output_language") or "Same as spoken")))
        out.currentIndexChanged.connect(lambda _i: s.set("output_language", out.currentData()))
        out.setFixedWidth(220)
        langs.add(SettingRow("Translate what I dictate", "Leave on “Don't translate” and Parrot writes what you "
                             "said, in the language you said it. Pick a language only if you want every dictation "
                             "translated into it. For Hindi, Telugu or Tamil in English letters, see Writing "
                             "styles: that is not a translation.", out))
        tr = QComboBox()
        tr.addItems([x for x in config.LANGUAGE_CHOICES if x != "Same as spoken"])
        tr.setCurrentText(s.get("translate_to") or "English")
        tr.currentTextChanged.connect(lambda v: s.set("translate_to", v))
        tr.setFixedWidth(220)
        langs.add(SettingRow("Translate button", "Only for the Translate button in the parrot's menu, when you "
                             "select text and press it. It never changes what you dictate.", tr))
        mail = self.card("Email sign-off", "Used when you dictate emails in Outlook, Gmail, Mail…")
        closing = QComboBox()
        closing.setEditable(True)
        closing.addItems(["Best regards,", "Kind regards,", "Thanks,", "Many thanks,", "Cheers,", "Best,",
                          "Regards,", "Warm regards,"])
        closing.setCurrentText(s.get("signoff_closing") or "Best regards,")
        save_closing = lambda *_: s.set("signoff_closing", closing.currentText().strip())
        closing.activated.connect(save_closing)                       # picked from the list
        closing.lineEdit().editingFinished.connect(save_closing)      # or typed, once done
        closing.setFixedWidth(220)
        mail.add(SettingRow("Closing", "", closing))
        mail.add(SettingRow("Always add the sign-off", "Add it to full emails even if you didn't say it.",
                            self.setting_toggle("signoff_always")))
        start = self.card("Startup & updates")
        start.add(SettingRow("Start Parrot when I log in", "",
                             Toggle(bool(s.get("start_at_login")), lambda on: (s.set("start_at_login", on),
                                                                              self.app.apply_settings()))))
        start.add(SettingRow("Check for updates", "Parrot tells you when a new version is available.",
                             self.setting_toggle("check_updates", True)))
