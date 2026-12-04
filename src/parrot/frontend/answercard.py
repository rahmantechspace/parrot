"""The floating answer card: Parrot's answers, explanations and file transcripts, next to the parrot.

States: thinking (shimmer skeleton + what's happening) → answer (formatted text) or error. Buttons: Copy,
Insert (types it where your cursor is - the card never takes focus), Follow up (ask by voice), Read aloud,
Summarize (transcripts). It stays until you close it, so you can click into your document and come back.
"""

from __future__ import annotations

import math
import time
from functools import lru_cache

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from parrot.backend.core.assistant import plain_text
from parrot.frontend import icons, theme
from parrot.frontend.bubble import soft_shadow
from parrot.frontend.floating import FloatingWindow
from parrot.frontend.theme import p, qcolor
from parrot.frontend.widgets import IconButton, Spinner, label


class _Skeleton(QWidget):
    """Shimmering placeholder lines while the answer is on its way."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(64)
        self._t0 = time.time()
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self.update)
        self._timer.start()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        w = self.width()
        phase = ((time.time() - self._t0) * 0.9) % 1.6 - 0.3
        for i, frac in enumerate((0.92, 0.78, 0.55)):
            r = QRectF(0, 6 + i * 20, w * frac, 10)
            grad = QLinearGradient(r.left(), 0, r.right(), 0)
            base, hi = qcolor(c.surface3), qcolor(c.border_strong if c.dark else "#F7F8FA")
            grad.setColorAt(0, base)
            grad.setColorAt(max(0.0, min(1.0, phase)), hi)
            grad.setColorAt(max(0.0, min(1.0, phase + 0.25)), base)
            grad.setColorAt(1, base)
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(grad)
            g.drawRoundedRect(r, 5, 5)


class AnswerCard(FloatingWindow):
    WIDTH = 404
    MAX_BODY = 380
    SHADOW = 22

    def __init__(self, app):
        super().__init__(interactive=True, level="popup")
        self.app = app
        self.state = "idle"
        self.kind = "answer"
        self.answer = ""
        self.question = ""
        self.app_label = ""
        self.alive = True
        self._closed_while_waiting = False
        self._anchor = (QPoint(400, 400), "right")
        self.body = QWidget(self)
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(18, 14, 18, 14)
        self.lay.setSpacing(10)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(160)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)

    # ------------------------------------------------------------------ API
    def set_anchor(self, point: QPoint, side: str):
        self._anchor = (point, side)

    def show_thinking(self, question: str, app_label: str = "", preview: str = ""):
        self._closed_while_waiting = False              # a new question: its answer is wanted
        self.state, self.question, self.app_label = "thinking", (question or "").strip(), app_label or ""
        self._status_text = preview or "Thinking…"
        self._rebuild()

    def show_progress(self, text: str):
        if self.state == "thinking" and hasattr(self, "_status_lbl"):
            self._status_lbl.setText(text)

    def show_writing(self, text: str):
        """The answer so far, while it is still being written: the text grows in place (no buttons yet)."""
        text = (text or "").strip()
        if not text or self.state not in ("thinking", "writing"):
            return
        self.answer, self.kind = text, "answer"
        if self.state == "writing":
            self._fill(self._view)
            self._layout_and_show()
        else:
            self.state = "writing"
            self._rebuild()

    def show_answer(self, text: str, kind: str = "answer"):
        if self._take_dismissal():
            return
        self.state, self.answer, self.kind = "answer", (text or "").strip(), kind
        self._rebuild()

    def show_error(self, message: str):
        if self._take_dismissal():
            return
        self.state, self.answer = "error", message or "Something went wrong."
        self._rebuild()

    def _take_dismissal(self) -> bool:
        """The user closed the card while this answer was still coming: it stays closed, the answer is dropped."""
        dismissed, self._closed_while_waiting = self._closed_while_waiting, False
        return dismissed

    def close_card(self):
        self._closed_while_waiting = self.state in ("thinking", "writing")
        self.alive = False
        self.app.controller.stop_speaking()
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        _disconnect(self._fade.finished)
        self._fade.finished.connect(self.hide)
        self._fade.start()

    # ------------------------------------------------------------------ build
    def _clear(self):
        _clear_layout(self.lay)

    def _rebuild(self):
        self.body.hide()                       # rebuild hidden; showing the body later shows the new children
        self._clear()
        c = p()
        head = QHBoxLayout()
        head.setSpacing(8)
        kind_icon = {"transcript": "file-audio"}.get(self.kind, "sparkles") if self.state != "error" else "alert"
        ic = label()
        ic.setPixmap(icons.pixmap(kind_icon, 16, c.warn if self.state == "error" else c.accent))
        head.addWidget(ic)
        title = {"transcript": "Transcript"}.get(self.kind, "Parrot") if self.state != "error" else "Couldn't answer"
        t = label(title, "headline")
        t.setStyleSheet("font-size: 14px; font-weight: 600;")
        head.addWidget(t)
        if self.app_label:
            chip = label(self.app_label)
            chip.setStyleSheet(f"color: {c.text2}; background: {c.surface2}; border-radius: 8px; padding: 1px 8px; "
                               f"font-size: 11px;")
            head.addWidget(chip)
        head.addStretch(1)
        if self.state == "answer":
            head.addWidget(IconButton("volume", "Read aloud", self._speak, size=28))
        head.addWidget(IconButton("x", "Close", self.close_card, size=28))
        self.lay.addLayout(head)
        if self.question and self.kind != "transcript":
            q = label(f"“{self.question}”", wrap=True)
            q.setStyleSheet(f"color: {c.text2}; font-size: 12.5px;")
            self.lay.addWidget(q)
        if self.state == "thinking":
            row = QHBoxLayout()
            sp = Spinner(14)
            sp.start()
            row.addWidget(sp)
            self._status_lbl = label(self._status_text, "callout")
            row.addWidget(self._status_lbl, 1)
            self.lay.addLayout(row)
            self.lay.addWidget(_Skeleton())
        elif self.state == "error":
            m = label(self.answer, wrap=True)
            m.setStyleSheet(f"color: {c.text}; font-size: 13px;")
            self.lay.addWidget(m)
        else:
            self._view = self._text_view()
            self._fill(self._view)
            self.lay.addWidget(self._view)
            if self.state == "writing":
                self._layout_and_show()
                return
            foot = QHBoxLayout()
            foot.setSpacing(6)
            foot.addWidget(self._btn("Copy", "copy", "secondary", self._copy))
            foot.addWidget(self._btn("Insert", "insert", "primary", self._insert))
            if self.kind == "transcript":
                foot.addWidget(self._btn("Summarize", "summary", "secondary",
                                         lambda: self.app.controller.summarize(self.answer)))
            foot.addStretch(1)
            foot.addWidget(self._btn("Follow up", "mic", "ghost", self._follow_up))
            self.lay.addLayout(foot)
        self._layout_and_show()

    def _text_view(self) -> QTextBrowser:
        c = p()
        view = QTextBrowser()
        # The answer is written by a model, sometimes from what was on the screen: a link in it opens only when
        # it is an ordinary web address, never a file or another program's own kind of link.
        view.setOpenLinks(False)
        view.anchorClicked.connect(_open_web_link)
        view.setFrameShape(QTextBrowser.Shape.NoFrame)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setStyleSheet(f"QTextBrowser {{ background: transparent; border: none; padding: 0; "
                           f"color: {c.text}; font-size: 13.5px; }}")
        view.document().setDefaultStyleSheet(
            f"p, li {{ line-height: 145%; }} strong {{ color: {c.text}; }} code {{ background: {c.surface2}; }} "
            f"a {{ color: {c.accent}; }}")
        return view

    def _fill(self, view: QTextBrowser) -> None:
        """Put the current answer into the view and size it to the text (scrolling once it is taller than the
        card allows; while writing, the newest lines stay in sight)."""
        view.setMarkdown(self.answer)
        style_code(view.document(), p().surface2)
        view.document().setIndentWidth(16)
        view.document().setTextWidth(self.WIDTH - 36)
        h = int(view.document().size().height()) + 8
        view.setFixedHeight(min(self.MAX_BODY, max(24, h)))
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if h > self.MAX_BODY
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if self.state == "writing" and h > self.MAX_BODY:
            bar = view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _btn(self, text, icon_name, kind, fn):
        c = p()
        b = QPushButton(" " + text)
        b.setProperty("kind", kind)
        color = {"primary": c.accent_text, "ghost": c.text2}.get(kind, c.text)
        b.setIcon(icons.icon(icon_name, color, 15))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(30)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda *_: fn())
        return b

    def _layout_and_show(self):
        self.body.setFixedWidth(self.WIDTH)
        self.body.show()
        self.lay.invalidate()
        self.lay.activate()
        bh = self.lay.totalHeightForWidth(self.WIDTH) if self.lay.hasHeightForWidth() else \
            self.lay.totalSizeHint().height()
        bh = max(bh, self.lay.totalMinimumSize().height())
        s = self.SHADOW
        self.setFixedSize(self.WIDTH + 2 * s, bh + 2 * s)
        self.body.setGeometry(s, s, self.WIDTH, bh)
        self._panel = QRectF(s, s, self.WIDTH, bh)
        self._place()
        if not self.isVisible() or not self.alive:
            self.alive = True
            self.setWindowOpacity(0.0)
            self.show()
            self._fade.stop()
            _disconnect(self._fade.finished)
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()
        self.update()

    def _place(self):
        anchor, side = self._anchor
        s = self.SHADOW
        gap = 70
        if side == "below":
            x, y = anchor.x() - self.width() // 2, anchor.y() + 14 - s
        else:
            x = anchor.x() + gap - s if side == "right" else anchor.x() - gap - self.width() + s
            y = anchor.y() - 120
        r = self.screen_rect(anchor)
        x = max(r.left() + 8 - s, min(x, r.right() - self.width() + s - 8))
        y = max(r.top() + 8 - s, min(y, r.bottom() - self.height() + s - 8))
        self.move(int(x), int(y))

    # ------------------------------------------------------------------ actions
    def _copy(self):
        QGuiApplication.clipboard().setText(plain_text(self.answer))
        self.app.status("done", "Copied", duration=1.2)

    def _insert(self):
        self.app.controller.insert_from_card(self.answer)

    def _follow_up(self):
        self.app.controller.follow_up_from_card(False)

    def _speak(self):
        ctrl = self.app.controller
        if ctrl.speaking:
            ctrl.stop_speaking()
        else:
            ctrl.speak(self.answer, force=True, question=self.question)

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        if not hasattr(self, "_panel"):
            return
        soft_shadow(g, self._panel, 18, c.dark, depth=20, offset=8)
        path = QPainterPath()
        path.addRoundedRect(self._panel, 18, 18)
        g.setBrush(qcolor(c.surface))
        g.setPen(QPen(qcolor(c.float_border), 1))
        g.drawPath(path)
        if self.state == "thinking":
            # a thin animated accent line along the top edge
            t = (time.time() * 0.8) % 1.0
            w = self._panel.width()
            # the 48 px line travels between the rounded corners, never over them
            x = self._panel.left() + 42 + (w - 84) * (0.5 - 0.5 * math.cos(t * math.tau))
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(qcolor(c.accent, 0.8))
            g.drawRoundedRect(QRectF(x - 24, self._panel.top() + 1, 48, 2.5), 1.2, 1.2)
            QTimer.singleShot(33, self.update)


def _disconnect(signal):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        try:
            signal.disconnect()
        except (RuntimeError, TypeError):
            pass


def _clear_layout(lay):
    """Remove everything at once (hidden + unparented now, deleted later) so nothing old is ever drawn."""
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            _clear_layout(it.layout())
            it.layout().deleteLater()


MONO = ["SF Mono", "Menlo", "Cascadia Mono", "Consolas", "Courier New"]


def _open_web_link(url) -> None:
    if url.scheme().lower() in ("http", "https"):
        QDesktopServices.openUrl(url)


@lru_cache(maxsize=1)
def _mono_family() -> str:
    """The monospace font for code. Looked up once: a streamed answer restyles its code with every new piece."""
    from PySide6.QtGui import QFontDatabase
    fams = set(QFontDatabase.families())
    return next((f for f in MONO if f in fams), QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family())


def style_code(doc, background: str) -> None:
    """Markdown code spans/blocks: a real monospace font on a subtle tint."""
    from PySide6.QtGui import QTextCharFormat, QTextCursor
    mono = _mono_family()
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid() and (frag.charFormat().fontFixedPitch() or
                                   frag.charFormat().fontFamilies() and "monospace" in str(frag.charFormat().fontFamilies())):
                cur = QTextCursor(doc)
                cur.setPosition(frag.position())
                cur.setPosition(frag.position() + frag.length(), QTextCursor.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setFontFamilies([mono])
                fmt.setFontPointSize(max(9.0, frag.charFormat().fontPointSize() * 0.92 or 12.0))
                fmt.setBackground(theme.qcolor(background))
                cur.mergeCharFormat(fmt)
            it += 1
        block = block.next()


__all__ = ["AnswerCard"]
