"""The Parrot mark: a small, chubby parrot silhouette for the menu bar / tray (a macOS template image)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker, QPixmap, QTransform

_SCALE = 40          # build 40x larger so boolean path ops keep smooth curves


def _ellipse(cx, cy, rx, ry) -> QPainterPath:
    p = QPainterPath()
    p.addEllipse(QPointF(cx, cy), rx, ry)
    return p


def path() -> QPainterPath:
    """A round little parrot facing right with a crest, on a 24 x 24 grid."""
    head = _ellipse(12.6, 8.4, 5.6, 5.4)
    body = _ellipse(11.2, 15.0, 5.6, 6.4)
    crest = QPainterPath()                      # feathers swept back off the crown, like a cockatiel tuft
    crest.moveTo(13.6, 3.4)
    crest.cubicTo(12.8, 1.6, 11.0, 0.4, 8.6, 0.4)
    crest.cubicTo(9.8, 1.0, 10.4, 1.8, 10.6, 2.4)
    crest.cubicTo(9.6, 2.0, 8.4, 2.2, 7.4, 2.8)
    crest.cubicTo(8.8, 3.2, 9.6, 3.8, 10.0, 4.6)
    crest.closeSubpath()
    beak = QPainterPath()                       # the hooked upper beak curls down over a small lower one
    beak.moveTo(16.4, 5.0)
    beak.cubicTo(19.4, 4.6, 21.4, 6.8, 21.0, 10.0)
    beak.cubicTo(20.8, 11.6, 19.8, 12.4, 19.0, 11.8)
    beak.cubicTo(19.6, 10.8, 19.4, 9.6, 18.0, 9.8)
    beak.cubicTo(18.6, 10.6, 18.2, 11.6, 17.0, 11.6)
    beak.closeSubpath()
    tail = QPainterPath()
    tail.moveTo(7.0, 18.4)
    tail.lineTo(10.0, 20.0)
    tail.cubicTo(8.6, 21.8, 6.6, 23.2, 5.0, 23.6)
    tail.cubicTo(4.2, 23.4, 4.4, 22.4, 4.8, 21.8)
    tail.closeSubpath()
    feet = QPainterPath()
    feet.addRoundedRect(QRectF(9.6, 20.6, 2.0, 2.0), 1.0, 1.0)
    feet.addRoundedRect(QRectF(12.4, 20.6, 2.0, 2.0), 1.0, 1.0)
    up = QTransform().scale(_SCALE, _SCALE)
    bird = QPainterPath()
    for part in (head, body, crest, beak, tail, feet):
        bird = bird.united(up.map(part))
    bird = bird.simplified()
    # cut-outs: a big round eye, the line where the beak meets the face, and the wing
    eye = up.map(_ellipse(14.4, 8.0, 1.75, 1.85))
    st = QPainterPathStroker()
    st.setWidth(0.7 * _SCALE)
    st.setCapStyle(Qt.PenCapStyle.RoundCap)
    beak_line = QPainterPath()
    beak_line.moveTo(17.0, 5.4)
    beak_line.cubicTo(17.7, 6.8, 17.8, 8.2, 17.6, 9.4)
    wing = QPainterPath()
    wing.moveTo(7.4, 12.6)
    wing.cubicTo(9.6, 13.0, 12.0, 15.4, 12.0, 18.6)
    out = bird.subtracted(eye).subtracted(st.createStroke(up.map(beak_line))).subtracted(st.createStroke(up.map(wing)))
    # a highlight in the eye makes it look alive even at 18 px
    out = out.united(up.map(_ellipse(14.9, 7.4, 0.62, 0.62)))
    return QTransform().scale(1 / _SCALE, 1 / _SCALE).map(out)


def pixmap(size: int = 18, color: str = "#000000", dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    g = QPainter(pm)
    g.setRenderHint(QPainter.RenderHint.Antialiasing)
    g.scale(size * dpr / 24.0, size * dpr / 24.0)
    g.fillPath(path(), QColor(color))
    g.end()
    pm.setDevicePixelRatio(dpr)
    return pm
