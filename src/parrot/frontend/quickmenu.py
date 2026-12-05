"""The popover you get by clicking the parrot: status, one-click quick actions on your selection, writing
style, quick switches, and the main controls. It never takes focus (your selection and cursor stay put) and
closes when you click anywhere else."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from parrot.backend import platform as _platform
from parrot.backend.core import quick
from parrot.backend.platform.hotkeys import format_combo
from parrot.frontend import icons, theme
from parrot.frontend.bubble import soft_shadow
from parrot.frontend.floating import FloatingWindow
from parrot.frontend.theme import p, qcolor
from parrot.frontend.widgets import IconButton, Toggle, label

TILE_LABELS = {"fix": "Fix", "shorter": "Shorter", "friendlier": "Friendly", "formal": "Formal",
               "bullets": "Bullets", "translate": "Translate", "explain": "Explain", "summarize": "Summary"}
PERSONA_ICONS = {"code": "code", "chat": "message", "email": "mail", "docs": "pencil", "ai": "sparkles"}


class Tile(QAbstractButton):
    """Compact icon-over-label action tile."""

    def __init__(self, icon_name: str, text: str, on_click, parent=None):
        super().__init__(parent)
        self.icon_name, self.text_ = icon_name, text
        self.setFixedSize(70, 58)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(text)
        self._hover = False
        self.clicked.connect(lambda *_: on_click())

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        if self._hover or self.isDown():
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(qcolor(c.surface3 if self.isDown() else c.surface2))
            g.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        icons.paint(g, self.icon_name, QRectF((self.width() - 20) / 2, 9, 20, 20), c.accent if self._hover else c.text,
                    1.8)
        g.setFont(theme.font(10.5, theme.QFont.Weight.Medium))
        g.setPen(qcolor(c.text2 if not self._hover else c.text))
        g.drawText(QRectF(0, 33, self.width(), 20), Qt.AlignmentFlag.AlignCenter, self.text_)


class Chip(QPushButton):
    def __init__(self, text: str, icon_name: str, checked: bool, on_click, parent=None):
        super().__init__(" " + text.replace("&", "&&"), parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.icon_name = icon_name
        self.clicked.connect(lambda *_: on_click())
        self.refresh()

    def refresh(self):
        c = p()
        on = self.isChecked()
        self.setIcon(icons.icon(self.icon_name, c.accent if on else c.text2, 14))
        self.setIconSize(QSize(14, 14))
        self.setStyleSheet(
            f"QPushButton {{ border-radius: 14px; padding: 0 11px; min-height: 28px; font-size: 12px; "
            f"font-weight: {600 if on else 500}; color: {c.text if on else c.text2}; "
            f"background: {c.accent_soft if on else 'transparent'}; "
            f"border: 1px solid {c.accent if on else c.border_strong}; }}"
            f"QPushButton:hover {{ background: {c.accent_soft if on else c.surface2}; }}")


class QuickMenu(FloatingWindow):
    WIDTH = 324
    SHADOW = 20

    def __init__(self, app, anchor: QPoint, side: str):
        super().__init__(interactive=True, level="popup")
        self.app = app
        self.ctrl = app.controller
        self.settings = app.settings
        self.alive = True
        body = QWidget(self)
        body.setObjectName("menuBody")
        body.setStyleSheet("#menuBody { background: transparent; }")
        self.body = body
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        self._build(lay)
        body.adjustSize()
        bw = self.WIDTH
        bh = body.sizeHint().height()
        s = self.SHADOW
        self.setFixedSize(bw + 2 * s, bh + 2 * s)
        body.setGeometry(s, s, bw, bh)
        self._panel = QRectF(s, s, bw, bh)
        self._place(anchor, side)
        # appear: fade + slight rise
        self.setWindowOpacity(0.0)
        self.show()
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(150)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()
        self._armed = False
        QTimer.singleShot(300, self._arm)
        self._presses = None
        self._watch = QTimer(self, interval=30)
        self._watch.timeout.connect(self._check_outside)
        self._watch.start()

    # ------------------------------------------------------------------ content
    def _section(self, lay, text):
        lay.addSpacing(2)
        lay.addWidget(label(text.upper(), "overline"))

    def _build(self, lay: QVBoxLayout):
        c = p()
        enabled = self.ctrl.enabled
        head = QHBoxLayout()
        head.setSpacing(8)
        dot = label("●")
        dot.setStyleSheet(f"color: {c.accent if enabled else c.text3}; font-size: 11px;")
        head.addWidget(dot)
        title = label("Ready" if enabled else "Paused", "headline")
        head.addWidget(title)
        hk = label(format_combo(self.settings.get("hotkey") or ""), "callout")
        hk.setStyleSheet(f"color: {c.text3}; font-size: 12px;")
        head.addWidget(hk)
        head.addStretch(1)
        head.addWidget(IconButton("settings", "Open Parrot", self._open_main, size=28))
        head.addWidget(IconButton("power", "Quit Parrot", lambda: self._do(self.app.quit), size=28))
        # the way out that needs no explaining. A click anywhere else closes the menu too, and so does a second
        # click on the parrot, but a new user has to be told those; an X they already know.
        self.close_button = IconButton("x", "Close this menu", self.close_menu, size=28)
        head.addWidget(self.close_button)
        lay.addLayout(head)
        # listen buttons
        row = QHBoxLayout()
        row.setSpacing(8)
        listen = QPushButton("  Dictate")
        listen.setProperty("kind", "primary")
        listen.setIcon(icons.icon("mic", c.accent_text, 16))
        listen.setCursor(Qt.CursorShape.PointingHandCursor)
        listen.clicked.connect(lambda: self._do(lambda: self.ctrl.start_hands_free("dictate")))
        ask = QPushButton("  Ask or command")
        ask.setProperty("kind", "secondary")
        ask.setIcon(icons.icon("sparkles", c.command, 16))
        ask.setCursor(Qt.CursorShape.PointingHandCursor)
        ask.clicked.connect(lambda: self._do(lambda: self.ctrl.start_hands_free("command")))
        row.addWidget(listen, 1)
        row.addWidget(ask, 1)
        lay.addLayout(row)
        # quick actions
        self._section(lay, "Selected text")
        grid = QGridLayout()
        grid.setSpacing(2)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, a in enumerate(quick.ACTIONS):
            t = Tile(a.icon, TILE_LABELS.get(a.id, a.label), lambda aid=a.id: self._do(lambda: self.ctrl.quick_action(aid)))
            t.setToolTip(a.label)
            grid.addWidget(t, i // 4, i % 4)
        lay.addLayout(grid)
        # writing style
        self._section(lay, "Writing style")
        pinned = self.settings.get("pinned_persona")
        wrap = _FlowRow()
        wrap.add(Chip("Auto", "wand", not pinned, lambda: self._pin(None)))
        for persona in self.app.personas.get("personas") or []:
            if persona.get("enabled", True):
                wrap.add(Chip(persona["name"], PERSONA_ICONS.get(persona.get("id"), "sparkles"),
                              pinned == persona.get("id"), lambda pid=persona.get("id"): self._pin(pid)))
        lay.addWidget(wrap)
        # switches
        self._section(lay, "Quick settings")
        for text, key, icon_name in (("Read answers aloud", "speak_answers", "volume"),
                                     ("See my screen when I ask", "screen_context", "eye"),
                                     ("Listen for “Hey Parrot”", "wake_word", "mic"),
                                     ("Sounds", "sound_style", "headphones")):
            r = QHBoxLayout()
            r.setSpacing(10)
            ic = label()
            ic.setPixmap(icons.pixmap(icon_name, 16, c.text2))
            r.addWidget(ic)
            r.addWidget(label(text), 1)
            val = (self.settings.get(key) != "off") if key == "sound_style" else bool(self.settings.get(key))
            r.addWidget(Toggle(val, lambda on, k=key: self._toggle(k, on)))
            lay.addLayout(r)
        # footer
        lay.addSpacing(2)
        foot = QHBoxLayout()
        foot.setSpacing(2)
        pause = QPushButton("Resume" if not enabled else "Pause")
        pause.setProperty("kind", "ghost")
        pause.setIcon(icons.icon("play" if not enabled else "pause", c.text2, 14))
        pause.clicked.connect(lambda: self._do(lambda: self.app.set_enabled(not self.ctrl.enabled)))
        hide = QPushButton("Hide parrot")
        hide.setProperty("kind", "ghost")
        hide.setIcon(icons.icon("eye-off", c.text2, 14))
        hide.clicked.connect(lambda: self._do(self.app.toggle_parrot))
        copy = QPushButton("Copy last")
        copy.setProperty("kind", "ghost")
        copy.setIcon(icons.icon("copy", c.text2, 14))
        copy.setToolTip("Copy your last dictation")
        copy.clicked.connect(lambda: self._do(self._copy_last))
        for b in (pause, hide, copy):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("padding: 6px 7px;")              # three labelled buttons share one narrow row
            foot.addWidget(b)
        foot.addStretch(1)
        lay.addLayout(foot)

    # ------------------------------------------------------------------ actions
    def _do(self, fn):
        self.close_menu()
        QTimer.singleShot(60, fn)

    def _open_main(self):
        self._do(self.app.open_main)

    def _copy_last(self):
        last = self.ctrl.last_dictation()
        if last and last.get("text"):
            self.ctrl.platform.set_clipboard(last["text"])
            self.ctrl.ui.show("done", "Copied last dictation", last["text"][:80], duration=1.8)
        else:
            self.ctrl.ui.show("info", "Nothing dictated yet", duration=1.8)

    def _pin(self, pid):
        self.settings.set("pinned_persona", pid)
        self.app.refresh_ui()
        self._do(lambda: None)

    def _toggle(self, key, on):
        if key == "sound_style":
            if on:
                self.settings.set("sound_style", self.settings.get("last_sound_style") or "chirps")
            else:
                if self.settings.get("sound_style") != "off":
                    self.settings.set("last_sound_style", self.settings.get("sound_style"))
                self.settings.set("sound_style", "off")
        else:
            self.settings.set(key, bool(on))
            if key == "screen_context" and on:
                plat = _platform.get()
                if plat.permissions().get("screen") == "denied":
                    plat.request_permission("screen")
            if key == "wake_word":
                self.app.apply_settings()               # opens or closes the always-listening microphone
        self.app.refresh_ui()

    # ------------------------------------------------------------------ geometry & closing
    def _place(self, anchor: QPoint, side: str):
        s = self.SHADOW
        gap = 66
        if side == "below":
            x = anchor.x() - self.width() // 2
            y = anchor.y() + 18 - s
        else:
            x = anchor.x() + gap - s if side == "right" else anchor.x() - gap - self.width() + s
            y = anchor.y() - self.height() // 2
        r = self.screen_rect(anchor)
        x = max(r.left() + 6 - s, min(x, r.right() - self.width() + s - 6))
        y = max(r.top() + 6 - s, min(y, r.bottom() - self.height() + s - 6))
        self.move(int(x), int(y))

    def _arm(self):
        self._armed = True
        self._presses = self._count_presses()

    @staticmethod
    def _count_presses():
        try:
            return _platform.get().mouse_presses()
        except Exception:
            return None

    def _check_outside(self):
        if not self._armed or not self.alive:
            return
        try:
            down = _platform.get().mouse_down_anywhere()
        except Exception:
            down = False
        presses = self._count_presses()            # a click that was over before this look still counts
        if presses is not None and presses != self._presses:
            self._presses, down = presses, True
        if not down:
            return
        from PySide6.QtGui import QCursor
        pos = QCursor.pos()
        inside = self.geometry().contains(pos)
        parrot = getattr(self.app, "parrot", None)
        on_parrot = parrot is not None and parrot.isVisible() and parrot.geometry().contains(pos)
        if not inside and not on_parrot:
            self.close_menu()

    def close_menu(self):
        if not self.alive:
            return
        self.alive = False
        self._watch.stop()
        self.app.menu_closed()
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(110)
        anim.setStartValue(self.windowOpacity())
        anim.setEndValue(0.0)
        anim.finished.connect(self.deleteLater)
        anim.finished.connect(self.hide)
        anim.start()
        self._close_anim = anim

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        soft_shadow(g, self._panel, 16, c.dark, depth=18, offset=6)
        path = QPainterPath()
        path.addRoundedRect(self._panel, 16, 16)
        g.setBrush(qcolor(c.surface if not c.dark else c.surface))
        g.setPen(QPen(qcolor(c.float_border), 1))
        g.drawPath(path)


class _FlowRow(QWidget):
    """Wraps chips onto as many lines as needed."""

    def __init__(self, width: int = 292):
        super().__init__()
        self._w = width
        self._items = []
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(6)

    def add(self, w):
        self._items.append(w)
        self._relayout()

    def _relayout(self):
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.layout():
                while it.layout().count():
                    it.layout().takeAt(0)
        row, used = None, 0
        for w in self._items:
            ww = w.sizeHint().width()
            if row is None or used + ww > self._w:
                row = QHBoxLayout()
                row.setSpacing(6)
                row.setContentsMargins(0, 0, 0, 0)
                row.addStretch(1)
                self._lay.addLayout(row)
                used = 0
            row.insertWidget(row.count() - 1, w)
            used += ww + 6
