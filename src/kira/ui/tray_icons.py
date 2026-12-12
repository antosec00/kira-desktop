"""Kira's pictures for the notification area, drawn from the application icon."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtQuick import QQuickImageProvider

from kira.ui.icon import ICON_FILE, icon_frame, sharpen, shrink

ASSETS = Path(__file__).parent / "assets"
#: Windows draws the icon at 16, 20, 24 or 32 pixels (100 to 200 % scaling).
TRAY_SIZES = (16, 20, 24, 32)
#: The «at work» dot, orange like the application's accent.
WORKING_COLOR = "#ffae1a"
#: The «on» dot of Kira Local in the menu.
ON_COLOR = "#4caf7a"


#: Next to the clock, at these sizes only Kira's muzzle is drawn: the whole
#: picture would be a blur. Larger sizes show the full application icon.
MUZZLE_SIZES = frozenset({16, 20, 24})
#: The muzzle in the application icon: left, top and side, as fractions of its width.
MUZZLE_CROP = (0.12, 0.10, 0.62)
#: The muzzle's corners, as a fraction of its side, like the application icon.
MUZZLE_CORNER = 0.2
_MUZZLE_SHARPEN = {16: 0.45}
_MUZZLE_SHARPEN_DEFAULT = 0.3


def _source() -> QImage:
    return QImage(str(ASSETS / ICON_FILE))


def muzzle(source: QImage, size: int) -> QImage:
    """Kira's muzzle cut from the application icon, with rounded corners, at ``size`` pixels."""
    side = 512
    canvas = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, side, side), side * MUZZLE_CORNER, side * MUZZLE_CORNER)
    painter.setClipPath(clip)
    left, top, crop = MUZZLE_CROP
    width = source.width()
    painter.drawImage(QRectF(0, 0, side, side), source, QRectF(left * width, top * width, crop * width, crop * width))
    painter.end()
    return sharpen(shrink(canvas, size), _MUZZLE_SHARPEN.get(size, _MUZZLE_SHARPEN_DEFAULT))


def with_working_dot(picture: QImage) -> QImage:
    """The «at work» dot in the lower right corner, with a thin empty ring around it.

    The ring is cut out of the picture, so the dot stands apart on a light
    taskbar and on a dark one alike. Sizes follow a 16-pixel grid.
    """
    result = picture.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    scale = result.width() / 16
    centre = QPointF(12.5 * scale, 12.5 * scale)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.setBrush(QColor(0, 0, 0))
    painter.drawEllipse(centre, 4.3 * scale, 4.3 * scale)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.setBrush(QColor(WORKING_COLOR))
    painter.drawEllipse(centre, 3.05 * scale, 3.05 * scale)
    painter.end()
    return result


def tray_picture(size: int, working: bool = False) -> QImage:
    """The icon next to the clock at ``size`` pixels, with the dot while Kira works."""
    source = _source()
    if source.isNull():
        return QImage()
    picture = muzzle(source, size) if size in MUZZLE_SIZES else icon_frame(source, size)
    return with_working_dot(picture) if working else picture


def dot_icon(color: str, size: int = 16) -> QIcon:
    """A small round mark for a status row of the menu."""
    picture = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QPointF(size / 2, size / 2), size * 0.22, size * 0.22)
    painter.end()
    return QIcon(QPixmap.fromImage(picture))


def tray_icon(working: bool = False) -> QIcon:
    icon = QIcon()
    for size in TRAY_SIZES:
        picture = tray_picture(size, working)
        if not picture.isNull():
            icon.addPixmap(QPixmap.fromImage(picture))
    return icon


class TrayImageProvider(QQuickImageProvider):
    """``image://kira-tray/idle`` or ``/working``: the icon as it looks next to the clock."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, name: str, _size: QSize, requested: QSize) -> QImage:
        size = max(16, min(64, requested.width() if requested.width() > 0 else 20))
        return tray_picture(size, working=name == "working")
