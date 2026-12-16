"""Local generated fixtures only; importing and checking images uses no network."""

import base64
import hashlib
import os
import struct
import zlib
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from PySide6.QtGui import QColor, QColorSpace, QImage

from kira.domain.contracts import KiraError
from kira.service import image_attachments
from kira.service.image_attachments import ImageAttachments, validate_metadata


def make_image(path: Path, *, format: str = "PNG") -> Path:
    image = QImage(12, 8, QImage.Format.Format_RGBA8888)
    image.fill(0xFF317BCC)
    image.setText("Description", "synthetic-private-metadata")
    image.setColorSpace(QColorSpace.NamedColorSpace.SRgb)
    assert image.save(str(path), format)
    return path


def preview(item):
    return Path(unquote(urlsplit(item["preview_url"]).path))


def test_import_is_an_immutable_metadata_free_snapshot(tmp_path):
    source = make_image(tmp_path / "selected.png")
    images = ImageAttachments(tmp_path / "image-attachments")
    item = images.import_file(str(source))
    saved = preview(item)
    original = QImage(str(source))
    normalized = QImage(str(saved))
    assert normalized.size() == original.size()
    assert normalized.pixelColor(2, 3) == original.pixelColor(2, 3)
    assert normalized.textKeys() == [] and not normalized.colorSpace().isValid()
    assert b"synthetic-private-metadata" not in saved.read_bytes()
    assert item["mime"] == "image/png" and item["name"] == "selected.png"
    assert item["width"] == 12 and item["height"] == 8
    assert saved.parent.stat().st_mode & 0o777 == 0o700
    assert saved.stat().st_mode & 0o777 == 0o400
    assert item["sha256"] == hashlib.sha256(saved.read_bytes()).hexdigest()
    source.write_bytes(b"The originally selected file changed after preview")
    part = images.read_parts([item])[0]
    assert part["type"] == "input_image" and part["detail"] == "auto"
    assert base64.b64decode(part["image_url"].split(",", 1)[1]) == saved.read_bytes()
    assert set(item) == {"id", "name", "mime", "width", "height", "bytes", "sha256", "preview_url"}


def test_jpeg_exif_rotation_is_preserved_without_exif(tmp_path):
    source = make_image(tmp_path / "rotated.jpg", format="JPEG")
    tiff = b"II\x2a\0\x08\0\0\0\x01\0" + struct.pack("<HHIHHI", 0x0112, 3, 1, 6, 0, 0)
    exif = b"Exif\0\0" + tiff
    raw = source.read_bytes()
    source.write_bytes(raw[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + raw[2:])
    item = ImageAttachments(tmp_path / "images").import_file(str(source))
    assert (item["width"], item["height"]) == (8, 12)
    assert b"Exif" not in preview(item).read_bytes()


def test_static_gif_is_imported_but_animation_is_rejected(tmp_path):
    header = bytes.fromhex("47494638396101000100800000000000ffffff")
    frame = bytes.fromhex("21f90400000000002c0000000001000100000202440100")
    source = tmp_path / "fixture.gif"
    images = ImageAttachments(tmp_path / "images")
    source.write_bytes(header + frame + b";")
    assert images.import_file(str(source))["width"] == 1
    source.write_bytes(header + frame + frame + b";")
    with pytest.raises(KiraError, match="Animated"):
        images.import_file(str(source))


def test_apng_control_chunk_is_rejected_even_when_decoder_would_show_first_frame(tmp_path):
    source = make_image(tmp_path / "animated.png")
    raw = source.read_bytes()
    body = b"acTL" + struct.pack(">II", 2, 0)
    control = struct.pack(">I", 8) + body + struct.pack(">I", zlib.crc32(body))
    source.write_bytes(raw[:33] + control + raw[33:])
    with pytest.raises(KiraError, match="Animated"):
        ImageAttachments(tmp_path / "images").import_file(str(source))


@pytest.mark.parametrize("format_", ["PNG", "JPEG", "WEBP"])
def test_complete_inputs_import_and_missing_final_bytes_are_rejected(tmp_path, format_):
    source = make_image(tmp_path / "image", format=format_)
    images = ImageAttachments(tmp_path / "images")
    assert images.import_file(str(source))["width"] == 12
    source.write_bytes(source.read_bytes()[:-1])
    with pytest.raises(KiraError, match="incomplete or invalid"):
        images.import_file(str(source))


@pytest.mark.parametrize("kind", ["symlink", "parent_symlink", "fifo", "directory", "missing", "text"])
def test_import_rejects_nonregular_and_nonimage_inputs(tmp_path, kind):
    source = tmp_path / "selected"
    if kind == "symlink":
        source.symlink_to(make_image(tmp_path / "real.png"))
    elif kind == "parent_symlink":
        parent = tmp_path / "real"
        parent.mkdir()
        make_image(parent / "image.png")
        source.symlink_to(parent, target_is_directory=True)
        source = source / "image.png"
    elif kind == "fifo":
        os.mkfifo(source)
    elif kind == "directory":
        source.mkdir()
    elif kind == "text":
        source.write_text("Not an image")
    with pytest.raises(KiraError):
        ImageAttachments(tmp_path / "images").import_file(str(source))


@pytest.mark.parametrize("limit,value", [("MAX_SOURCE_BYTES", 20), ("MAX_PIXELS", 10),
                                       ("MAX_IMAGE_BYTES", 10)])
def test_import_limits_fail_instead_of_resizing_or_truncating(tmp_path, monkeypatch, limit, value):
    source = make_image(tmp_path / "image.png")
    monkeypatch.setattr(image_attachments, limit, value)
    with pytest.raises(KiraError):
        ImageAttachments(tmp_path / "images").import_file(str(source))
    assert not (tmp_path / "images").exists()


@pytest.mark.parametrize("kind", ["changed", "symlink", "public_file", "hardlink", "missing"])
def test_send_rechecks_the_preview_snapshot(tmp_path, kind):
    images = ImageAttachments(tmp_path / "images")
    item = images.import_file(str(make_image(tmp_path / "source.png")))
    path = preview(item)
    if kind == "changed":
        path.chmod(0o600)
        path.write_bytes(b"replacement")
    elif kind == "symlink":
        path.unlink()
        path.symlink_to(tmp_path / "source.png")
    elif kind == "public_file":
        path.chmod(0o644)
    elif kind == "hardlink":
        os.link(path, tmp_path / "another-link")
    else:
        path.unlink()
    with pytest.raises(KiraError):
        images.read_parts([item])


def test_private_cache_rejects_symlink_and_public_directory(tmp_path):
    source = make_image(tmp_path / "image.png")
    cache = tmp_path / "images"
    cache.mkdir(mode=0o755)
    images = ImageAttachments(cache)
    with pytest.raises(KiraError, match="private directory"):
        images.import_file(str(source))
    cache.rmdir()
    cache.symlink_to(tmp_path)
    with pytest.raises(KiraError):
        images.import_file(str(source))


def test_metadata_bounds_identity_and_aggregate(tmp_path):
    images = ImageAttachments(tmp_path / "images")
    source = make_image(tmp_path / "image.png")
    items = [images.import_file(str(source)) for _ in range(4)]
    validate_metadata(items)
    for invalid in ([items[0], items[0]], items + [items[0]], [{**items[0], "id": "../escape"}],
                    [{**items[0], "mime": "image/jpeg"}], [{**items[0], "width": True}],
                    [{**items[0], "sha256": "wrong"}]):
        with pytest.raises(KiraError):
            validate_metadata(invalid)
    with pytest.raises(KiraError, match="16 MiB"):
        validate_metadata([{**item, "bytes": 8 * 1024 * 1024} for item in items])


def test_original_modification_during_read_is_rejected(tmp_path, monkeypatch):
    source = make_image(tmp_path / "image.png")
    actual = os.read

    def changed(fd, size):
        result = actual(fd, size)
        if result:
            source.write_bytes(b"changed while read")
        return result

    monkeypatch.setattr(image_attachments.os, "read", changed)
    with pytest.raises(KiraError, match="changed while"):
        ImageAttachments(tmp_path / "images").import_file(str(source))


def test_a_colour_profile_is_converted_to_srgb_like_the_window_did(tmp_path):
    """A wide-gamut photo (Adobe RGB) is sent in sRGB, within a few levels of Qt's own conversion."""
    from PIL import Image

    source = QImage(64, 32, QImage.Format.Format_RGB32)
    for x in range(64):
        for y in range(32):
            source.setPixelColor(x, y, QColor(x * 4, 255 - y * 8, (x * y) % 256))
    source.setColorSpace(QColorSpace.NamedColorSpace.AdobeRgb)
    path = tmp_path / "adobe.png"
    assert source.save(str(path), "PNG")
    expected = source.convertedToColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    item = ImageAttachments(tmp_path / "images").import_file(str(path))
    with Image.open(preview(item)) as sent:
        assert "icc_profile" not in sent.info
        converted = sent.convert("RGB")
        worst = max(abs(a - b) for x in range(0, 64, 3) for y in range(0, 32, 3)
                    for a, b in zip(converted.getpixel((x, y)), expected.pixelColor(x, y).getRgb()[:3]))
    unconverted = max(abs(a - b) for x in range(0, 64, 3) for y in range(0, 32, 3)
                      for a, b in zip(source.pixelColor(x, y).getRgb()[:3], expected.pixelColor(x, y).getRgb()[:3]))
    assert worst <= 3 < unconverted


def test_a_camera_mpo_photo_is_a_still_jpeg(tmp_path):
    """Cameras write MPO (a JPEG with a second view): it is a photo, not an animation."""
    from PIL import Image

    first, second = Image.new("RGB", (40, 30), (200, 30, 30)), Image.new("RGB", (40, 30), (30, 30, 200))
    path = tmp_path / "camera.jpg"
    first.save(path, "MPO", save_all=True, append_images=[second])
    with Image.open(path) as opened:
        assert opened.format == "MPO" and getattr(opened, "n_frames", 1) == 2
    item = ImageAttachments(tmp_path / "images").import_file(str(path))
    assert (item["width"], item["height"]) == (40, 30) and item["mime"] == "image/png"
    with Image.open(preview(item)) as sent:
        red, _, blue = sent.convert("RGB").getpixel((20, 15))
    assert red > 150 and blue < 80  # the first view


# Pictures whose header promises more pixels than Kira reads whole: refused from the header.

def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def streamed_png(width: int, height: int, *, before_pixels: bytes = b"") -> bytes:
    """A transparent RGBA PNG written row by row: a few hundred KB for tens of millions of pixels."""
    compressor = zlib.compressobj(9)
    row = b"\0" * (1 + width * 4)
    pixels = b"".join(compressor.compress(row) for _ in range(height)) + compressor.flush()
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + before_pixels + _chunk(b"IDAT", pixels)
            + _chunk(b"IEND", b""))


def exif_chunk(orientation: int) -> bytes:
    return _chunk(b"eXIf", b"II\x2a\0\x08\0\0\0\x01\0" + struct.pack("<HHIHHI", 0x0112, 3, 1, orientation, 0, 0))


def test_a_png_bomb_is_refused_before_any_pixel_is_decoded(tmp_path, monkeypatch):
    from PIL import Image, ImageFile

    def no_decoding(self, *args, **kwargs):
        raise AssertionError("pixels decoded before the size was checked")

    monkeypatch.setattr(ImageFile.ImageFile, "load", no_decoding)
    monkeypatch.setattr(Image.Image, "load", no_decoding)
    images = ImageAttachments(tmp_path / "image-attachments")
    # 5800 x 5800 = 33.6 million pixels, also with an EXIF orientation before the pixels.
    for extra in (b"", exif_chunk(6)):
        raw = streamed_png(5800, 5800, before_pixels=extra)
        source = tmp_path / "bomb.png"
        source.write_bytes(raw)
        with pytest.raises(KiraError, match="32 million pixels"):
            images.import_file(str(source))
        # A picture that arrives from a model goes through the same reader.
        with pytest.raises(KiraError, match="32 million pixels"):
            images.import_bytes(raw, "generated.png")


def test_kira_leaves_pillows_own_limit_as_it_is(tmp_path, monkeypatch):
    from PIL import Image

    assert Image.MAX_IMAGE_PIXELS == int(1024 * 1024 * 1024 // 4 // 3)
    # Kira's limits decide, not Pillow's: a photo above Pillow's limit is still read.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)  # Pillow alone would refuse beyond 20
    item = ImageAttachments(tmp_path / "image-attachments").import_file(str(make_image(tmp_path / "a.jpg",
                                                                                       format="JPEG")))
    assert (item["width"], item["height"]) == (12, 8)


def test_a_png_is_sent_as_the_window_shows_it_without_turning_by_exif(tmp_path):
    from PySide6.QtGui import QImageReader

    source = tmp_path / "turned.png"
    source.write_bytes(streamed_png(64, 40, before_pixels=exif_chunk(6)))
    reader = QImageReader(str(source))
    reader.setAutoTransform(True)  # how the window reads a picture
    shown = reader.read()
    item = ImageAttachments(tmp_path / "image-attachments").import_file(str(source))
    assert (item["width"], item["height"]) == (shown.width(), shown.height()) == (64, 40)


def test_a_png_with_a_colour_profile_beyond_pillows_bound_is_read_without_it(tmp_path):
    profile = b"Kira\0\0" + zlib.compress(b"\0" * (2 * 1024 * 1024), 9)  # 2 MB once unpacked
    source = tmp_path / "large-profile.png"
    source.write_bytes(streamed_png(30, 20, before_pixels=_chunk(b"iCCP", profile)))
    item = ImageAttachments(tmp_path / "image-attachments").import_file(str(source))
    assert (item["width"], item["height"]) == (30, 20)


def test_a_gif_with_a_huge_screen_is_called_an_image(tmp_path):
    # A 1x1 GIF whose logical screen says 65535 x 65535.
    gif = (b"GIF89a" + struct.pack("<HH", 65535, 65535) + b"\x80\0\0" + b"\0\0\0\xff\xff\xff"
           + b",\0\0\0\0\x01\0\x01\0\0" + b"\x02\x02\x44\x01\0" + b";")
    source = tmp_path / "screen.gif"
    source.write_bytes(gif)
    with pytest.raises(KiraError) as refused:
        ImageAttachments(tmp_path / "image-attachments").import_file(str(source))
    assert image_attachments.WHOLE_PIXELS in str(refused.value) and "photo" not in str(refused.value)
