"""Render the app icon from the original parrot illustration: packaging/Parrot.icns (macOS), packaging/parrot.ico (Windows) and
src/parrot/assets/app_icon.png (in-app logo).

    python scripts/make_icons.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])


def squircle(rect: QRectF) -> QPainterPath:
    """macOS-style continuous-corner square (superellipse approximation)."""
    path = QPainterPath()
    r = rect.width() * 0.225
    path.addRoundedRect(rect, r, r)
    return path


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    g = QPainter(img)
    g.setRenderHint(QPainter.RenderHint.Antialiasing)
    g.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    s = size / 1024.0
    tile = QRectF(100 * s, 100 * s, 824 * s, 824 * s)          # Apple's icon grid: 824 px tile on 1024
    # drop shadow
    for i in range(18, 0, -1):
        c = QColor(0, 0, 0)
        c.setAlphaF(0.012)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(c)
        g.drawPath(squircle(tile.adjusted(-i * s, -i * s + 12 * s, i * s, i * s + 12 * s)))
    path = squircle(tile)
    bg = QLinearGradient(tile.topLeft(), tile.bottomRight())
    bg.setColorAt(0.0, QColor("#E9FFF2"))
    bg.setColorAt(0.55, QColor("#BFF0D3"))
    bg.setColorAt(1.0, QColor("#86DDB0"))
    g.setBrush(bg)
    g.drawPath(path)
    g.save()
    g.setClipPath(path)
    glow = QRadialGradient(QPointF(tile.center().x() + 40 * s, tile.top() + 260 * s), 520 * s)
    glow.setColorAt(0, QColor(255, 255, 255, 170))
    glow.setColorAt(1, QColor(255, 255, 255, 0))
    g.setBrush(glow)
    g.drawRect(tile)
    art = QImage(str(ROOT / "src" / "parrot" / "assets" / "poses" / "toward.png"))
    # the bird fills roughly x 25-75%, y 10-92% of the art: scale it to sit large in the tile, feet near the bottom
    side = 880 * s                                       # visible bird: x 8-69%, y 14-91% of the art
    g.drawImage(QRectF(tile.center().x() - side * 0.385, tile.bottom() - 40 * s - side * 0.91, side, side), art)
    g.restore()
    # subtle inner rim
    rim = QColor(255, 255, 255, 120)
    g.setPen(rim)
    g.setBrush(Qt.BrushStyle.NoBrush)
    g.drawPath(squircle(tile.adjusted(1.5 * s, 1.5 * s, -1.5 * s, -1.5 * s)))
    g.end()
    return img


def main():
    pk = ROOT / "packaging"
    big = render(1024)
    big.save(str(ROOT / "src" / "parrot" / "assets" / "app_icon.png"))
    # Windows .ico (multi-size) via Pillow
    from PIL import Image
    tmp = Path(tempfile.mkdtemp())
    big.save(str(tmp / "1024.png"))
    Image.open(tmp / "1024.png").save(pk / "parrot.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                                                                 (128, 128), (256, 256)])
    # macOS .icns via iconutil
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = tmp / "Parrot.iconset"
        iconset.mkdir()
        for base in (16, 32, 128, 256, 512):
            render(base).save(str(iconset / f"icon_{base}x{base}.png"))
            render(base * 2).save(str(iconset / f"icon_{base}x{base}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(pk / "Parrot.icns")], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print("icons written to", pk)


if __name__ == "__main__":
    main()
