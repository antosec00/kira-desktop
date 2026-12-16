"""The drawing of picture edits, with Qt: masks, highlighted copies, canvases, recomposing.

The picture editor is part of the Kira Desktop window, so this module is imported only
when an edit is prepared or its answer recomposed (:mod:`kira.service.image_edit`), never
when the service starts: Kira Terminal alone has no Qt. Pictures come in and go out as
Pillow images, the format of :mod:`kira.service.image_attachments`.
"""

from __future__ import annotations

import math
from typing import cast

from PIL import Image
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

from kira.domain.contracts import Json, KiraError
from kira.service.image_edit import (
    MODEL_SIDE, OUTSIDE_MARGIN_PX, RATIO_TOLERANCE, RECOMPOSED, MODEL_IMAGE, SAMPLE_SIDE,
    ZONE_FEATHER_PX, EDGE_FEATHER_PX, FRAMING_LIMIT, _Stroke,
)

#: The highlighted copy sent to the model: the zone tinted magenta at 40% and a 4 px magenta
#: contour, the recipe proven by the paid probe of the editor's tools. Magenta is almost never
#: in a picture, so the model tells the zone apart even when the object has the interface's
#: own selection colour. On screen the selection keeps the interface's colours.
HIGHLIGHT_FILL = QColor(255, 0, 200, 102)
HIGHLIGHT_LINE = QColor(255, 0, 200)
HIGHLIGHT_LINE_PX = 4
#: The empty sides of a format canvas.
CANVAS_FILL = QColor(128, 128, 128)

_ARGB = QImage.Format.Format_ARGB32_Premultiplied


def _invalid(message: str, code: str = "INVALID_ARGUMENT") -> KiraError:
    return KiraError(code, message)


# ------------------------------------------------------------------------- Pillow and Qt
def from_pillow(picture: Image.Image) -> QImage:
    """A Pillow picture (RGB or RGBA) as a QImage that owns its pixels."""
    rgba = picture if picture.mode == "RGBA" else picture.convert("RGBA")
    data = rgba.tobytes()
    image = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
    if image.isNull():
        raise _invalid("The picture could not be prepared within local memory limits", "INVALID_ATTACHMENT")
    return image


def to_pillow(image: QImage) -> Image.Image:
    """A QImage as an RGBA Pillow picture, ready for ``image_attachments._png``."""
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    if rgba.isNull():
        raise _invalid("The picture could not be prepared within local memory limits", "INVALID_ATTACHMENT")
    rows = _rows(rgba)
    return Image.frombytes("RGBA", (rgba.width(), rgba.height()), b"".join(rows))


# ---------------------------------------------------------------------------------- drawing
def model_copy(image: QImage, side: int = MODEL_SIDE) -> QImage:
    """The picture with its longest side at most ``side`` (the same picture when smaller)."""
    longest = max(image.width(), image.height())
    if longest <= side:
        return image
    scale = side / longest
    out = image.scaled(max(1, round(image.width() * scale)), max(1, round(image.height() * scale)),
                       Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if out.isNull():
        raise _invalid("The picture could not be reduced within local memory limits", "INVALID_ATTACHMENT")
    return out


def _blank(width: int, height: int) -> QImage:
    image = QImage(width, height, _ARGB)
    if image.isNull():
        raise _invalid("The picture could not be prepared within local memory limits",
                       "INVALID_ATTACHMENT")
    image.fill(Qt.GlobalColor.transparent)
    return image


def _rows(image: QImage) -> list[bytes]:
    """The bytes of each row of an image, without the padding at the end of a row."""
    data = bytes(cast(memoryview, image.constBits()))
    step, width = image.bytesPerLine(), image.width() * image.depth() // 8
    return [data[row * step:row * step + width] for row in range(image.height())]


def render_mask(width: int, height: int, drawn: list[_Stroke]) -> QImage:
    """The selected zone as alpha: brush strokes add to it, eraser strokes remove from it."""
    mask = _blank(width, height)
    painter = QPainter(mask)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    white = QColor(255, 255, 255)
    for erase, size, points in drawn:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear if erase
                                   else QPainter.CompositionMode.CompositionMode_SourceOver)
        if len(points) == 1:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(white)
            painter.drawEllipse(QPointF(*points[0]), size / 2, size / 2)
            continue
        painter.setPen(QPen(white, size, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(QPointF(*points[0]))
        for x, y in points[1:]:
            path.lineTo(x, y)
        painter.drawPath(path)
    painter.end()
    return mask


def covered(mask: QImage) -> bool:
    """Whether a mask selects anything at all."""
    alpha = mask.convertToFormat(QImage.Format.Format_Alpha8)
    return any(row.count(0) != len(row) for row in _rows(alpha))


def mask_png(mask: QImage) -> QImage:
    """The mask as it is kept: white zone on black, like the probe's."""
    gray = mask.convertToFormat(QImage.Format.Format_Alpha8)
    if not gray.reinterpretAsFormat(QImage.Format.Format_Grayscale8):
        raise _invalid("The selection could not be prepared", "INVALID_ATTACHMENT")
    return gray


def mask_from_png(image: QImage, width: int, height: int) -> QImage:
    """A kept mask back as alpha, at the source's size."""
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    if (gray.width(), gray.height()) != (width, height):
        gray = gray.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    gray = gray.copy()
    if not gray.reinterpretAsFormat(QImage.Format.Format_Alpha8):
        raise _invalid("The saved selection could not be read", "INVALID_ATTACHMENT")
    return gray.convertToFormat(_ARGB)


def dilate(mask: QImage, radius: int) -> QImage:
    """The zone grown by ``radius`` pixels in every direction."""
    out = _blank(mask.width(), mask.height())
    painter = QPainter(out)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx * dx + dy * dy <= radius * radius + radius:
                painter.drawImage(dx, dy, mask)
    painter.end()
    return out


def _inverted(mask: QImage) -> QImage:
    out = _blank(mask.width(), mask.height())
    out.fill(QColor(255, 255, 255))
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    painter.drawImage(0, 0, mask)
    painter.end()
    return out


def erode(mask: QImage, radius: int) -> QImage:
    """The zone shrunk by ``radius`` pixels."""
    return _inverted(dilate(_inverted(mask), radius))


def tinted(mask: QImage, color: QColor) -> QImage:
    """``color`` wherever the mask is, with the mask's coverage."""
    out = _blank(mask.width(), mask.height())
    painter = QPainter(out)
    painter.drawImage(0, 0, mask)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(out.rect(), color)
    painter.end()
    return out


def highlight(source: QImage, mask: QImage) -> QImage:
    """The source with the zone tinted and outlined in magenta, as the model receives it."""
    half = HIGHLIGHT_LINE_PX // 2
    ring = dilate(mask, half)
    painter = QPainter(ring)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    painter.drawImage(0, 0, erode(mask, half))
    painter.end()
    out = source.convertToFormat(_ARGB)
    painter = QPainter(out)
    painter.drawImage(0, 0, tinted(mask, HIGHLIGHT_FILL))
    painter.drawImage(0, 0, tinted(ring, HIGHLIGHT_LINE))
    painter.end()
    return out


def format_canvas(source: QImage, geometry: Json) -> QImage:
    """The source centred on the canvas of the new format; the sides neutral grey."""
    (width, height), (x, y, box_width, box_height) = geometry["size"], geometry["box"]
    canvas = QImage(width, height, _ARGB)
    if canvas.isNull():
        raise _invalid("The canvas could not be prepared within local memory limits",
                       "INVALID_ATTACHMENT")
    canvas.fill(CANVAS_FILL)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRect(x, y, box_width, box_height), source)
    painter.end()
    return canvas


# ------------------------------------------------------------------------------ recomposing
def _same_ratio(image: QImage, width: int, height: int) -> bool:
    return abs((image.width() / image.height()) / (width / height) - 1) <= RATIO_TOLERANCE


def _sample_size(width: int, height: int) -> tuple[int, int]:
    scale = min(1.0, SAMPLE_SIDE / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _scaled(image: QImage, width: int, height: int) -> QImage:
    if (image.width(), image.height()) == (width, height):
        return image
    return image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def mean_difference(first: QImage, second: QImage, zone: QImage | None = None) -> float | None:
    """Mean difference (0-255) of the colours, measured on reduced copies.

    With ``zone``, pixels in it or within the blended edge around it are left out; None when
    nothing is left to compare.
    """
    width, height = _sample_size(first.width(), first.height())
    a = _rows(_scaled(first, width, height).convertToFormat(QImage.Format.Format_RGB888))
    b = _rows(_scaled(second, width, height).convertToFormat(QImage.Format.Format_RGB888))
    skip: list[bytes] | None = None
    if zone is not None:
        margin = math.ceil(OUTSIDE_MARGIN_PX * width / first.width()) + 1
        skip = _rows(dilate(_scaled(zone, width, height), margin)
                     .convertToFormat(QImage.Format.Format_Alpha8))
    total = count = 0
    for y in range(height):
        row_a, row_b = a[y], b[y]
        row_skip = skip[y] if skip is not None else None
        for x in range(width):
            if row_skip is not None and row_skip[x]:
                continue
            i = 3 * x
            total += (abs(row_a[i] - row_b[i]) + abs(row_a[i + 1] - row_b[i + 1])
                      + abs(row_a[i + 2] - row_b[i + 2]))
            count += 1
    return total / count / 3 if count else None


def _feather(mask: QImage) -> QImage:
    """The zone, fully covered, fading to nothing a few pixels outside it."""
    width, height = mask.width(), mask.height()
    small = _scaled(mask, max(1, math.ceil(width / ZONE_FEATHER_PX)), max(1, math.ceil(height / ZONE_FEATHER_PX)))
    blurred = _scaled(small, width, height).convertToFormat(_ARGB)
    out = _blank(width, height)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    painter.drawImage(0, 0, blurred)
    painter.drawImage(0, 0, blurred)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.drawImage(0, 0, mask)
    painter.end()
    return out


def _masked(image: QImage, alpha: QImage) -> QImage:
    out = image.convertToFormat(_ARGB)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, alpha)
    painter.end()
    return out


def _not_compared(source: QImage, zone: QImage | None) -> QImage | None:
    """What a framing check leaves out: the zone, and where the source is transparent.

    A model returns an opaque picture; what it paints where the source is see-through says
    nothing about the framing.
    """
    if not source.hasAlphaChannel():
        return zone
    clear = _inverted(source.convertToFormat(_ARGB))
    if zone is None:
        return clear
    painter = QPainter(clear)
    painter.drawImage(0, 0, zone)
    painter.end()
    return clear


def recompose_zone(source: QImage, answer: QImage, mask: QImage) -> tuple[QImage, str]:
    """Select and erase: the answer inside the zone, the source's own pixels outside it.

    When the answer has another format, or the scene outside the zone moved, the model
    changed the framing: its picture is kept as it is.
    """
    width, height = source.width(), source.height()
    if not _same_ratio(answer, width, height):
        return answer, MODEL_IMAGE
    fitted = _scaled(answer, width, height)
    difference = mean_difference(source, fitted, _not_compared(source, mask))
    if difference is not None and difference > FRAMING_LIMIT:
        return answer, MODEL_IMAGE
    out = source.convertToFormat(_ARGB)
    painter = QPainter(out)
    painter.drawImage(0, 0, _masked(fitted, _feather(mask)))
    painter.end()
    return out, RECOMPOSED


def _edges(width: int, height: int, sides: tuple[bool, bool, bool, bool]) -> QImage:
    """Opaque, fading out over a few pixels on the given sides (left, top, right, bottom)."""
    out = _blank(width, height)
    out.fill(QColor(255, 255, 255))
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    band = max(1, min(EDGE_FEATHER_PX, width // 4, height // 4))
    left, top, right, bottom = sides
    for enabled, start, end, rect in (
            (left, (0, 0), (band, 0), QRect(0, 0, band, height)),
            (right, (width, 0), (width - band, 0), QRect(width - band, 0, band, height)),
            (top, (0, 0), (0, band), QRect(0, 0, width, band)),
            (bottom, (0, height), (0, height - band), QRect(0, height - band, width, band))):
        if not enabled:
            continue
        gradient = QLinearGradient(*start, *end)
        gradient.setColorAt(0, QColor(255, 255, 255, 0))
        gradient.setColorAt(1, QColor(255, 255, 255, 255))
        painter.fillRect(rect, gradient)
    painter.end()
    return out


def recompose_canvas(source: QImage, answer: QImage, geometry: Json) -> tuple[QImage, str]:
    """Format: the model's new sides, the source's own pixels in the centre."""
    (width, height), (x, y, box_width, box_height) = geometry["size"], geometry["box"]
    if not _same_ratio(answer, width, height):
        return answer, MODEL_IMAGE
    fitted = _scaled(answer, width, height)
    placed = _scaled(source, box_width, box_height)
    difference = mean_difference(placed, fitted.copy(x, y, box_width, box_height), _not_compared(placed, None))
    if difference is not None and difference > FRAMING_LIMIT:
        return answer, MODEL_IMAGE
    sides = (x > 0, y > 0, x + box_width < width, y + box_height < height)
    out = fitted.convertToFormat(_ARGB)
    painter = QPainter(out)
    painter.drawImage(x, y, _masked(placed, _edges(box_width, box_height, sides)))
    painter.end()
    return out, RECOMPOSED
