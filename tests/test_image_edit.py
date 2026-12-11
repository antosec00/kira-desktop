"""The picture editor's rules and drawing: tools per model, price, mask, highlight, canvas, recomposition."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from kira.domain.contracts import KiraError
from kira.domain.image_edit import available_tools, price_estimate
from kira.service import image_edit as edit


def scene(width: int = 320, height: int = 240) -> QImage:
    """A synthetic picture: bands of colour, so a moved scene is easy to tell apart."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    for band in range(8):
        painter.fillRect(QRect(band * width // 8, 0, width // 8 + 1, height),
                         QColor(30 * band, 255 - 25 * band, (60 * band) % 256))
    painter.fillRect(QRect(width // 2 - 20, height // 2 - 20, 40, 40), QColor(200, 90, 40))  # the "cup"
    painter.end()
    return image


def cup_strokes(width: int = 320, height: int = 240) -> list:
    return [{"mode": "paint", "size": 30, "points": [[width / 2 - 8, height / 2 - 8], [width / 2 + 8, height / 2 + 8]]}]


def color(image: QImage, x: int, y: int) -> tuple[int, int, int]:
    pixel = image.pixelColor(x, y)
    return pixel.red(), pixel.green(), pixel.blue()


def close(first: tuple[int, int, int], second: tuple[int, int, int], tolerance: int = 3) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(first, second))


# ------------------------------------------------------------------------- tools and price
def test_catalog_list_decides_the_tools_even_when_empty() -> None:
    every = ["describe", "style", "select", "erase", "format"]
    assert available_tools(["format", "select", "describe", "erase", "style"], vision=True, limit=14) == every
    # The catalog's word is final: an empty list means no tool, unknown names are ignored.
    assert available_tools([], vision=True, limit=14) == []
    assert available_tools(["describe", "paint"], vision=True, limit=14) == ["describe"]
    # Select and erase send two pictures: a model that takes one reference cannot use them.
    assert available_tools(every, vision=True, limit=1) == ["describe", "style", "format"]
    # A model that does not read pictures has no tools, whatever the list says.
    assert available_tools(every, vision=False, limit=0) == []
    assert available_tools(every, vision=True, limit=0) == []
    # A listed model with an unstated limit follows the chat's limit of four.
    assert available_tools(every, vision=True, limit=None) == every


def test_without_the_catalog_list_only_describe_and_style_for_models_that_read_pictures() -> None:
    assert available_tools(None, vision=True, limit=3) == ["describe", "style"]
    assert available_tools(None, vision=True, limit=1) == ["describe", "style"]
    assert available_tools(None, vision=True, limit=0) == []
    assert available_tools(None, vision=True, limit=None) == []
    assert available_tools(None, vision=False, limit=4) == []


def test_price_estimate_is_the_picture_plus_each_reference_sent() -> None:
    # Nano Banana 3 with Select: the picture, the source and its highlighted copy.
    assert price_estimate(0.0501, 0.002526, 2) == pytest.approx(0.055152)
    assert price_estimate(0.0501, 0.002526, 1) == pytest.approx(0.052626)
    # An unknown price per reference counts the picture alone; no picture price, no estimate.
    assert price_estimate(0.046, None, 3) == pytest.approx(0.046)
    assert price_estimate(0.0, 0.002, 1) is None and price_estimate(None, 0.002, 1) is None
    assert price_estimate(True, 0.002, 1) is None and price_estimate(0.05, -1, 1) == pytest.approx(0.05)


# --------------------------------------------------------------------- strokes and the mask
def test_strokes_are_checked_before_anything_is_drawn() -> None:
    assert edit.strokes(cup_strokes(), 320, 240)[0][0] is False
    bad = [
        [], "strokes", [{"mode": "fill", "size": 10, "points": [[1, 1]]}],
        [{"mode": "paint", "size": 0, "points": [[1, 1]]}],
        [{"mode": "paint", "size": 10, "points": []}],
        [{"mode": "paint", "size": 10, "points": [[1, "a"]]}],
        [{"mode": "paint", "size": 10, "points": [[float("nan"), 1]]}],
        [{"mode": "paint", "size": 10, "points": [[900, 1]]}],
        [{"mode": "paint", "size": 10, "points": [[1, 1]], "color": "red"}],
        [{"mode": "paint", "size": 10, "points": [[1, 1]]}] * (edit.MAX_STROKES + 1),
        [{"mode": "paint", "size": 10, "points": [[1, 1]] * (edit.MAX_POINTS + 1)}],
    ]
    for strokes in bad:
        with pytest.raises(KiraError) as raised:
            edit.strokes(strokes, 320, 240)
        assert raised.value.code == "INVALID_ARGUMENT"


def test_brush_adds_to_the_zone_and_the_eraser_takes_away() -> None:
    drawn = edit.strokes([
        {"mode": "paint", "size": 40, "points": [[60, 60], [200, 60]]},
        {"mode": "erase", "size": 40, "points": [[130, 60]]},
        {"mode": "paint", "size": 20, "points": [[250, 200]]},
    ], 320, 240)
    mask = edit.render_mask(320, 240, drawn)
    assert mask.pixelColor(70, 60).alpha() == 255 and mask.pixelColor(190, 60).alpha() == 255
    assert mask.pixelColor(130, 60).alpha() == 0          # erased
    assert mask.pixelColor(250, 200).alpha() == 255       # a single tap is a dot
    assert mask.pixelColor(10, 200).alpha() == 0
    assert edit.covered(mask)
    erased = edit.render_mask(320, 240, edit.strokes([
        {"mode": "paint", "size": 10, "points": [[60, 60]]}, {"mode": "erase", "size": 40, "points": [[60, 60]]}], 320, 240))
    assert not edit.covered(erased)
    # Kept as white on black, and read back as the same zone.
    kept = edit.mask_png(mask)
    assert kept.format() == QImage.Format.Format_Grayscale8 and color(kept, 70, 60) == (255, 255, 255)
    back = edit.mask_from_png(kept, 320, 240)
    assert back.pixelColor(70, 60).alpha() == 255 and back.pixelColor(130, 60).alpha() == 0


def test_highlighted_copy_tints_the_zone_and_draws_a_magenta_contour() -> None:
    source = scene()
    mask = edit.render_mask(320, 240, edit.strokes(
        [{"mode": "paint", "size": 60, "points": [[160, 120]]}], 320, 240))
    copy = edit.highlight(source, mask)
    assert (copy.width(), copy.height()) == (320, 240)
    inside = color(source, 160, 120)
    expected = tuple(round(value * 0.6 + tint * 0.4) for value, tint in zip(inside, (255, 0, 200)))
    assert close(color(copy, 160, 120), expected)  # 40% magenta over the picture
    assert color(copy, 160, 90) == (255, 0, 200)   # the contour, on the zone's edge
    assert color(copy, 160, 87) == color(source, 160, 87) or close(color(copy, 160, 87), (255, 0, 200), 80)
    assert color(copy, 10, 10) == color(source, 10, 10) and color(copy, 160, 80) == color(source, 160, 80)


# ---------------------------------------------------------------------------- the canvas
def test_canvas_geometry_matches_the_probe_and_keeps_within_bounds() -> None:
    # The probe's canvas: 1024×768 to 16:9 is 1365×768 with the source centred.
    assert edit.canvas_geometry(1024, 768, "16:9") == {"size": [1365, 768], "box": [171, 0, 1024, 768]}
    assert edit.canvas_geometry(1024, 768, "9:16") == {"size": [1024, 1820], "box": [0, 526, 1024, 768]}
    assert edit.canvas_geometry(1024, 768, "1:1") == {"size": [1024, 1024], "box": [0, 128, 1024, 768]}
    # A large source shrinks with its canvas: the long side stays at Kira's private-copy size.
    large = edit.canvas_geometry(2048, 1536, "21:9")
    assert large["size"] == [2048, 878] and max(large["size"]) <= edit.MAX_CANVAS_SIDE
    assert large["box"] == [439, 0, 1170, 878]
    for ratio in ("4:3", "5:4x", "7:5", ""):
        with pytest.raises(KiraError):
            edit.canvas_geometry(1024, 768, ratio)


def test_canvas_has_the_source_in_the_centre_and_neutral_sides() -> None:
    source = scene()
    geometry = edit.canvas_geometry(320, 240, "16:9")
    canvas = edit.format_canvas(source, geometry)
    x, y, width, height = geometry["box"]
    assert (canvas.width(), canvas.height()) == tuple(geometry["size"]) == (427, 240)
    assert color(canvas, 2, 120) == (128, 128, 128) and color(canvas, 424, 120) == (128, 128, 128)
    assert color(canvas, x + 10, 30) == color(source, 10, 30)
    assert color(canvas, x + width - 1, y + height - 1) == color(source, width - 1, height - 1)


# ------------------------------------------------------------------------ recomposition
def answer_like(source: QImage, width: int, height: int, *, recolor: QRect | None = None,
                shift: int = 0) -> QImage:
    """What a model returns: the scene at its own size, the zone changed, maybe moved."""
    answer = QImage(width, height, QImage.Format.Format_RGB32)
    answer.fill(QColor(255, 255, 255))
    painter = QPainter(answer)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRect(shift, shift, width, height), source)
    if recolor is not None:
        scale = width / source.width()
        painter.fillRect(QRect(round(recolor.x() * scale), round(recolor.y() * scale),
                               round(recolor.width() * scale), round(recolor.height() * scale)), QColor(30, 60, 230))
    painter.end()
    return answer


def test_zone_is_taken_from_the_answer_and_the_rest_from_the_source() -> None:
    source = scene()
    mask = edit.render_mask(320, 240, edit.strokes(cup_strokes(), 320, 240))
    # The model answers at its own size (1152×864 for a 1024×768 source in the probe).
    answer = answer_like(source, 360, 270, recolor=QRect(130, 90, 60, 60))
    picture, outcome = edit.recompose_zone(source, answer, mask)
    assert outcome == edit.RECOMPOSED and (picture.width(), picture.height()) == (320, 240)
    assert close(color(picture, 160, 120), (30, 60, 230), 6)            # inside: the model's change
    for x, y in ((10, 10), (300, 230), (160, 60), (100, 120)):          # outside: the source, exactly
        assert color(picture, x, y) == color(source, x, y)


def test_an_answer_that_changed_the_framing_is_kept_as_it_is() -> None:
    source = scene()
    mask = edit.render_mask(320, 240, edit.strokes(cup_strokes(), 320, 240))
    other_ratio = answer_like(source, 300, 300)
    picture, outcome = edit.recompose_zone(source, other_ratio, mask)
    assert outcome == edit.MODEL_IMAGE and picture is other_ratio
    moved = answer_like(source, 320, 240, shift=24)
    assert edit.mean_difference(source, moved, mask) > edit.FRAMING_LIMIT
    picture, outcome = edit.recompose_zone(source, moved, mask)
    assert outcome == edit.MODEL_IMAGE and picture is moved
    # Within the tolerance of a percent or two the format is the same.
    nearly = answer_like(source, 322, 240, recolor=QRect(130, 90, 60, 60))
    assert edit.recompose_zone(source, nearly, mask)[1] == edit.RECOMPOSED


def test_format_keeps_the_source_in_the_centre_and_the_models_new_sides() -> None:
    source = scene()
    geometry = edit.canvas_geometry(320, 240, "16:9")
    x, _, width, _ = geometry["box"]
    canvas = edit.format_canvas(source, geometry)
    painter = QPainter(canvas)
    painter.fillRect(QRect(0, 0, x, 240), QColor(240, 200, 120))
    painter.fillRect(QRect(x + width, 0, 427 - x - width, 240), QColor(240, 200, 120))
    painter.end()
    answer = canvas.scaled(448, 252, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    picture, outcome = edit.recompose_canvas(source, answer, geometry)
    assert outcome == edit.RECOMPOSED and (picture.width(), picture.height()) == (427, 240)
    assert close(color(picture, 10, 120), (240, 200, 120), 4)
    assert color(picture, x + 100, 120) == color(source, 100, 120)
    # Another format, or a centre that is no longer the source: the model's picture stays.
    assert edit.recompose_canvas(source, answer.scaled(400, 400), geometry)[1] == edit.MODEL_IMAGE
    redrawn = answer.copy()
    redrawn.fill(QColor(20, 20, 20))
    assert edit.recompose_canvas(source, redrawn, geometry)[1] == edit.MODEL_IMAGE
