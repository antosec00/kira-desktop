"""Kira's icon: one picture, every size drawn the same way for Windows, Linux and the window."""

from __future__ import annotations

import runpy
import struct
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize
from PySide6.QtGui import QImage

from kira.ui import icon as kira_icon

ROOT = Path(__file__).resolve().parents[1]
PICTURE = ROOT / "src/kira/ui/assets" / kira_icon.ICON_FILE
WINDOWS_ICON = ROOT / "packaging/windows/kira.ico"
THEME = ROOT / "packaging/icons/hicolor"
PNG = b"\x89PNG\r\n\x1a\n"


def ico_frames(data: bytes) -> list[tuple[int, int, bytes]]:
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1)
    frames = []
    for index in range(count):
        width, height, _colors, _reserved, planes, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * index)
        assert (planes, bits) == (1, 32)
        frames.append((width or 256, height or 256, data[offset:offset + size]))
    return frames


def argb(image: QImage) -> bytes:
    converted = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return bytes(converted.constBits())[:converted.bytesPerLine() * converted.height()]


def test_the_icon_picture_is_square_with_transparent_rounded_corners():
    image = QImage(str(PICTURE))
    assert (image.width(), image.height()) == (512, 512) and image.hasAlphaChannel()
    for x, y in ((0, 0), (511, 0), (0, 511), (511, 511)):
        assert image.pixelColor(x, y).alpha() == 0
    assert image.pixelColor(256, 256).alpha() == 255


def test_the_windows_icon_has_fifteen_png_frames_from_16_to_256_pixels():
    frames = ico_frames(WINDOWS_ICON.read_bytes())
    assert kira_icon.ICO_SIZES == (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 128, 256)
    assert [width for width, _height, _data in frames] == list(kira_icon.ICO_SIZES)
    for width, height, data in frames:
        assert width == height and data.startswith(PNG)
        image = QImage.fromData(QByteArray(data))
        assert (image.width(), image.height()) == (width, height)


def test_the_windows_icon_is_rendered_from_the_picture_the_same_way_every_time(tmp_path):
    first = kira_icon.ico_bytes(kira_icon.load_icon(PICTURE))
    assert first == kira_icon.ico_bytes(kira_icon.load_icon(PICTURE))
    assert first == WINDOWS_ICON.read_bytes()
    # The build scripts write it with the same function.
    build_windows = runpy.run_path(str(ROOT / "scripts/build_windows.py"))
    assert build_windows["ICON_PNG"] == PICTURE
    build_windows["_write_ico_from_png"](PICTURE, tmp_path / "kira.ico")
    assert (tmp_path / "kira.ico").read_bytes() == first


def test_translucent_channels_round_half_up_without_changing_the_source():
    image = QImage(4, 1, QImage.Format.Format_ARGB32_Premultiplied)
    original = [0xFC002A00, 0xEE153100, 0x00000000, 0xFF123456]
    for x, pixel in enumerate(original):
        image.setPixel(x, 0, pixel)
    straight = kira_icon._straight_argb(image)
    assert straight.format() == QImage.Format.Format_ARGB32
    assert [straight.pixel(x, 0) for x in range(4)] == [0xFC002B00, 0xEE173500, 0x00000000, 0xFF123456]
    assert [image.pixel(x, 0) for x in range(4)] == original


def test_small_frames_are_sharpened_and_large_ones_are_only_scaled():
    picture = kira_icon.load_icon(PICTURE)
    for size in (16, 48, 96):
        assert argb(kira_icon.icon_frame(picture, size)) != argb(kira_icon.shrink(picture, size))
    for size in (128, 256):
        assert argb(kira_icon.icon_frame(picture, size)) == argb(kira_icon.shrink(picture, size))
    # The sharpening changes colours only: the outline (alpha) is the scaled one.
    sharp, plain = kira_icon.icon_frame(picture, 16), kira_icon.shrink(picture, 16)
    assert [sharp.pixelColor(x, y).alpha() for y in range(16) for x in range(16)] == [
        plain.pixelColor(x, y).alpha() for y in range(16) for x in range(16)]


def test_the_theme_icons_are_rendered_from_the_picture(tmp_path):
    written = kira_icon.write_theme_icons(PICTURE, tmp_path)
    assert [path.relative_to(tmp_path).as_posix() for path in written] == [
        f"{size}x{size}/apps/kira-desktop.png" for size in (16, 24, 32, 48, 64, 128, 256)]
    for path in written:
        committed = THEME / path.relative_to(tmp_path)
        assert committed.read_bytes() == path.read_bytes(), committed
        image = QImage(str(committed))
        assert image.width() == image.height() == int(path.parent.parent.name.split("x")[0])


def test_the_linux_packages_install_the_icon_in_the_hicolor_theme():
    build_deb = runpy.run_path(str(ROOT / "scripts/build_deb.py"))
    assert build_deb["ICON_THEME_SIZES"] == kira_icon.THEME_SIZES
    placements = build_deb["icon_placements"]()
    targets = {target: source for source, target in placements}
    assert len(targets) == len(placements)
    assert targets["usr/share/pixmaps/kira-desktop.png"] == "src/kira/ui/assets/kira-icon.png"
    for size in kira_icon.THEME_SIZES:
        source = targets[f"usr/share/icons/hicolor/{size}x{size}/apps/kira-desktop.png"]
        image = QImage(str(ROOT / source))
        assert image.width() == image.height() == size, source
    # Both targets use the same placements, and the installed-package check looks for them.
    resolute = (ROOT / "packaging/resolute/build.py").read_text()
    assert 'noble["place_application"](stage, edition, library, requirements)' in resolute
    assert "kira-mascot" not in resolute
    assert "*icon_placements()" in (ROOT / "scripts/build_deb.py").read_text()
    check = (ROOT / "scripts/check_deb.py").read_text()
    assert "/usr/share/icons/hicolor/{size}x{size}/apps/kira-desktop.png" in check
    assert "Icon=kira-desktop\n" in (ROOT / "packaging/kira-desktop.desktop").read_text()


def test_the_window_icon_comes_from_the_icon_picture(qapp):
    from kira.ui.app import _app_icon

    icon = _app_icon()
    picture = kira_icon.load_icon(PICTURE)
    sizes = {size.width() for size in icon.availableSizes()}
    assert {16, 24, 32, 48, 64, 128, 256} <= sizes
    for size in (16, 32, 256):
        shown = icon.pixmap(QSize(size, size)).toImage()
        assert argb(shown) == argb(kira_icon.icon_frame(picture, size)), size


def test_the_window_icon_cached_for_windows_has_a_new_name(qapp, tmp_path, monkeypatch):
    from kira.ui.app import _build_windows_ico

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    written = _build_windows_ico(PICTURE)
    assert written is not None and written.name == "kira-icon-hd.ico"
    assert written.is_relative_to(tmp_path)
    assert written.read_bytes() == WINDOWS_ICON.read_bytes()
