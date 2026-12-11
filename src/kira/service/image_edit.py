"""Edits of pictures made by Kira Cloud: what the model receives, and what Kira keeps.

An edit is an ordinary turn of its chat. The interface sends the user's brush strokes; the
service draws them into a private mask and a highlighted copy of the source (select, erase),
or places the source on a larger canvas (format). These pictures are prepared on this
computer, in the private attachment cache, and travel only as the turn's explicit
attachments. When the answer arrives, the service puts the source's own pixels back outside
the zone, so only what the user selected changes. Nothing here contacts a provider.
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
from kira.service.image_attachments import _decode, _png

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
#: The longest side of a format canvas, like Kira's private copies.
MAX_CANVAS_SIDE = 2048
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
#: Pictures the editor prepares; they belong to one edit of one chat.
PREPARED_KINDS = frozenset({"mask", "highlight", "canvas"})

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


def canvas_geometry(width: int, height: int, ratio: str) -> Json:
    """Size of the enlarged canvas, and where the source sits in it (centred)."""
    if ratio not in ASPECT_RATIOS:
        raise _invalid("Choose one of the formats Kira Cloud accepts")
    target, current = ratio_value(ratio), width / height
    if abs(target / current - 1) <= RATIO_TOLERANCE:
        raise _invalid("The picture already has this format: choose another one")
    full_width, full_height = (round(height * target), height) if target > current \
        else (width, round(width / target))
    scale = min(1.0, MAX_CANVAS_SIDE / max(full_width, full_height))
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


def recompose_zone(source: QImage, answer: QImage, mask: QImage) -> tuple[QImage, str]:
    """Select and erase: the answer inside the zone, the source's own pixels outside it.

    When the answer has another format, or the scene outside the zone moved, the model
    changed the framing: its picture is kept as it is.
    """
    width, height = source.width(), source.height()
    if not _same_ratio(answer, width, height):
        return answer, MODEL_IMAGE
    fitted = _scaled(answer, width, height)
    difference = mean_difference(source, fitted, mask)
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
    difference = mean_difference(placed, fitted.copy(x, y, box_width, box_height))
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
    def result(self, session_id: str, identity: object) -> Json:
        """Metadata of a picture that an answer of this chat produced (Kira's private copy)."""
        identity = _identity(identity, "source")
        owned = self.service.store.db.execute(
            "SELECT 1 FROM events e JOIN runs r ON r.id=e.run_id, json_each(e.payload,'$.attachments') j "
            "WHERE r.session_id=? AND e.type='message.completed' "
            "AND json_type(e.payload,'$.attachments')='array' AND json_extract(j.value,'$.id')=? LIMIT 1",
            (session_id, identity)).fetchone()
        if owned is None:
            raise KiraError("INVALID_ATTACHMENT", "The picture to edit is not a picture of this chat")
        return self.service.image_inputs.metadata([identity])[0]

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
        """``image_edit.prepare``: the mask and highlighted copy, or the canvas, of one edit."""
        unknown = set(params) - {"session_id", "source", "tool", "strokes", "ratio"}
        if unknown:
            raise _invalid(f"Unknown parameter: {sorted(unknown)[0]}")
        session_id = params.get("session_id")
        if not isinstance(session_id, str) or not 0 < len(session_id) <= 128:
            raise _invalid("session_id must be a chat identifier")
        session = self.service.store.one("sessions", session_id)
        tool = params.get("tool")
        if tool not in RECOMPOSED_TOOLS:
            raise _invalid("Only select, erase and format prepare pictures")
        source = self.result(session["id"], params.get("source"))
        drawn: list[_Stroke] = []
        ratio = ""
        if tool in MASK_TOOLS:
            if "ratio" in params:
                raise _invalid("A selection has no format")
            drawn = strokes(params.get("strokes"), source["width"], source["height"])
        else:
            if "strokes" in params:
                raise _invalid("A format has no selection")
            chosen = params.get("ratio")
            ratio = chosen if isinstance(chosen, str) else ""
            if ratio not in ASPECT_RATIOS:
                raise _invalid("Choose one of the formats Kira Cloud accepts")
        made = await asyncio.to_thread(self._draw, source, str(tool), drawn, ratio)
        origin = {"session_id": session["id"], "source": source["id"]}
        if tool in MASK_TOOLS:
            mask, picture = made
            mask = self.service.image_inputs.save({**mask, "edit": {"kind": "mask", **origin}})
            picture = self.service.image_inputs.save(
                {**picture, "edit": {"kind": "highlight", **origin, "mask": mask["id"]}})
            edit = {"tool": tool, "source": source["id"], "mask": mask["id"], "highlight": picture["id"]}
        else:
            geometry, picture = made
            picture = self.service.image_inputs.save(
                {**picture, "edit": {"kind": "canvas", **origin, "ratio": ratio, **geometry}})
            edit = {"tool": tool, "source": source["id"], "canvas": picture["id"], "ratio": ratio}
        return {"attachments": [picture], "image_edit": edit}

    def _draw(self, source: Json, tool: str, drawn: list[_Stroke], ratio: str) -> tuple[Json, Json]:
        images = self.service.image_inputs.images
        picture = _decode(images.read_png(source))
        stem = Path(str(source.get("name") or "image.png")).stem[:80] or "image"
        if tool in MASK_TOOLS:
            mask = render_mask(picture.width(), picture.height(), drawn)
            if not covered(mask):
                raise _invalid("Select a zone with the brush before sending")
            return (images.store_image(mask_png(mask), f"{stem}-mask.png"),
                    images.store_image(highlight(picture, mask), f"{stem}-zone.png"))
        geometry = canvas_geometry(picture.width(), picture.height(), ratio)
        return geometry, images.store_image(format_canvas(picture, geometry),
                                            f"{stem}-{ratio.replace(':', 'x')}.png")

    # a turn's edit ------------------------------------------------------------------------
    def descriptor(self, value: object) -> Json | None:
        """The edit carried by ``run.start``, normalized; None for an ordinary message."""
        if value is None:
            return None
        allowed = {"tool", "source", "mask", "highlight", "canvas", "ratio", "note"}
        if not isinstance(value, dict) or set(value) - allowed:
            raise _invalid("image_edit has unknown fields")
        tool = value.get("tool")
        if tool not in TOOLS:
            raise _invalid("image_edit names an unknown tool")
        wanted = {"select": {"mask", "highlight"}, "erase": {"mask", "highlight"},
                  "format": {"canvas", "ratio"}}.get(str(tool), set())
        if set(value) & {"mask", "highlight", "canvas", "ratio"} != wanted:
            raise _invalid("image_edit does not carry the pictures of its tool")
        edit: Json = {"tool": tool, "source": _identity(value.get("source"), "source")}
        for key in sorted(wanted - {"ratio"}):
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
        source = self.result(session["id"], edit["source"])["id"]
        tool = edit["tool"]
        if tool in MASK_TOOLS:
            self.prepared(edit["mask"], "mask", session["id"], source)
            picture = self.prepared(edit["highlight"], "highlight", session["id"], source)
            if picture["edit"].get("mask") != edit["mask"]:
                raise KiraError("INVALID_ATTACHMENT", "The highlighted copy was made from another selection")
            expected = [source, edit["highlight"]]
        elif tool == "format":
            canvas = self.prepared(edit["canvas"], "canvas", session["id"], source)
            if canvas["edit"].get("ratio") != edit["ratio"]:
                raise KiraError("INVALID_ATTACHMENT", "The canvas was made for another format")
            expected = [edit["canvas"]]
        else:
            expected = [source]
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
        for run_id, created_at, payload in db.execute(
                "SELECT r.id, r.created_at, e.payload FROM events e JOIN runs r ON r.id=e.run_id "
                "WHERE r.session_id=? AND e.type='message.completed' "
                "AND json_type(e.payload,'$.attachments')='array' "
                "ORDER BY r.created_at, r.rowid, e.seq", (session["id"],)):
            for item in json.loads(payload).get("attachments", []):
                identity = item.get("id") if isinstance(item, dict) else None
                if not isinstance(identity, str) or identity in nodes:
                    continue
                nodes[identity] = {"id": identity, "run_id": run_id, "created_at": created_at,
                                   "path": str(item.get("path") or "")}
        if image_id not in nodes:
            raise KiraError("NOT_FOUND", "This picture is not a picture of this chat")
        metadata: dict[str, Json] = {}
        for identity in nodes:
            row = db.execute("SELECT metadata FROM image_attachments WHERE id=?", (identity,)).fetchone()
            if row is not None:
                metadata[identity] = json.loads(row[0])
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
        runs = {nodes[identity]["run_id"] for identity in family}
        costs: dict[str, Json] = {}
        models: dict[str, str] = {}
        notes: dict[str, Json] = {}
        for run_id in runs:
            charged: dict[str, float] = {}
            for (payload,) in db.execute("SELECT payload FROM events WHERE run_id=? AND type='usage'", (run_id,)):
                usage: Any = json.loads(payload)
                for currency in ("eur", "usd"):
                    value = usage.get("charged_" + currency) if isinstance(usage, dict) else None
                    if _number(value) and float(cast(float, value)) >= 0:
                        charged[currency] = charged.get(currency, 0.0) + float(cast(float, value))
            # What the service charged for the turn, in each currency it reported.
            costs[run_id] = {currency: round(charged[currency], 6) if currency in charged else None
                             for currency in ("eur", "usd")}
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
                "model": models.get(node["run_id"], ""),
                "cost": costs.get(node["run_id"], {"eur": None, "usd": None}) if identity != root
                else {"eur": None, "usd": None},
            })
        return {"session_id": session["id"], "image_id": image_id, "root": root, "versions": versions}
