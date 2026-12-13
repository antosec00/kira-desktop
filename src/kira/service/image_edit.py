"""Edits of pictures in a Kira Cloud chat: what the model receives, and what Kira keeps.

The original of an edit is a picture an answer of the chat produced, a photo the user
attached to one of its messages, or a photo still waiting in the composer. An edit is an
ordinary turn of its chat. The interface sends the user's brush strokes; the service draws
them into a private mask and a highlighted copy of the source (select, erase), or places the
source on a larger canvas (format); a large photo also gets a reduced copy, so the model
receives no more pixels than it uses. These pictures are prepared on this computer, in the
private attachment cache, and travel only as the turn's explicit attachments. When the
answer arrives, the service puts the source's own pixels back outside the zone, at the
source's full resolution, so only what the user selected changes. Nothing here contacts a
provider.
"""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

from kira.domain.contracts import Json, KiraError
from kira.domain.image_edit import ASPECT_RATIOS, MASK_TOOLS, RECOMPOSED_TOOLS, TOOLS, ratio_value
from kira.service.image_attachments import MAX_IMAGE_BYTES, _decode, _png

if TYPE_CHECKING:
    from kira.service.server import Service

#: The highlighted copy sent to the model: the zone tinted magenta at 40% and a 4 px magenta
#: contour, the recipe proven by the paid probe of the editor's tools. Magenta is almost never
#: in a picture, so the model tells the zone apart even when the object has the interface's
#: own selection colour. On screen the selection keeps the interface's colours.
HIGHLIGHT_FILL = QColor(255, 0, 200, 102)
HIGHLIGHT_LINE = QColor(255, 0, 200)
HIGHLIGHT_LINE_PX = 4
#: The empty sides of a format canvas.
CANVAS_FILL = QColor(128, 128, 128)
#: The longest side of what the model receives: a format canvas, and the reduced copy of a
#: large photo (with its selection). Kira Cloud's models return about 1K pictures; a phone's
#: photo is several times larger, and its extra pixels would only cost and fill the 8 MiB.
MODEL_SIDE = 2048
MAX_CANVAS_SIDE = MODEL_SIDE
#: Sides tried in turn when a very detailed picture would weigh too much at the first one.
MODEL_SIDES = (2048, 1536, 1024, 768)
#: What the pictures of an edit may weigh together, leaving room for references within 16 MiB.
EDIT_BYTES = 12 * 1024 * 1024
#: A returned picture "has the same format" when its aspect ratio is within 2%.
RATIO_TOLERANCE = 0.02
#: Pixels around the zone that neither count as inside nor outside it (the blended edge).
OUTSIDE_MARGIN_PX = 12
#: Above this mean difference (0-255) outside the zone, the model redrew the rest of the scene.
FRAMING_LIMIT = 12.0
#: Width of the blended edge: around a zone, and on the inner sides of a format canvas.
ZONE_FEATHER_PX = 6
EDGE_FEATHER_PX = 12
#: Side of the reduced copies that measure differences.
SAMPLE_SIDE = 256
MAX_STROKES = 400
MAX_POINTS = 20_000
MAX_NOTE = 200
MAX_VERSIONS = 200
#: How the kept picture of an edit was made.
RECOMPOSED = "recomposed"
MODEL_IMAGE = "model_image"
#: Pictures the editor prepares; they belong to one edit of one chat and are never an original.
PREPARED_KINDS = frozenset({"mask", "highlight", "canvas", "reduced"})
#: Where the original of an edit comes from: an answer of the chat, a photo the user sent in
#: it, or a photo still in the composer (saved in the private cache, sent nowhere yet).
GENERATED, PHOTO, DRAFT = "generated", "photo", "draft"

_ARGB = QImage.Format.Format_ARGB32_Premultiplied
_Stroke = tuple[bool, float, list[tuple[float, float]]]


def _invalid(message: str, code: str = "INVALID_ARGUMENT") -> KiraError:
    return KiraError(code, message)


def _identity(value: object, label: str) -> str:
    try:
        if isinstance(value, str) and str(UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise _invalid(f"{label} must be a saved picture identifier", "INVALID_ATTACHMENT")


def _number(value: object) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(float(value)))


# ---------------------------------------------------------------------------------- drawing
def model_scale(width: int, height: int) -> float:
    """How much a picture is reduced before it goes to the model (1.0: sent as it is)."""
    longest = max(width, height)
    return MODEL_SIDE / longest if longest > MODEL_SIDE else 1.0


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


def scaled_strokes(drawn: list[_Stroke], scale: float) -> list[_Stroke]:
    """Brush strokes in the pixels of a reduced copy."""
    if scale == 1.0:
        return drawn
    return [(erase, max(1.0, size * scale), [(x * scale, y * scale) for x, y in points])
            for erase, size, points in drawn]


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


def strokes(value: object, width: int, height: int) -> list[_Stroke]:
    """Brush strokes in the source's pixels: ``{mode: paint|erase, size, points: [[x, y]…]}``."""
    if not isinstance(value, list) or not value or len(value) > MAX_STROKES:
        raise _invalid(f"Draw the zone with the brush, in at most {MAX_STROKES} strokes")
    longest = max(width, height)
    parsed: list[_Stroke] = []
    total = 0
    for item in value:
        if not isinstance(item, dict) or set(item) - {"mode", "size", "points"}:
            raise _invalid("Each brush stroke has a mode, a size and its points")
        size, points = item.get("size"), item.get("points")
        if item.get("mode") not in {"paint", "erase"} or not _number(size) \
                or not 1 <= float(cast(float, size)) <= longest:
            raise _invalid("A brush stroke has an unknown mode or an invalid size")
        if not isinstance(points, list) or not points:
            raise _invalid("A brush stroke has no points")
        total += len(points)
        if total > MAX_POINTS:
            raise _invalid(f"The selection has more than {MAX_POINTS} brush points")
        reach = float(cast(float, size))
        coordinates: list[tuple[float, float]] = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2 or not all(_number(part) for part in point):
                raise _invalid("A brush point must be a pair of numbers")
            x, y = float(point[0]), float(point[1])
            if not (-reach <= x <= width + reach and -reach <= y <= height + reach):
                raise _invalid("A brush point lies outside the picture")
            coordinates.append((x, y))
        parsed.append((item["mode"] == "erase", reach, coordinates))
    return parsed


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


def canvas_geometry(width: int, height: int, ratio: str, side: int = MAX_CANVAS_SIDE) -> Json:
    """Size of the enlarged canvas, at most ``side`` long, and where the source sits in it (centred)."""
    if ratio not in ASPECT_RATIOS:
        raise _invalid("Choose one of the formats Kira Cloud accepts")
    target, current = ratio_value(ratio), width / height
    if abs(target / current - 1) <= RATIO_TOLERANCE:
        raise _invalid("The picture already has this format: choose another one")
    full_width, full_height = (round(height * target), height) if target > current \
        else (width, round(width / target))
    scale = min(1.0, side / max(full_width, full_height))
    canvas_width, canvas_height = max(1, round(full_width * scale)), max(1, round(full_height * scale))
    box_width = min(canvas_width, max(1, round(width * scale)))
    box_height = min(canvas_height, max(1, round(height * scale)))
    # Centred as the probe centres it (halves round up), so the model sees the same canvas.
    return {"size": [canvas_width, canvas_height],
            "box": [math.floor((canvas_width - box_width) / 2 + 0.5),
                    math.floor((canvas_height - box_height) / 2 + 0.5), box_width, box_height]}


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


# ---------------------------------------------------------------------------------- service
class ImageEdits:
    """Prepares the pictures of an edit, checks a turn's edit, recomposes its answer."""

    def __init__(self, service: Service) -> None:
        self.service = service

    # ownership ----------------------------------------------------------------------------
    def origin(self, session_id: str, identity: str) -> str:
        """Where a picture comes from for this chat: GENERATED, PHOTO, DRAFT, or "" (not this chat's)."""
        db = self.service.store.db
        if db.execute(
                "SELECT 1 FROM events e JOIN runs r ON r.id=e.run_id, json_each(e.payload,'$.attachments') j "
                "WHERE r.session_id=? AND e.type='message.completed' "
                "AND json_type(e.payload,'$.attachments')='array' AND json_extract(j.value,'$.id')=? LIMIT 1",
                (session_id, identity)).fetchone():
            return GENERATED
        if db.execute("SELECT 1 FROM run_image_attachments a JOIN runs r ON r.id=a.run_id "
                      "WHERE r.session_id=? AND a.attachment_id=? LIMIT 1", (session_id, identity)).fetchone():
            return PHOTO
        # A large photo goes to the model as its reduced copy: its edits name it as their source.
        if db.execute("SELECT 1 FROM events e JOIN runs r ON r.id=e.run_id WHERE r.session_id=? "
                      "AND e.type='message.user' AND json_extract(e.payload,'$.image_edit.source')=? LIMIT 1",
                      (session_id, identity)).fetchone():
            return PHOTO
        return DRAFT if self._unsent(identity) else ""

    def _unsent(self, identity: str) -> bool:
        """A picture saved in the private cache that no chat holds yet: a photo of the composer.

        Not sent with any message or queued one, not produced by any answer, not the evidence
        of any tool (a browser screenshot): such a picture belongs to its chat only.
        """
        db = self.service.store.db
        if db.execute("SELECT 1 FROM image_attachments WHERE id=?", (identity,)).fetchone() is None:
            return False
        for table in ("run_image_attachments", "queue_image_attachments"):
            if db.execute(f"SELECT 1 FROM {table} WHERE attachment_id=? LIMIT 1", (identity,)).fetchone():
                return False
        # Events are read only where the identifier appears at all, then exactly.
        return db.execute(
            "SELECT 1 FROM events e WHERE e.type IN ('message.completed','message.user','artifact.created') "
            "AND instr(e.payload,?)>0 AND (json_extract(e.payload,'$.attachment_id')=? "
            "OR json_extract(e.payload,'$.image_edit.source')=? "
            "OR (json_type(e.payload,'$.attachments')='array' AND EXISTS (SELECT 1 FROM "
            "json_each(e.payload,'$.attachments') j WHERE json_extract(j.value,'$.id')=?))) LIMIT 1",
            (identity, identity, identity, identity)).fetchone() is None

    def source(self, session_id: str, identity: object) -> Json:
        """Metadata of the original of an edit in this chat (Kira's private copy).

        A picture an answer of this chat produced, a photo the user sent in it, or a photo
        still in the composer. Never a picture the editor prepared, never another chat's.
        """
        identity = _identity(identity, "source")
        if not self.origin(session_id, identity):
            raise KiraError("INVALID_ATTACHMENT", "The picture to edit is not a picture of this chat")
        metadata = self.service.image_inputs.metadata([identity])[0]
        made = metadata.get("edit")
        if isinstance(made, dict) and made.get("kind") in PREPARED_KINDS:
            raise KiraError("INVALID_ATTACHMENT", "A picture the editor prepared is not an original to edit")
        return metadata

    def prepared(self, identity: object, kind: str, session_id: str, source: str) -> Json:
        """Metadata of a picture the editor prepared for this source of this chat."""
        metadata = self.service.image_inputs.metadata([_identity(identity, kind)])[0]
        edit = metadata.get("edit")
        if (not isinstance(edit, dict) or edit.get("kind") != kind
                or edit.get("session_id") != session_id or edit.get("source") != source):
            raise KiraError("INVALID_ATTACHMENT", "A prepared picture does not belong to this edit")
        return metadata

    # preparing ----------------------------------------------------------------------------
    async def prepare(self, params: Json) -> Json:
        """``image_edit.prepare``: the pictures of one edit, in the order the model receives them.

        Select and erase: the mask and the highlighted copy; format: the canvas. A large photo
        also gets a reduced copy, sent in place of the source (describe and style prepare only
        that, and only for a large photo).
        """
        unknown = set(params) - {"session_id", "source", "tool", "strokes", "ratio"}
        if unknown:
            raise _invalid(f"Unknown parameter: {sorted(unknown)[0]}")
        session_id = params.get("session_id")
        if not isinstance(session_id, str) or not 0 < len(session_id) <= 128:
            raise _invalid("session_id must be a chat identifier")
        session = self.service.store.one("sessions", session_id)
        tool = params.get("tool")
        if tool not in TOOLS:
            raise _invalid("image_edit.prepare names an unknown tool")
        source = self.source(session["id"], params.get("source"))
        large = model_scale(source["width"], source["height"]) < 1.0
        if tool not in RECOMPOSED_TOOLS and not large:
            raise _invalid("This picture goes to the model as it is: describe and style prepare nothing")
        drawn: list[_Stroke] = []
        ratio = ""
        if tool in MASK_TOOLS:
            if "ratio" in params:
                raise _invalid("A selection has no format")
            drawn = strokes(params.get("strokes"), source["width"], source["height"])
        elif tool == "format":
            if "strokes" in params:
                raise _invalid("A format has no selection")
            chosen = params.get("ratio")
            ratio = chosen if isinstance(chosen, str) else ""
            if ratio not in ASPECT_RATIOS:
                raise _invalid("Choose one of the formats Kira Cloud accepts")
        elif set(params) & {"strokes", "ratio"}:
            raise _invalid("Describe and style have no selection and no format")
        made = await asyncio.to_thread(self._draw, source, str(tool), drawn, ratio)
        origin = {"session_id": session["id"], "source": source["id"]}
        edit: Json = {"tool": tool, "source": source["id"]}
        pictures: list[Json] = []
        if "reduced" in made:
            copy = self.service.image_inputs.save({**made["reduced"], "edit": {"kind": "reduced", **origin}})
            edit["reduced"] = copy["id"]
            pictures.append(copy)
        if tool in MASK_TOOLS:
            mask = self.service.image_inputs.save({**made["mask"], "edit": {"kind": "mask", **origin}})
            picture = self.service.image_inputs.save(
                {**made["highlight"], "edit": {"kind": "highlight", **origin, "mask": mask["id"],
                                               **({"reduced": edit["reduced"]} if "reduced" in edit else {})}})
            edit.update(mask=mask["id"], highlight=picture["id"])
            pictures.append(picture)
        elif tool == "format":
            picture = self.service.image_inputs.save(
                {**made["canvas"], "edit": {"kind": "canvas", **origin, "ratio": ratio, **made["geometry"]}})
            edit.update(canvas=picture["id"], ratio=ratio)
            pictures.append(picture)
        return {"attachments": pictures, "image_edit": edit}

    def _draw(self, source: Json, tool: str, drawn: list[_Stroke], ratio: str) -> Json:
        """The pictures of an edit, encoded and saved; the first size that fits is kept.

        A picture larger than MODEL_SIDE goes to the model reduced. A very detailed one is
        reduced further until the edit's pictures fit within 8 MiB each and EDIT_BYTES together.
        """
        images = self.service.image_inputs.images
        picture = _decode(images.read_png(source))
        stem = Path(str(source.get("name") or "image.png")).stem[:80] or "image"
        width, height = picture.width(), picture.height()
        longest = max(width, height)
        if tool == "format":
            # The canvas holds the source reduced inside it: it is never larger than MODEL_SIDE.
            for side in MODEL_SIDES:
                geometry = canvas_geometry(width, height, ratio, side)
                canvas = _png(format_canvas(picture, geometry))
                if len(canvas[0]) <= MAX_IMAGE_BYTES:
                    return {"geometry": geometry,
                            "canvas": images.store_image(canvas, f"{stem}-{ratio.replace(':', 'x')}.png")}
            raise _invalid("The picture is too detailed to be sent; choose a smaller one", "INVALID_ATTACHMENT")
        sides = ([0] if longest <= MODEL_SIDE else []) + [side for side in MODEL_SIDES if side < longest]
        for side in sides:
            sent = model_copy(picture, side) if side else picture
            encoded: dict[str, tuple[bytes, int, int]] = {}
            weight = int(source["bytes"])
            if side:
                encoded["reduced"] = _png(sent)
                weight = len(encoded["reduced"][0])
            if tool in MASK_TOOLS:
                # The selection is drawn at the size the model receives; recomposing brings it
                # back to the source's size.
                mask = render_mask(sent.width(), sent.height(), scaled_strokes(drawn, sent.width() / width))
                if not covered(mask):
                    raise _invalid("Select a zone with the brush before sending")
                encoded["mask"] = _png(mask_png(mask))
                encoded["highlight"] = _png(highlight(sent, mask))
                weight += len(encoded["highlight"][0])
            if weight <= EDIT_BYTES and all(len(data) <= MAX_IMAGE_BYTES for data, _, _ in encoded.values()):
                names = {"reduced": f"{stem}-{sent.width()}px.png", "mask": f"{stem}-mask.png",
                         "highlight": f"{stem}-zone.png"}
                return {kind: images.store_image(data, names[kind]) for kind, data in encoded.items()}
        raise _invalid("The picture is too detailed to be sent; choose a smaller one", "INVALID_ATTACHMENT")

    # a turn's edit ------------------------------------------------------------------------
    def descriptor(self, value: object) -> Json | None:
        """The edit carried by ``run.start``, normalized; None for an ordinary message."""
        if value is None:
            return None
        allowed = {"tool", "source", "mask", "highlight", "canvas", "ratio", "reduced", "note"}
        if not isinstance(value, dict) or set(value) - allowed:
            raise _invalid("image_edit has unknown fields")
        tool = value.get("tool")
        if tool not in TOOLS:
            raise _invalid("image_edit names an unknown tool")
        wanted = {"select": {"mask", "highlight"}, "erase": {"mask", "highlight"},
                  "format": {"canvas", "ratio"}}.get(str(tool), set())
        if set(value) & {"mask", "highlight", "canvas", "ratio"} != wanted:
            raise _invalid("image_edit does not carry the pictures of its tool")
        if tool == "format" and "reduced" in value:
            raise _invalid("A format canvas is already reduced")
        edit: Json = {"tool": tool, "source": _identity(value.get("source"), "source")}
        for key in sorted((wanted - {"ratio"}) | ({"reduced"} & set(value))):
            edit[key] = _identity(value.get(key), key)
        if "ratio" in wanted:
            if value.get("ratio") not in ASPECT_RATIOS:
                raise _invalid("image_edit names an unknown format")
            edit["ratio"] = value["ratio"]
        note = value.get("note", "")
        if not isinstance(note, str) or len(note) > 4 * MAX_NOTE or "\0" in note:
            raise _invalid("image_edit.note must be a short text")
        note = " ".join(self.service.redactor.text(note).split())[:MAX_NOTE]
        if note:
            edit["note"] = note
        return edit

    def check(self, session: Json, edit: Json, attachments: list[str]) -> None:
        """An edit's pictures: this chat's own, prepared for this source, in the editor's order."""
        if session["backend"] != "kira_cloud":
            raise KiraError("UNSUPPORTED_IMAGES", "Picture edits run in a Kira Cloud chat")
        original = self.source(session["id"], edit["source"])
        source = original["id"]
        tool = edit["tool"]
        # What stands for the source in front of the model: the source, or its reduced copy.
        sent = source
        if "reduced" in edit:
            self.prepared(edit["reduced"], "reduced", session["id"], source)
            sent = edit["reduced"]
        elif tool != "format" and model_scale(original["width"], original["height"]) < 1.0:
            raise KiraError("INVALID_ATTACHMENT", "A large photo goes to the model reduced: prepare the edit again")
        if tool in MASK_TOOLS:
            self.prepared(edit["mask"], "mask", session["id"], source)
            picture = self.prepared(edit["highlight"], "highlight", session["id"], source)
            if picture["edit"].get("mask") != edit["mask"]:
                raise KiraError("INVALID_ATTACHMENT", "The highlighted copy was made from another selection")
            if picture["edit"].get("reduced", "") != edit.get("reduced", ""):
                raise KiraError("INVALID_ATTACHMENT", "The highlighted copy was made from another copy of the source")
            expected = [sent, edit["highlight"]]
        elif tool == "format":
            canvas = self.prepared(edit["canvas"], "canvas", session["id"], source)
            if canvas["edit"].get("ratio") != edit["ratio"]:
                raise KiraError("INVALID_ATTACHMENT", "The canvas was made for another format")
            expected = [edit["canvas"]]
        else:
            expected = [sent]
        if attachments[:len(expected)] != expected:
            raise KiraError("INVALID_ATTACHMENT", "An edit sends its own pictures first, in the editor's order")
        for metadata in self.service.image_inputs.metadata(attachments[len(expected):]):
            extra = metadata.get("edit")
            if isinstance(extra, dict) and extra.get("kind") in PREPARED_KINDS:
                raise KiraError("INVALID_ATTACHMENT", "A prepared picture can only go with its own edit")

    def recorded(self, run_id: str) -> Json | None:
        """The edit a turn was started with, as saved with its message."""
        row = self.service.store.db.execute(
            "SELECT payload FROM events WHERE run_id=? AND type='message.user' ORDER BY seq LIMIT 1",
            (run_id,)).fetchone()
        if row is None:
            return None
        try:
            edit = json.loads(row[0]).get("image_edit")
        except (ValueError, AttributeError):
            return None
        return edit if isinstance(edit, dict) and edit.get("tool") in TOOLS else None

    # the answer ---------------------------------------------------------------------------
    def inputs(self, edit: Json) -> Json | None:
        """What recomposing a turn's answer needs, read before the answer arrives."""
        if edit.get("tool") not in RECOMPOSED_TOOLS:
            return None
        try:
            inputs: Json = {"tool": edit["tool"],
                            "source": self.service.image_inputs.metadata([edit["source"]])[0]}
            if edit["tool"] in MASK_TOOLS:
                inputs["mask"] = self.service.image_inputs.metadata([edit["mask"]])[0]
            else:
                canvas = self.service.image_inputs.metadata([edit["canvas"]])[0]["edit"]
                inputs["geometry"] = {"size": list(canvas["size"]), "box": list(canvas["box"])}
            return inputs
        except (KiraError, KeyError, TypeError):
            return None

    def recompose(self, inputs: Json, data: bytes) -> tuple[bytes, str]:
        """The picture to keep for an edit's answer, and how it was made (worker thread)."""
        images = self.service.image_inputs.images
        try:
            answer = _decode(data)
            source = _decode(images.read_png(inputs["source"]))
            if inputs["tool"] in MASK_TOOLS:
                mask = mask_from_png(_decode(images.read_png(inputs["mask"])), source.width(), source.height())
                picture, outcome = recompose_zone(source, answer, mask)
            else:
                picture, outcome = recompose_canvas(source, answer, inputs["geometry"])
        except KiraError:
            # The source or the mask is no longer readable: the model's picture stays as it is.
            return data, MODEL_IMAGE
        if outcome != RECOMPOSED:
            return data, outcome
        return _png(picture)[0], outcome

    # versions -----------------------------------------------------------------------------
    def versions(self, params: Json) -> Json:
        """``image_edit.versions``: a picture of this chat, where it comes from and its edits."""
        unknown = set(params) - {"session_id", "image_id"}
        if unknown:
            raise _invalid(f"Unknown parameter: {sorted(unknown)[0]}")
        session_id = params.get("session_id")
        if not isinstance(session_id, str) or not 0 < len(session_id) <= 128:
            raise _invalid("session_id must be a chat identifier")
        session = self.service.store.one("sessions", session_id)
        image_id = _identity(params.get("image_id"), "image_id")
        db = self.service.store.db
        nodes: dict[str, Json] = {}
        # Every picture of the chat in the order it appeared: the photos of a message (and the
        # source of an edit) before its answer. A picture an edit sends again keeps its first place.
        found: list[tuple[str, int, int, int, str, str, str]] = []
        for created_at, rowid, run_id, payload in db.execute(
                "SELECT r.created_at, r.rowid, r.id, e.payload FROM events e JOIN runs r ON r.id=e.run_id "
                "WHERE r.session_id=? AND e.type='message.completed' "
                "AND json_type(e.payload,'$.attachments')='array' "
                "ORDER BY r.created_at, r.rowid, e.seq", (session["id"],)):
            for position, item in enumerate(json.loads(payload).get("attachments", [])):
                identity = item.get("id") if isinstance(item, dict) else None
                if isinstance(identity, str):
                    found.append((created_at, rowid, 1, position, identity, run_id, str(item.get("path") or "")))
        for created_at, rowid, run_id, identity, position in db.execute(
                "SELECT r.created_at, r.rowid, r.id, a.attachment_id, a.position FROM run_image_attachments a "
                "JOIN runs r ON r.id=a.run_id WHERE r.session_id=?", (session["id"],)):
            found.append((created_at, rowid, 0, position, identity, run_id, ""))
        for created_at, rowid, run_id, identity in db.execute(
                "SELECT r.created_at, r.rowid, r.id, json_extract(e.payload,'$.image_edit.source') "
                "FROM events e JOIN runs r ON r.id=e.run_id WHERE r.session_id=? AND e.type='message.user' "
                "AND json_type(e.payload,'$.image_edit.source')='text'", (session["id"],)):
            # The source of an edit, even when only its reduced copy went with the message.
            found.append((created_at, rowid, 0, -1, identity, run_id, ""))
        origins: dict[str, str] = {}
        for created_at, _rowid, answer, _position, identity, run_id, path in sorted(found, key=lambda row: row[:4]):
            if identity not in nodes:
                nodes[identity] = {"id": identity, "run_id": run_id, "created_at": created_at, "path": path}
                origins[identity] = GENERATED if answer else PHOTO
        if image_id not in nodes:
            if not self._unsent(image_id):
                raise KiraError("NOT_FOUND", "This picture is not a picture of this chat")
            # A photo of the composer: one version, the original.
            nodes[image_id] = {"id": image_id, "run_id": "", "created_at": "", "path": ""}
            origins[image_id] = DRAFT
        metadata: dict[str, Json] = {}
        for identity in nodes:
            row = db.execute("SELECT metadata FROM image_attachments WHERE id=?", (identity,)).fetchone()
            if row is not None:
                metadata[identity] = json.loads(row[0])
        prepared = {identity for identity, saved in metadata.items()
                    if isinstance(saved.get("edit"), dict) and saved["edit"].get("kind") in PREPARED_KINDS}
        if image_id in prepared:
            raise KiraError("NOT_FOUND", "This picture is not a picture of this chat")
        # What the editor prepared (masks, highlighted and reduced copies, canvases) is never a version.
        nodes = {identity: node for identity, node in nodes.items() if identity not in prepared}
        parents: dict[str, str] = {}
        for identity in nodes:
            origin = metadata.get(identity, {}).get("edit")
            if isinstance(origin, dict) and origin.get("kind") == "result" and origin.get("source") in nodes:
                parents[identity] = str(origin["source"])
        root = image_id
        seen = {root}
        while root in parents and parents[root] not in seen:
            root = parents[root]
            seen.add(root)
        family = [root]
        for identity in nodes:  # creation order: a parent always comes before its edits
            if identity != root and parents.get(identity) in family:
                family.append(identity)
        family = family[:MAX_VERSIONS]
        runs = {nodes[identity]["run_id"] for identity in family if nodes[identity]["run_id"]}
        costs: dict[str, Json] = {}
        models: dict[str, str] = {}
        notes: dict[str, Json] = {}
        for run_id in runs:
            charged: dict[str, float] = {}
            for (payload,) in db.execute("SELECT payload FROM events WHERE run_id=? AND type='usage'", (run_id,)):
                usage: Any = json.loads(payload)
                for currency, key in (("eur", "charged_eur"), ("usd", "charged_usd"), ("quota", "quota_month_pct")):
                    value = usage.get(key) if isinstance(usage, dict) else None
                    if _number(value) and float(cast(float, value)) >= 0:
                        charged[currency] = charged.get(currency, 0.0) + float(cast(float, value))
            # What the service charged for the turn, in each currency it reported; for an account
            # counted by quota also the share of the month it took (usage.quota of the answer).
            costs[run_id] = {currency: round(charged[currency], 6) if currency in charged else None
                             for currency in ("eur", "usd")}
            if "quota" in charged:
                costs[run_id]["quota"] = round(charged["quota"], 4)
            row = db.execute("SELECT model FROM run_provider_bindings WHERE run_id=?", (run_id,)).fetchone()
            models[run_id] = str(row[0]) if row is not None else ""
            notes[run_id] = self.recorded(run_id) or {}
        versions = []
        for identity in family:
            node = nodes[identity]
            saved = metadata.get(identity, {})
            made: Json = saved["edit"] if isinstance(saved.get("edit"), dict) else {}
            started = notes.get(node["run_id"], {})
            versions.append({
                "id": identity, "parent": parents.get(identity, "") if identity != root else "",
                "name": str(saved.get("name") or ""), "mime": "image/png",
                "width": saved.get("width", 0), "height": saved.get("height", 0),
                "bytes": saved.get("bytes", 0), "sha256": saved.get("sha256", ""),
                "path": node["path"], "run_id": node["run_id"], "created_at": node["created_at"],
                "tool": str(made.get("tool") or "") if identity != root else "",
                "outcome": str(made.get("outcome") or "") if identity != root else "",
                "note": str(started.get("note") or "") if identity != root else "",
                "ratio": str(started.get("ratio") or "") if identity != root else "",
                # A photo was made by no model: the editor proposes one that edits.
                "model": models.get(node["run_id"], "") if origins[identity] == GENERATED else "",
                "origin": origins[identity],
                "cost": costs.get(node["run_id"], {"eur": None, "usd": None}) if identity != root
                else {"eur": None, "usd": None},
            })
        return {"session_id": session["id"], "image_id": image_id, "root": root, "versions": versions}
