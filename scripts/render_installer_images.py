#!/usr/bin/env python3
"""Render the installer artwork and the packaged icons, in the app's own colours.

From the mascot: packaging/windows/installer-welcome.bmp (164x314, the side
panel of the welcome and finish pages) and packaging/windows/installer-header.bmp
(150x57, the top-right corner of the other pages). From the icon picture
src/kira/ui/assets/kira-icon.png: packaging/windows/kira.ico (15 sizes, 16 to
256 pixels) and the hicolor theme icons of the Linux packages,
packaging/icons/hicolor/<N>x<N>/apps/kira-desktop.png (16 to 256 pixels; the
512-pixel one is the picture itself). They are committed, so building the
packages needs no image library. Run with the project environment:

    uv run python scripts/render_installer_images.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QRadialGradient,
)

ROOT = Path(__file__).resolve().parents[1]
MASCOT = ROOT / "src" / "kira" / "ui" / "assets" / "kira-mascot.png"
OUTPUT = ROOT / "packaging" / "windows"
THEME_ICONS = ROOT / "packaging" / "icons" / "hicolor"
# The "kira" theme of src/kira/ui/appearance.py: anthracite ground, off-white text, amber accent.
GROUND, GROUND_LIGHT, TEXT, ACCENT = "#15181b", "#262b30", "#e9ecef", "#e0a06a"
# Kira's head in the 1254x1254 mascot picture.
HEAD = QRectF(285, 20, 540, 540)


def _canvas(width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#ffffff"))
    return image


def _save(image: QImage, name: str) -> Path:
    target = OUTPUT / name
    # 24-bit BMP: what the NSIS pages load.
    if not image.convertToFormat(QImage.Format.Format_RGB888).save(str(target), "BMP"):
        raise RuntimeError(f"Could not write {target}")
    return target


def welcome(mascot: QImage) -> Path:
    width, height = 164, 314
    image = _canvas(width, height)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                           | QPainter.RenderHint.TextAntialiasing)
    ground = QLinearGradient(0, 0, 0, height)
    ground.setColorAt(0.0, QColor(GROUND_LIGHT))
    ground.setColorAt(1.0, QColor(GROUND))
    painter.fillRect(0, 0, width, height, ground)
    glow = QRadialGradient(QPointF(width / 2, height - 92), 120)
    amber = QColor(ACCENT)
    amber.setAlpha(70)
    glow.setColorAt(0.0, amber)
    glow.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.fillRect(0, 0, width, height, glow)

    title = QFont("Noto Sans", 15)
    title.setWeight(QFont.Weight.DemiBold)
    painter.setFont(title)
    painter.setPen(QColor(TEXT))
    painter.drawText(QRectF(0, 26, width, 26), Qt.AlignmentFlag.AlignHCenter, "Kira Desktop")
    painter.fillRect(QRectF(width / 2 - 18, 58, 36, 2), QColor(ACCENT))

    size = 204
    painter.drawImage(QRectF((width - size) / 2, height - size + 10, size, size), mascot)
    painter.end()
    return _save(image, "installer-welcome.bmp")


def header(mascot: QImage) -> Path:
    width, height = 150, 57
    image = _canvas(width, height)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    diameter = 47
    circle = QRectF(width - diameter - 8, (height - diameter) / 2, diameter, diameter)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(GROUND))
    painter.drawEllipse(circle)
    clip = QPainterPath()
    clip.addEllipse(circle.adjusted(2, 2, -2, -2))
    painter.setClipPath(clip)
    painter.drawImage(circle.adjusted(2, 4, -2, 0), mascot, HEAD)
    painter.setClipping(False)
    ring = QColor(ACCENT)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(ring)
    painter.drawEllipse(circle.adjusted(0.5, 0.5, -0.5, -0.5))
    painter.end()
    return _save(image, "installer-header.bmp")


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    mascot = QImage(str(MASCOT))
    if mascot.isNull():
        raise RuntimeError(f"Cannot read {MASCOT}")
    sys.path.insert(0, str(ROOT / "scripts"))
    from build_windows import ICON_PNG, _write_ico_from_png, icon_module

    _write_ico_from_png(ICON_PNG, OUTPUT / "kira.ico")
    theme = icon_module().write_theme_icons(ICON_PNG, THEME_ICONS)
    for path in (welcome(mascot), header(mascot), OUTPUT / "kira.ico", *theme):
        print(path.relative_to(ROOT))
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
