"""The status bubble: what Parrot is doing, with your words appearing live as you speak.

Click-through (never intercepts the mouse), fades and resizes smoothly, sits beside its anchor (the parrot,
the notch island, or the bottom of the screen when the parrot is hidden).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen

from parrot.frontend import icons, theme
from parrot.frontend.floating import FloatingWindow
from parrot.frontend.theme import p, qcolor

STATE_COLORS = {"listening": "listen", "command": "command", "handsfree": "handsfree", "working": "accent",
                "done": "accent", "error": "warn", "info": "text3"}
STATE_ICONS = {"done": "check", "error": "alert", "info": "info", "command": "sparkles"}


def soft_shadow(g: QPainter, rect: QRectF, radius: float, dark: bool, depth: int = 14, offset: float = 4) -> None:
    """A smooth drop shadow for frameless panels (layered translucent rounded rects, eased falloff)."""
    g.setPen(Qt.PenStyle.NoPen)
    base = 0.11 if dark else 0.055
    for i in range(depth, 0, -1):
        k = (1 - i / depth) ** 2
        sh = QColor(0, 0, 0)
        sh.setAlphaF(base * k / 3)
        g.setBrush(sh)
        g.drawRoundedRect(rect.adjusted(-i * 0.8, -i * 0.5 + offset, i * 0.8, i + offset), radius + i, radius + i)


class Bubble(FloatingWindow):
    MAX_W = 340
    PAD = 14
    SHADOW = 18

    def __init__(self):
        super().__init__(interactive=False, level="status")
        self.state = "info"
        self.title = ""
        self.sub = ""
        self.live_mode = False
        self.side = "right"           # where the bubble sits relative to its anchor
        self._anchor = QPoint(0, 0)
        self._gap = 52
        self._hide_at = None
        self._shown_at = 0.0
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(160)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self._fade_done)
        self._hiding = False
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)
        self.setWindowOpacity(0.0)

    # ------------------------------------------------------------------ API
    def set_anchor(self, point: QPoint, side: str = "right", gap: int = 52) -> None:
        self._anchor, self.side, self._gap = point, side, gap
        if self.isVisible():
            self._place()

    def show_status(self, state: str, title: str, sub: str = "", duration=None) -> None:
        self.state, self.title, self.sub = state, title, " ".join((sub or "").split())
        self.live_mode = state in ("listening", "command", "handsfree", "working")
        self._hide_at = time.time() + duration if duration else None
        self._relayout()
        if not self.isVisible() or self._hiding:
            self._hiding = False
            self.show()
            self._fade.stop()
            self._fade.setStartValue(self.windowOpacity())
            self._fade.setEndValue(1.0)
            self._fade.start()
        self._timer.start()
        self.update()

    def update_live(self, text: str) -> None:
        if self.live_mode and text:
            self.sub = " ".join(text.split())
            self._relayout()
            self.update()

    def dismiss(self) -> None:
        if not self.isVisible() or self._hiding:
            return
        self._hiding = True
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _fade_done(self):
        if self._hiding:
            self.hide()
            self._timer.stop()

    def _tick(self):
        if self._hide_at and time.time() >= self._hide_at:
            self._hide_at = None
            self.dismiss()
        elif self.state in ("working",):
            self.update()

    # ------------------------------------------------------------------ layout
    def _fonts(self):
        return theme.font(13.5, theme.QFont.Weight.DemiBold), theme.font(12.5)

    def _wrap(self, text: str, fm: QFontMetricsF, max_w: float, max_lines: int, keep_end: bool) -> list[str]:
        words = text.split()
        if keep_end:
            words = words[::-1]
        lines, cur = [], ""
        for w in words:
            trial = (f"{w} {cur}" if keep_end else f"{cur} {w}").strip()
            if fm.horizontalAdvance(trial) <= max_w:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = w
                if len(lines) >= max_lines:
                    break
        if cur and len(lines) < max_lines:
            lines.append(cur)
        truncated = len(" ".join(lines).split()) < len(words)
        if keep_end:
            lines = lines[::-1]
            if truncated and lines:
                lines[0] = "…" + lines[0]
        elif truncated and lines:
            lines[-1] += "…"
        return lines

    def _relayout(self):
        ft, fs = self._fonts()
        fmt, fms = QFontMetricsF(ft), QFontMetricsF(fs)
        inner = self.MAX_W - 2 * self.PAD
        self._sub_lines = self._wrap(self.sub, fms, inner, 3 if self.live_mode else 2, keep_end=self.live_mode) \
            if self.sub else []
        title_w = fmt.horizontalAdvance(self.title) + 24
        sub_w = max([fms.horizontalAdvance(s) for s in self._sub_lines] or [0])
        w = min(self.MAX_W, max(title_w, sub_w) + 2 * self.PAD)
        self._lh_t, self._lh_s = fmt.height() + 2, fms.height() + 3
        h = self.PAD * 2 + self._lh_t + len(self._sub_lines) * self._lh_s + (4 if self._sub_lines else 0)
        s = self.SHADOW
        self.resize(int(w + 2 * s + 8), int(h + 2 * s))
        self._panel = QRectF(s + (8 if self.side == "right" else 0), s, w, h)
        self._place()

    def _place(self):
        s = self.SHADOW
        if self.side == "right":
            x = self._anchor.x() + self._gap - s - 8
        elif self.side == "left":
            x = self._anchor.x() - self._gap - self.width() + s + 8
        else:                                   # "below" (notch) / "above" (bottom of screen)
            x = self._anchor.x() - self.width() // 2
        if self.side == "below":
            y = self._anchor.y() + self._gap - s
        elif self.side == "above":
            y = self._anchor.y() - self._gap - self.height() + s
        else:
            y = self._anchor.y() - self.height() // 2
        r = self.screen_rect(self._anchor)
        x = max(r.left() + 2 - s, min(x, r.right() - self.width() + s - 2))
        y = max(r.top() + 2 - s, min(y, r.bottom() - self.height() + s - 2))
        self.move(int(x), int(y))

    # ------------------------------------------------------------------ paint
    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        c = p()
        panel = self._panel
        # soft shadow
        soft_shadow(g, panel, 14, c.dark)
        path = QPainterPath()
        path.addRoundedRect(panel, 14, 14)
        # tail towards the anchor
        if self.side in ("right", "left"):
            my = panel.center().y()
            tail = QPainterPath()
            if self.side == "right":
                tail.moveTo(panel.left() - 7, my)
                tail.lineTo(panel.left() + 1, my - 7)
                tail.lineTo(panel.left() + 1, my + 7)
            else:
                tail.moveTo(panel.right() + 7, my)
                tail.lineTo(panel.right() - 1, my - 7)
                tail.lineTo(panel.right() - 1, my + 7)
            tail.closeSubpath()
            path = path.united(tail)
        g.setBrush(qcolor(c.float_bg))
        g.setPen(QPen(qcolor(c.float_border), 1))
        g.drawPath(path)
        accent = getattr(c, STATE_COLORS.get(self.state, "accent"))
        x0, y0 = panel.left() + self.PAD, panel.top() + self.PAD
        ft, fs = self._fonts()
        ic = STATE_ICONS.get(self.state)
        if ic:
            icons.paint(g, ic, QRectF(x0, y0 + (self._lh_t - 15) / 2, 15, 15), accent, 2.0)
        else:
            pulse = 0.6 + 0.4 * abs(((time.time() * 1.4) % 2) - 1) if self.live_mode else 1.0
            dot = QColor(qcolor(accent))
            dot.setAlphaF(pulse)
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(dot)
            g.drawEllipse(QRectF(x0 + 3, y0 + self._lh_t / 2 - 4, 8, 8))
        g.setFont(ft)
        g.setPen(qcolor(c.text))
        g.drawText(QRectF(x0 + 21, y0, panel.width() - 2 * self.PAD - 21, self._lh_t),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
        g.setFont(fs)
        y = y0 + self._lh_t + 4
        for i, line in enumerate(self._sub_lines):
            col = qcolor(c.text if self.live_mode and i == len(self._sub_lines) - 1 else c.text2)
            g.setPen(col)
            g.drawText(QRectF(x0, y, panel.width() - 2 * self.PAD, self._lh_s),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, line)
            y += self._lh_s
