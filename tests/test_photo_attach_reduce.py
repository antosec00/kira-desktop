"""Phone photos are attached reduced only as much as the limits require; the file never changes.

Synthetic photos only (gradients plus noise, like a phone's): nothing is sent anywhere.
"""

import hashlib
import os
import struct
from pathlib import Path
from urllib.parse import unquote, urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import (
    QColor, QImage, QImageIOHandler, QImageWriter, QLinearGradient, QPainter, QRadialGradient,
)

from kira.domain.contracts import KiraError
from kira.service import image_attachments
from kira.service.image_attachments import (
    FIT_SIDES, MAX_IMAGE_BYTES, MAX_MESSAGE_BYTES, ImageAttachments, _png, _read, validate_metadata,
)
from kira.service.image_attachments import byte_target as image_byte_target
from test_image_edit import answer_like, color
from test_image_edit_service import FOLDER, answer_of, app, chat, decoded, png, private, turn  # noqa: F401

MiB = 1024 * 1024


def photo(width: int, height: int, noise: int = 7, *, alpha: bool = False) -> QImage:
    """A photo-like picture: soft gradients, a light, and per-channel noise of 0..noise levels."""
    image = QImage(width, height, QImage.Format.Format_ARGB32 if alpha else QImage.Format.Format_RGB32)
    image.fill(QColor(0, 0, 0, 0 if alpha else 255))
    painter = QPainter(image)
    across = QLinearGradient(QPointF(0, 0), QPointF(width, height))
    across.setColorAt(0, QColor(40, 90, 160))
    across.setColorAt(0.5, QColor(220, 180, 120))
    across.setColorAt(1, QColor(30, 60, 40))
    painter.fillRect(image.rect(), across)
    light = QRadialGradient(QPointF(width * 0.3, height * 0.4), min(width, height) * 0.4)
    light.setColorAt(0, QColor(250, 240, 200, 200))
    light.setColorAt(1, QColor(250, 240, 200, 0))
    painter.fillRect(image.rect(), light)
    if noise:
        layer = QImage(width, height, QImage.Format.Format_RGB32)
        table = bytes(value % (noise + 1) for value in range(256))
        bits = memoryview(layer.bits())  # type: ignore[arg-type]
        bits[:] = os.urandom(len(bits)).translate(table)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        painter.drawImage(0, 0, layer)
    painter.end()
    return image


def write(path: Path, image: QImage, fmt: bytes = b"png", *, rotate: bool = False) -> Path:
    writer = QImageWriter(str(path), fmt)
    if rotate:  # a phone held upright: the pixels lie on their side, EXIF turns them
        writer.setTransformation(QImageIOHandler.Transformation.TransformationRotate90)
    if fmt == b"jpeg":
        writer.setQuality(95)
    assert writer.write(image), writer.errorString()
    return path


def saved(item: dict) -> Path:
    return Path(unquote(urlsplit(item["preview_url"]).path))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------------------------------ reducing
def test_a_phone_photo_is_reduced_only_as_much_as_needed_and_the_file_never_changes(tmp_path):
    source = write(tmp_path / "IMG_2041.png", photo(4032, 3024))
    # At its own size the photo does not fit: that is what was refused before.
    assert MAX_IMAGE_BYTES < source.stat().st_size <= image_attachments.MAX_SOURCE_BYTES
    before, stat = digest(source), source.stat()
    item = ImageAttachments(tmp_path / "images").import_file(str(source))
    assert item["bytes"] <= MAX_IMAGE_BYTES and item["bytes"] == saved(item).stat().st_size
    assert (item["original_width"], item["original_height"]) == (4032, 3024)
    longest = max(item["width"], item["height"])
    assert longest in FIT_SIDES and item["width"] * 3024 == item["height"] * 4032
    # Only as much as needed: the next size up does not fit (or barely would).
    larger = [side for side in FIT_SIDES if longest < side < 4032]
    if larger:
        decoded_source, _, _ = _read(source.read_bytes(), photo=True)
        assert len(_png(decoded_source, larger[-1])[0]) > MAX_IMAGE_BYTES * 0.9
    validate_metadata([item])
    # The file on the computer is the same file, unchanged.
    assert digest(source) == before and source.stat().st_mtime_ns == stat.st_mtime_ns


def test_a_small_photo_keeps_its_size_and_its_metadata_stay_as_before(tmp_path):
    source = write(tmp_path / "small.jpg", photo(1600, 1200), b"jpeg")
    item = ImageAttachments(tmp_path / "images").import_file(str(source))
    assert (item["width"], item["height"]) == (1600, 1200)
    assert set(item) == {"id", "name", "mime", "width", "height", "bytes", "sha256", "preview_url"}


def test_a_lower_byte_target_reduces_more_and_is_bounded(tmp_path):
    source = write(tmp_path / "second.png", photo(3000, 2250))
    images = ImageAttachments(tmp_path / "images")
    item = images.import_file(str(source), 2 * MiB)
    assert item["bytes"] <= 2 * MiB and max(item["width"], item["height"]) < 3000
    assert (item["original_width"], item["original_height"]) == (3000, 2250)
    for wrong in (0, image_attachments.MIN_IMAGE_BYTES - 1, MAX_IMAGE_BYTES + 1, True, 2.5):
        with pytest.raises(KiraError) as raised:
            images.import_file(str(source), wrong)  # type: ignore[arg-type]
        assert raised.value.code == "INVALID_ARGUMENT"


def test_a_transparent_png_stays_transparent_when_reduced(tmp_path):
    picture = photo(3000, 2000, alpha=True)
    painter = QPainter(picture)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.fillRect(QRect(0, 0, 1000, 2000), QColor(0, 0, 0, 0))  # the left third is clear
    painter.end()
    item = ImageAttachments(tmp_path / "images").import_file(str(write(tmp_path / "logo.png", picture)), MiB)
    assert item["width"] < 3000 and (item["original_width"], item["original_height"]) == (3000, 2000)
    kept = QImage(str(saved(item)))
    assert kept.hasAlphaChannel()
    assert kept.pixelColor(5, kept.height() // 2).alpha() == 0
    assert kept.pixelColor(kept.width() - 5, kept.height() // 2).alpha() == 255


def test_a_turned_jpeg_stays_upright_when_reduced(tmp_path):
    lying = photo(4000, 3000, 3)
    painter = QPainter(lying)
    painter.fillRect(QRect(0, 0, 400, 300), QColor(255, 255, 255))  # top left, before turning
    painter.end()
    source = write(tmp_path / "IMG_0001.jpg", lying, b"jpeg", rotate=True)
    item = ImageAttachments(tmp_path / "images").import_file(str(source), MiB)
    assert item["width"] < item["height"] < 4000
    assert (item["original_width"], item["original_height"]) == (3000, 4000)
    kept = QImage(str(saved(item)))
    # Turned a quarter clockwise, the white corner is at the top right.
    assert color(kept, kept.width() - 3, 3)[0] > 240 and color(kept, 3, 3)[0] < 240
    assert b"Exif" not in saved(item).read_bytes()


def test_photos_beyond_32_megapixels_are_decoded_already_reduced(tmp_path, monkeypatch):
    # A 48 MP photo of a phone: decoded at half its size, never whole.
    source = write(tmp_path / "IMG_48MP.jpg", photo(8000, 6000, 3), b"jpeg")
    item = ImageAttachments(tmp_path / "images").import_file(str(source))
    assert (item["original_width"], item["original_height"]) == (8000, 6000)
    assert max(item["width"], item["height"]) <= 4000 and item["bytes"] <= MAX_IMAGE_BYTES
    validate_metadata([item])
    # The same with a photo turned by its EXIF orientation (a tiny one, under a lower limit).
    monkeypatch.setattr(image_attachments, "MAX_PIXELS", 3000)
    turned = write(tmp_path / "turned.jpg", photo(80, 60, 0), b"jpeg", rotate=True)
    item = ImageAttachments(tmp_path / "small").import_file(str(turned))
    assert (item["width"], item["height"]) == (30, 40)
    assert (item["original_width"], item["original_height"]) == (60, 80)


# ------------------------------------------------------------------------------ refusals
HEIC = (struct.pack(">I", 24) + b"ftypheic" + b"\0\0\0\0" + b"mif1heic") + b"\0" * 64
AVIF = (struct.pack(">I", 24) + b"ftypavif" + b"\0\0\0\0" + b"avifmif1") + b"\0" * 64
ANIMATED_GIF = (bytes.fromhex("47494638396101000100800000000000ffffff")
                + bytes.fromhex("21f90400000000002c0000000001000100000202440100") * 2 + b";")


@pytest.mark.parametrize("case,expected", [
    ("heic", image_attachments.HEIF_PHOTO), ("avif", image_attachments.NOT_AN_IMAGE),
    ("text", image_attachments.NOT_AN_IMAGE), ("animated", image_attachments.ANIMATED),
    ("empty", image_attachments.EMPTY_FILE), ("damaged", image_attachments.DAMAGED),
    ("too_many_bytes", image_attachments.TOO_MANY_BYTES), ("png_pixels", image_attachments.WHOLE_PIXELS),
    ("photo_pixels", image_attachments.TOO_MANY_PIXELS)])
def test_the_refusals_that_remain_have_stable_messages(tmp_path, monkeypatch, case, expected):
    source = tmp_path / "picked"
    if case in {"heic", "avif", "text", "animated", "empty"}:
        source.write_bytes({"heic": HEIC, "avif": AVIF, "text": b"Not an image", "animated": ANIMATED_GIF,
                            "empty": b""}[case])
    elif case == "damaged":
        write(source, photo(40, 30), b"png")
        source.write_bytes(source.read_bytes()[:-20])
    elif case == "too_many_bytes":
        write(source, photo(40, 30), b"png")
        monkeypatch.setattr(image_attachments, "MAX_SOURCE_BYTES", 100)
    elif case == "png_pixels":
        write(source, photo(40, 30), b"png")
        monkeypatch.setattr(image_attachments, "MAX_PIXELS", 1000)
    else:
        write(source, photo(40, 30), b"jpeg")
        monkeypatch.setattr(image_attachments, "MAX_PIXELS", 1000)
        monkeypatch.setattr(image_attachments, "MAX_PHOTO_PIXELS", 1100)
    with pytest.raises(KiraError) as raised:
        ImageAttachments(tmp_path / "images").import_file(str(source))
    assert raised.value.code == "INVALID_ATTACHMENT" and str(raised.value) == expected


def test_the_metadata_of_a_reduced_photo_are_checked(tmp_path):
    item = ImageAttachments(tmp_path / "images").import_file(str(write(tmp_path / "p.png", photo(40, 30))))
    validate_metadata([item])  # an image saved before this change: no original size
    reduced = {**item, "original_width": 4032, "original_height": 3024}
    validate_metadata([reduced])
    for wrong in ({"original_width": 4032}, {"original_width": 4032, "original_height": "3024"},
                  {"original_width": True, "original_height": 3024},
                  {"original_width": 40, "original_height": 30},  # not larger: nothing was reduced
                  {"original_width": 20, "original_height": 3000},
                  {"original_width": 20_000, "original_height": 20_000}):
        with pytest.raises(KiraError):
            validate_metadata([{**item, **wrong}])


# --------------------------------------------------------------------- through the service
async def test_four_phone_photos_go_in_one_message(app, tmp_path):  # noqa: F811
    service, backend, project, _ = app
    session = await chat(service, project)
    items = []
    for number in range(4):
        source = write(tmp_path / f"IMG_{number}.png", photo(3000, 2250))
        assert source.stat().st_size > MAX_IMAGE_BYTES  # each one alone was refused before
        target = image_byte_target([item["bytes"] for item in items])
        # 8 MiB for the first; each later one keeps 2 MiB for every photo that may still come.
        used = sum(item["bytes"] for item in items)
        assert target == min(8 * MiB, 16 * MiB - used - 2 * MiB * (3 - number)) >= 2 * MiB
        items.append((await service.dispatch("attachment.import", {"path": str(source), "max_bytes": target}))
                     ["attachment"])
    assert sum(item["bytes"] for item in items) <= MAX_MESSAGE_BYTES
    assert all("original_width" in item for item in items)
    run = await turn(service, session, "Guarda queste foto", "four-photos",
                     attachments=[item["id"] for item in items])
    assert len(backend.received[-1]) == 4
    # The message keeps the original sizes for its cards.
    (row,) = service.store.all("SELECT payload FROM events WHERE run_id=? AND type='message.user'", (run["id"],))
    assert [(item["original_width"], item["original_height"]) for item in row["payload"]["attachments"]] == \
        [(3000, 2250)] * 4
    with pytest.raises(KiraError) as raised:
        await service.dispatch("attachment.import", {"path": str(tmp_path / "IMG_0.png"), "max_bytes": 1024})
    assert raised.value.code == "INVALID_ARGUMENT"


@pytest.mark.parametrize("tool", ["select", "erase"])
async def test_the_editor_recomposes_a_reduced_photo_at_its_saved_size(app, tmp_path, tool):  # noqa: F811
    service, backend, project, root = app
    session = await chat(service, project)
    source = write(tmp_path / "IMG_3000.png", photo(3200, 2400, 3))
    attached = (await service.dispatch("attachment.import", {"path": str(source), "max_bytes": 4 * MiB}))["attachment"]
    width, height = attached["width"], attached["height"]
    assert (attached["original_width"], attached["original_height"]) == (3200, 2400) and width < 3200
    original = decoded(private(service, attached["id"]).read_bytes())
    zone = [{"mode": "paint", "size": 300, "points": [[width // 2, height // 2]]}]
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": attached["id"], "tool": tool, "strokes": zone})
    sent = prepared["attachments"]
    model_width, model_height = sent[-1]["width"], sent[-1]["height"]
    assert max(model_width, model_height) <= 2048
    first = sent[0]["id"] if "reduced" in prepared["image_edit"] else attached["id"]
    answer = answer_like(decoded(private(service, first).read_bytes()), model_width, model_height,
                         recolor=QRect(model_width // 2 - 30, model_height // 2 - 30, 60, 60))
    backend.queued = [png(answer)]
    # A photo still larger than the model's side goes as its reduced copy, else as it is.
    pictures = ([] if "reduced" in prepared["image_edit"] else [attached["id"]]) + [picture["id"] for picture in sent]
    run = await turn(service, session, "Seleziona — blu", "reduced-" + tool,
                     attachments=pictures, image_edit=prepared["image_edit"])
    result = answer_of(service, run)
    assert result["edit"]["outcome"] == "recomposed"
    # Full resolution is the photo as Kira saved it, not the file on the computer.
    full = decoded(Path(result["path"]).read_bytes())
    assert Path(result["path"]).parent == root / FOLDER
    assert (full.width(), full.height()) == (width, height)
    for x, y in ((10, 10), (width - 10, height - 10), (width - 10, 10)):
        assert color(full, x, y) == color(original, x, y), (x, y)
    assert color(full, width // 2, height // 2)[2] > 150


def test_a_noisy_photo_without_transparency_keeps_its_size_as_rgb(tmp_path):
    """A photo is saved as RGB: no alpha channel to weigh it down, so it keeps a larger side.

    The byte target lies between the photo's RGB and RGBA PNG: an RGBA copy would have to
    be reduced (with Qt, the 0.46.0 kept a 54 MP phone photo at 2560 px; RGBA alone made it 2048).
    """
    import io

    from PIL import Image

    picture = photo(1600, 1200, 40)
    source = write(tmp_path / "noisy.png", picture)
    decoded, _, _ = _read(source.read_bytes(), photo=True)
    rgb = len(_png(decoded)[0])
    with Image.open(source) as opened:
        heavier = io.BytesIO()
        opened.convert("RGBA").save(heavier, "PNG")
    assert rgb < len(heavier.getvalue()) and rgb >= image_attachments.MIN_IMAGE_BYTES
    limit = (rgb + len(heavier.getvalue())) // 2
    item = ImageAttachments(tmp_path / "cache").import_file(str(source), limit)
    assert (item["width"], item["height"]) == (1600, 1200) and item["bytes"] == rgb <= limit
    with Image.open(saved(item)) as sent:
        assert sent.mode == "RGB"
