"""Reusable UI components built on the design system (theme.py) - one look everywhere."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from parrot.frontend import icons, theme
from parrot.frontend.theme import p, qcolor


class WheelGuard(QObject):
    """Scrolling a settings page must not change the pickers and sliders the pointer passes over: one notch
    on a language picker would change what every dictation is written in, with nothing to show for it. The
    wheel goes to the page behind instead; a picker is changed by opening it, a slider by dragging."""

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QSlider)):
            parent = obj.parentWidget()
            if parent is not None:
                QApplication.sendEvent(parent, e)
            return True
        return False


def label(text: str = "", role: str = "", wrap: bool = False, selectable: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    if selectable:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def hbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0), stretch_at: int | None = None) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for i, w in enumerate(widgets):
        if stretch_at == i:
            lay.addStretch(1)
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def vbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


class Card(QFrame):
    def __init__(self, parent=None, padding: int = 20, spacing: int = 14):
        super().__init__(parent)
        self.setObjectName("Card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(padding, padding, padding, padding)
        self.lay.setSpacing(spacing)

    def add(self, w):
        if isinstance(w, QWidget):
            self.lay.addWidget(w)
        else:
            self.lay.addLayout(w)
        return w


def divider() -> QFrame:
    d = QFrame()
    d.setObjectName("Divider")
    return d


class Spinner(QWidget):
    """A smooth indeterminate spinner (arc), sized to sit inside buttons and rows."""

    def __init__(self, size: int = 16, color: str | None = None, parent=None):
        super().__init__(parent)
        self._angle = 0.0
        self._color = color
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def start(self):
        self._timer.start()
        self.show()

    def stop(self):
        self._timer.stop()
        self.hide()

    def _tick(self):
        self._angle = (self._angle + 7.5) % 360
        self.update()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        pen = QPen(qcolor(self._color or p().accent), max(1.6, w / 9))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        g.setPen(pen)
        r = QRectF(2, 2, w - 4, w - 4)
        g.drawArc(r, int(-self._angle * 16), int(-260 * 16 * (0.55 + 0.45 * abs(math.sin(math.radians(self._angle))))))


class Button(QPushButton):
    """kind: primary | secondary | ghost | danger. Optional icon; set_busy() shows a spinner and disables it."""

    def __init__(self, text: str = "", kind: str = "secondary", icon_name: str | None = None,
                 on_click: Callable | None = None, parent=None, height: int = 34):
        super().__init__(text, parent)
        self.setProperty("kind", kind)
        self.kind = kind
        self.icon_name = icon_name
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(height)
        self._label = text
        self._spinner: Spinner | None = None
        if icon_name:
            self._apply_icon()
        if on_click:
            self.clicked.connect(lambda *_: on_click())

    def _icon_color(self) -> str:
        c = p()
        return {"primary": c.accent_text, "danger": c.danger, "ghost": c.text2}.get(self.kind, c.text)

    def _apply_icon(self):
        self.setIcon(icons.icon(self.icon_name, self._icon_color(), 16))
        self.setIconSize(QSize(16, 16))

    def refresh_theme(self):
        if self.icon_name:
            self._apply_icon()

    def set_busy(self, busy: bool, text: str | None = None):
        if busy:
            if self._spinner is None:
                self._spinner = Spinner(14, p().accent_text if self.kind == "primary" else p().accent, self)
            self.setEnabled(False)
            self.setText("   " + (text or self._label))
            self._spinner.move(12, (self.height() - 14) // 2)
            self._spinner.start()
        else:
            if self._spinner:
                self._spinner.stop()
            self.setEnabled(True)
            self.setText(text or self._label)
            if text:
                self._label = text


def focus_ring(g: QPainter, widget: QWidget, radius: float) -> None:
    """The outline that shows which hand-drawn control the keyboard is on (Qt draws none for these)."""
    if not widget.hasFocus():
        return
    g.setBrush(Qt.BrushStyle.NoBrush)
    g.setPen(QPen(qcolor(p().accent), 2))
    g.drawRoundedRect(QRectF(widget.rect()).adjusted(1, 1, -1, -1), radius, radius)


class IconButton(QAbstractButton):
    """Round, icon-only ghost button with a tooltip."""

    def __init__(self, icon_name: str, tooltip: str = "", on_click: Callable | None = None, size: int = 30,
                 icon_size: int = 16, color: str | None = None, parent=None):
        super().__init__(parent)
        self.icon_name, self._icon_size, self._color = icon_name, icon_size, color
        self.setFixedSize(size, size)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)              # an icon alone says nothing to a screen reader
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False
        if on_click:
            self.clicked.connect(lambda *_: on_click())

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        if self._hover or self.isDown():
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(qcolor(c.surface3 if self.isDown() else c.surface2))
            g.drawRoundedRect(QRectF(self.rect()), self.width() / 2.6, self.height() / 2.6)
        s = self._icon_size
        r = QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)
        icons.paint(g, self.icon_name, r, self._color or (c.text if self._hover else c.text2))
        focus_ring(g, self, self.width() / 2.6)


class Toggle(QAbstractButton):
    """iOS-style switch with a springy knob."""

    def __init__(self, checked: bool = False, on_toggle: Callable[[bool], None] | None = None, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(40, 24)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self.toggled.connect(self._animate)
        if on_toggle:
            self.toggled.connect(on_toggle)

    def _get(self):
        return self._pos

    def _set(self, v):
        self._pos = v
        self.update()

    knob = Property(float, _get, _set)

    def _animate(self, checked):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def set_silently(self, checked: bool):
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        self._pos = 1.0 if checked else 0.0
        self.update()

    def sizeHint(self):
        return QSize(40, 24)

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        t = max(0.0, min(1.0, self._pos))
        off, on = qcolor(c.surface3 if not c.dark else c.border_strong), qcolor(c.accent)
        track = QColor(int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
                       int(off.blue() + (on.blue() - off.blue()) * t))
        if not self.isEnabled():
            track.setAlphaF(0.45)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(track)
        g.drawRoundedRect(QRectF(0, 0, 40, 24), 12, 12)
        x = 2 + self._pos * 16
        g.setBrush(QColor(0, 0, 0, 40))
        g.drawEllipse(QRectF(x, 3, 20, 20))
        g.setBrush(QColor("#FFFFFF"))
        g.drawEllipse(QRectF(x, 2, 20, 20))
        focus_ring(g, self, 11)


class Segmented(QWidget):
    """A segmented control: a row of options with a sliding highlight."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, parent=None):
        super().__init__(parent)
        self.options = options               # [(value, label)]
        self.value = value
        self._x = float(self._index(value))
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)          # Tab reaches it, the arrow keys change it
        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        fm = self.fontMetrics()
        self.setMinimumWidth(sum(fm.horizontalAdvance(lb) + 28 for _, lb in options) + 6)

    def _index(self, v):
        return next((i for i, (val, _) in enumerate(self.options) if val == v), 0)

    def _gp(self):
        return self._x

    def _sp(self, v):
        self._x = v
        self.update()

    pos = Property(float, _gp, _sp)

    def set_value(self, v: str, emit: bool = False):
        self.value = v
        self._anim.stop()
        self._anim.setStartValue(self._x)
        self._anim.setEndValue(float(self._index(v)))
        self._anim.start()
        if emit:
            self.changed.emit(v)

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1}.get(e.key())
        if step is None:
            super().keyPressEvent(e)
            return
        i = max(0, min(len(self.options) - 1, self._index(self.value) + step))
        if self.options[i][0] != self.value:
            self.set_value(self.options[i][0], emit=True)

    def focusInEvent(self, e):
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def mousePressEvent(self, e):
        w = (self.width() - 6) / len(self.options)
        i = int(max(0, min(len(self.options) - 1, (e.position().x() - 3) // w)))
        if self.options[i][0] != self.value:
            self.set_value(self.options[i][0], emit=True)

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(qcolor(c.surface3 if not c.dark else c.surface2))
        g.drawRoundedRect(QRectF(self.rect()), 9, 9)
        w = (self.width() - 6) / len(self.options)
        sel = QRectF(3 + self._x * w, 3, w, self.height() - 6)
        g.setBrush(QColor(0, 0, 0, 22))
        g.drawRoundedRect(sel.translated(0, 1), 7, 7)
        g.setBrush(qcolor(c.surface if not c.dark else c.border_strong))
        g.drawRoundedRect(sel, 7, 7)
        g.setFont(theme.font(12.5, theme.QFont.Weight.Medium))
        for i, (_, lb) in enumerate(self.options):
            active = abs(self._x - i) < 0.5
            g.setPen(qcolor(c.text if active else c.text2))
            g.drawText(QRectF(3 + i * w, 0, w, self.height()), Qt.AlignmentFlag.AlignCenter, lb)
        focus_ring(g, self, 9)


class SettingRow(QWidget):
    """Title + optional description on the left, a control on the right."""

    def __init__(self, title: str, description: str = "", control: QWidget | None = None,
                 icon_name: str | None = None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(12)
        if icon_name:
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, 18, p().text2))
            ic.setFixedWidth(22)
            ic.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            lay.addWidget(ic)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = label(title, "body_strong")
        self.title.setStyleSheet("font-weight: 600;")
        text.addWidget(self.title)
        self.desc = label(description, "callout", wrap=True)
        self.desc.setVisible(bool(description))
        text.addWidget(self.desc)
        lay.addLayout(text, 1)
        if control is not None:
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
            if not control.accessibleName():           # a switch or a slider is named by the row it sits in
                control.setAccessibleName(title)
                control.setAccessibleDescription(description)
        self.control = control

    def set_description(self, text: str) -> None:
        self.desc.setText(text)
        self.desc.setVisible(bool(text))


PILL_INK_DARKER = 170        # percent, for QColor.darker: brings the tones to 4.5:1 or better on their tints


class Pill(QLabel):
    """Small rounded badge."""

    def __init__(self, text: str, tone: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # as tall as its text, wherever it is put: stretched by a layout it reads as a disabled button
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_tone(tone)

    def set_tone(self, tone: str):
        c = p()
        fg, bg = {
            "accent": (c.accent, c.accent_soft), "warn": (c.warn, theme.with_alpha(c.warn, 0.14)),
            "danger": (c.danger, theme.with_alpha(c.danger, 0.12)), "info": (c.info, theme.with_alpha(c.info, 0.12)),
            "neutral": (c.text2, c.surface2),
        }.get(tone, (c.text2, c.surface2))
        if not c.dark and tone in ("accent", "warn", "danger", "info"):
            fg = QColor(fg).darker(PILL_INK_DARKER).name()     # small coloured text on a light tint: readable
        # the radius must stay under half the height, or Qt draws square corners
        self.setStyleSheet(f"QLabel {{ color: {fg}; background: {bg}; border-radius: 8px; padding: 2px 8px; "
                           f"min-height: 14px; font-size: 11px; font-weight: 600; }}")


def confirm(parent, title: str, question: str) -> bool:
    """Ask before something that cannot be undone. One place, so every such question looks the same."""
    return QMessageBox.question(parent, title, question) == QMessageBox.StandardButton.Yes


class StatusLine(QWidget):
    """Icon + message used for inline feedback (ok / error / busy)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.spin = Spinner(14)
        self.spin.hide()
        self.ic = QLabel()
        self.text = label("", "callout", wrap=True)
        lay.addWidget(self.spin)
        lay.addWidget(self.ic)
        lay.addWidget(self.text, 1)
        self.hide()

    def busy(self, msg: str):
        self.ic.hide()
        self.spin.start()
        self._set(msg, p().text2)

    def ok(self, msg: str):
        self.spin.stop()
        self.ic.setPixmap(icons.pixmap("check-circle", 16, p().accent))
        self.ic.show()
        self._set(msg, p().accent)

    def error(self, msg: str):
        self.spin.stop()
        self.ic.setPixmap(icons.pixmap("alert", 16, p().danger))
        self.ic.show()
        self._set(msg, p().danger)

    def clear(self):
        self.spin.stop()
        self.hide()

    def _set(self, msg, color):
        self.text.setText(msg)
        self.text.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.show()


# --------------------------------------------------------------------------- shortcut recorder
_QT_KEYS = {Qt.Key.Key_Space: "space", Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter",
            Qt.Key.Key_Tab: "tab", Qt.Key.Key_Escape: "esc", Qt.Key.Key_Backspace: "backspace",
            Qt.Key.Key_Delete: "delete", Qt.Key.Key_Insert: "insert", Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end",
            Qt.Key.Key_PageUp: "pageup", Qt.Key.Key_PageDown: "pagedown", Qt.Key.Key_Up: "up",
            Qt.Key.Key_Down: "down", Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right", Qt.Key.Key_Pause: "pause"}


def combo_from_event(e) -> str | None:
    """QKeyEvent -> "ctrl+shift+space" (None while only modifiers are held)."""
    key = e.key()
    if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr):
        return None
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F20:
        name = f"f{key - Qt.Key.Key_F1 + 1}"
    elif key in _QT_KEYS:
        name = _QT_KEYS[key]
    else:
        txt = QKeySequence(key).toString().lower()
        if len(txt) != 1:
            return None
        name = txt
    mods = e.modifiers()
    parts = []
    # On macOS Qt maps ⌘ to ControlModifier and ⌃ to MetaModifier.
    if theme.IS_MAC:
        if mods & Qt.KeyboardModifier.MetaModifier:
            parts.append("ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("cmd")
    else:
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")
        if mods & Qt.KeyboardModifier.MetaModifier:
            parts.append("win")
    return "+".join(parts + [name])


class ShortcutField(QLineEdit):
    """Click, then press the combination you want. Emits `captured(combo)`."""

    captured = Signal(str)

    def __init__(self, combo: str = "", parent=None):
        super().__init__(parent)
        from parrot.backend.platform.hotkeys import format_combo
        self._fmt = format_combo
        self.combo = combo
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(170)
        self._show()

    def _show(self, recording: bool = False):
        self.setText("Press keys…" if recording else (self._fmt(self.combo) or "Not set"))

    def focusInEvent(self, e):
        self._show(True)
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self._show(False)
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        combo = combo_from_event(e)
        if combo is None:
            return
        if combo == "esc":
            self.clearFocus()
            return
        self.combo = combo
        self.clearFocus()
        self._show(False)
        self.captured.emit(combo)

    def set_combo(self, combo: str):
        self.combo = combo
        self._show(False)


class KeyCaps(QWidget):
    """Renders a shortcut as key caps: ⌥ Space / Ctrl Space."""

    def __init__(self, combo: str, size: str = "md", parent=None):
        super().__init__(parent)
        self.set_combo(combo, size)

    def set_combo(self, combo: str, size: str = "md"):
        from parrot.backend.platform.hotkeys import parse_combo
        lay = self.layout() or QHBoxLayout(self)
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        try:
            mods, key = parse_combo(combo, allow_bare=True)
        except Exception:
            return
        order = ["ctrl", "alt", "shift", "cmd", "win"]
        sym = ({"ctrl": "⌃", "alt": "⌥", "shift": "⇧", "cmd": "⌘"} if theme.IS_MAC else
               {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "cmd": "Win"})
        caps = [sym[m] for m in order if m in mods] + [key.capitalize() if len(key) > 1 else key.upper()]
        c = p()
        fs, pad = (12, "3px 8px") if size == "md" else (15, "6px 12px")
        for cap in caps:
            lb = QLabel(cap)
            lb.setStyleSheet(f"QLabel {{ background: {c.surface}; border: 1px solid {c.border_strong}; "
                             f"border-bottom-width: 2px; border-radius: 6px; padding: {pad}; font-size: {fs}px; "
                             f"font-weight: 600; color: {c.text}; }}")
            lay.addWidget(lb)
        lay.addStretch(1)


def clear_layout(lay) -> None:
    """Empty a layout completely (nested layouts too); old widgets are hidden at once and deleted later."""
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())
            it.layout().deleteLater()


__all__ = ["Button", "IconButton", "Toggle", "Segmented", "SettingRow", "Card", "Pill", "Spinner", "StatusLine",
           "ShortcutField", "KeyCaps", "label", "hbox", "vbox", "divider", "QPointF"]
