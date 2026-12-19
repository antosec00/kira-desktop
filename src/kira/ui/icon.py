"""Kira's application icon at every size, drawn from one square picture.

The picture is ``assets/kira-icon.png`` (512x512, transparent rounded corners).
Each size halves the picture as many times as it can, so that every pixel is
an average of the ones above it, and scales smoothly only in the last step;
the small sizes then get a light unsharp mask, which brings back the outline
that the averaging softens. The same picture gives the same bytes every time.

The module depends only on Qt's image classes and the standard library, so
the build scripts can load it from its file without importing the application.
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

ICON_FILE = "kira-icon.png"
# The sizes Windows draws an icon at, from 100 % to 200 % display scaling.
ICO_SIZES = (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 128, 256)
# The sizes of the hicolor icon theme installed with the Linux packages.
THEME_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
# Strength of the unsharp mask by size; none above 96 pixels.
_SHARPEN = {16: 0.35, 20: 0.32, 24: 0.3, 30: 0.27, 32: 0.25, 36: 0.24, 40: 0.22, 48: 0.2,
            60: 0.14, 64: 0.12, 72: 0.1, 80: 0.08, 96: 0.05}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def shrink(image: QImage, size: int) -> QImage:
    """The square picture at ``size`` pixels: halved while it can be, then one smooth step."""
    current = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    while current.width() >= 2 * size and current.height() >= 2 * size:
        current = current.scaled(current.width() // 2, current.height() // 2,
                                 Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
    if current.width() == size and current.height() == size:
        return current
    return current.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)


def _straight_argb(image: QImage) -> QImage:
    """Undo premultiplication with integer half-up rounding, independent of CPU SIMD.

    Qt can round the same translucent colour either way at an exact half.
    Doing this before sharpening also keeps neighbouring pixels reproducible.
    """
    if image.format() != QImage.Format.Format_ARGB32_Premultiplied:
        return image.convertToFormat(QImage.Format.Format_ARGB32)
    result = image.copy()
    with memoryview(result.bits()).cast("I") as pixels:
        for i, pixel in enumerate(pixels):
            alpha = pixel >> 24
            if 0 < alpha < 255:
                half = alpha // 2
                red = (((pixel >> 16) & 255) * 255 + half) // alpha
                green = (((pixel >> 8) & 255) * 255 + half) // alpha
                blue = ((pixel & 255) * 255 + half) // alpha
                pixels[i] = (alpha << 24) | (red << 16) | (green << 8) | blue
    if not result.reinterpretAsFormat(QImage.Format.Format_ARGB32):
        raise RuntimeError("Could not set the icon colour format")
    return result


def sharpen(image: QImage, amount: float) -> QImage:
    """A light 3x3 unsharp mask on the colours of the visible pixels; alpha is kept.

    Each visible pixel moves away from the mean of its visible neighbours by
    ``amount`` times the difference. Transparent pixels are left as they are
    and do not count as neighbours, so the edge does not get a dark fringe.
    """
    if amount <= 0:
        return image
    source = _straight_argb(image)
    width, height, stride = source.width(), source.height(), source.bytesPerLine()
    data = bytes(source.constBits())[:stride * height]
    result = bytearray(data)
    # Format_ARGB32 is one 32-bit word per pixel: B, G, R, A in memory on
    # little-endian machines; the colour offsets below follow the byte order.
    little = struct.pack("=I", 1)[0] == 1
    alpha_at, colour_at = (3, (0, 1, 2)) if little else (0, (3, 2, 1))
    for y in range(height):
        row = y * stride
        for x in range(width):
            here = row + 4 * x
            if data[here + alpha_at] == 0:
                continue
            totals = [0, 0, 0]
            count = 0
            for ny in (y - 1, y, y + 1):
                if ny < 0 or ny >= height:
                    continue
                for nx in (x - 1, x, x + 1):
                    if nx < 0 or nx >= width or (nx == x and ny == y):
                        continue
                    there = ny * stride + 4 * nx
                    if data[there + alpha_at] == 0:
                        continue
                    for channel, offset in enumerate(colour_at):
                        totals[channel] += data[there + offset]
                    count += 1
            if not count:
                continue
            for channel, offset in enumerate(colour_at):
                value = data[here + offset]
                value = int(value + amount * (value - totals[channel] / count))
                result[here + offset] = max(0, min(255, value))
    sharpened = QImage(bytes(result), width, height, stride, QImage.Format.Format_ARGB32).copy()
    # A new image takes the screen's resolution, which the PNG would record:
    # keep the picture's, so the bytes do not depend on the display.
    sharpened.setDotsPerMeterX(source.dotsPerMeterX())
    sharpened.setDotsPerMeterY(source.dotsPerMeterY())
    return sharpened


def icon_frame(image: QImage, size: int) -> QImage:
    """The icon at ``size`` pixels, ready to show or to save."""
    return sharpen(shrink(image, size), _SHARPEN.get(size, 0.0))


def png_bytes(image: QImage) -> bytes:
    if image.format() == QImage.Format.Format_ARGB32_Premultiplied:
        image = _straight_argb(image)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    # The format is a str at run time; the type stubs only list bytes.
    saved = image.save(buffer, "PNG")  # type: ignore[call-overload]
    buffer.close()
    if not saved:
        raise RuntimeError("Could not encode the icon as PNG")
    return bytes(data.data())


def ico_bytes(image: QImage, sizes: tuple[int, ...] = ICO_SIZES) -> bytes:
    """A Windows .ico container with one PNG frame per size, smallest first."""
    frames = [(size, png_bytes(icon_frame(image, size))) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    payload = bytearray()
    for size, data in frames:
        dimension = 0 if size >= 256 else size  # 0 stands for 256 pixels
        entries += struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)
    return header + bytes(entries) + bytes(payload)


def load_icon(png_path: Path) -> QImage:
    """Read the square icon picture; refuse anything else."""
    if not png_path.read_bytes().startswith(_PNG_SIGNATURE):
        raise ValueError(f"Not a PNG file: {png_path}")
    image = QImage(str(png_path))
    if image.isNull() or image.width() != image.height():
        raise ValueError(f"Not a square picture: {png_path}")
    return image


def write_ico(png_path: Path, ico_path: Path) -> None:
    """Write Kira's Windows icon with every size of ``ICO_SIZES``."""
    data = ico_bytes(load_icon(png_path))
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    ico_path.write_bytes(data)


def write_theme_icons(png_path: Path, folder: Path, name: str = "kira-desktop") -> list[Path]:
    """Write ``<folder>/<N>x<N>/apps/<name>.png`` for the theme sizes below the picture's own.

    The largest size of the theme is the picture itself and is not written.
    """
    image = load_icon(png_path)
    written = []
    for size in THEME_SIZES:
        if size >= image.width():
            continue
        target = folder / f"{size}x{size}" / "apps" / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png_bytes(icon_frame(image, size)))
        written.append(target)
    return written
