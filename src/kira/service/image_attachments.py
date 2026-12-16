"""Explicit, bounded local image imports; only immutable PNG bytes reach providers.

Pictures are decoded and encoded with Pillow, in the window and in Kira Terminal alike:
the service never needs Qt for them.

Importing prepares a private preview and does not perform any network operation.
The service owns attachment metadata and durable run links; this module never
stores data URLs or source paths in SQLite, events, or sidecar files.
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import stat
import struct
import warnings
import zlib
from pathlib import Path
from uuid import UUID, uuid4

from PIL import GifImagePlugin, Image, ImageCms, ImageOps, JpegImagePlugin, PngImagePlugin, WebPImagePlugin

from kira.domain.contracts import Json, KiraError

MAX_IMAGES = 4
MAX_SOURCE_BYTES = 32 * 1024 * 1024
#: The most pixels Kira decodes whole, and the most a saved image has.
MAX_PIXELS = 32_000_000
#: A larger JPEG photo (the 48 to 200 MP modes of phones) is decoded already reduced by its
#: decoder, never held whole; above this bound it is refused all the same.
MAX_PHOTO_PIXELS = 250_000_000
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_MESSAGE_BYTES = 16 * 1024 * 1024
#: The smallest byte target an import may ask for, to leave room for the message's other images.
MIN_IMAGE_BYTES = 512 * 1024
#: What every image that can still join a message keeps for itself: with the 16 MiB of a
#: message, the photos of one message weigh at most 8, 4, 2 and 2 MiB in turn.
IMAGE_RESERVE_BYTES = 2 * 1024 * 1024
#: Longest sides tried in turn when a photo does not fit its byte target at its own size.
FIT_SIDES = (4096, 3072, 2560, 2048, 1536, 1024, 768, 512)
#: Below this many pixels a picture is encoded at once; above, a few tiles estimate it first.
ESTIMATE_PIXELS = 2_000_000
SUPPORTED_FORMATS = frozenset({b"png", b"jpeg", b"webp", b"gif"})
FORMAT_NAMES = {"PNG": b"png", "JPEG": b"jpeg", "MPO": b"jpeg", "WEBP": b"webp", "GIF": b"gif"}
ORIENTATION_TAG = 0x0112
#: Brands of the HEIF container (HEIC photos of iPhones), which Kira cannot read here.
HEIF_BRANDS = frozenset({b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"hevm", b"hevs",
                         b"mif1", b"msf1"})

# Refusals of an import, stable so that the interface can explain each one in its language.
NOT_AN_IMAGE = "Attach a PNG, JPEG, WebP, or non-animated GIF image"
HEIF_PHOTO = "HEIC and HEIF photos cannot be read; export the photo as JPEG"
ANIMATED = "Animated images are not supported; choose a single still image"
EMPTY_FILE = "The image file is empty"
TOO_MANY_BYTES = "The image file exceeds its byte limit"
TOO_MANY_PIXELS = "The photo exceeds 250 million pixels"
WHOLE_PIXELS = "A PNG, WebP or GIF image can have at most 32 million pixels; save it as JPEG"
DAMAGED = "The image container is incomplete or invalid; attach the complete image"
UNDECODABLE = "The image could not be decoded; attach a complete supported image"
TOO_DETAILED = "The image cannot be reduced within its byte limit"
CHANGED = "The image changed while being read; attach it again"
UNREADABLE = "The image cannot be opened or saved as a private regular file"

_SRGB = ImageCms.createProfile("sRGB")
#: Pillow's reader of each format, called directly: it reads the header and no pixel. Not
#: ``Image.open``, whose own limit (Image.MAX_IMAGE_PIXELS, left as Pillow sets it for the
#: whole process) would refuse the large JPEG photos Kira reads already reduced; Kira's own,
#: lower limits are checked right after, before anything is decoded.
_OPENERS = {
    b"png": PngImagePlugin.PngImageFile,
    b"jpeg": JpegImagePlugin.jpeg_factory,
    b"webp": WebPImagePlugin.WebPImageFile,
    b"gif": GifImagePlugin.GifImageFile,
}
#: PNG chunks Kira never passes on; dropped to read a picture whose metadata Pillow refuses
#: (a colour profile or a text over its 1 MB bound), as Qt read it.
_PNG_METADATA = frozenset({b"iCCP", b"zTXt", b"iTXt", b"tEXt"})


def _error(message: str) -> KiraError:
    return KiraError("INVALID_ATTACHMENT", message)


def _directory(path: Path) -> int:
    """Open a directory by components, refusing symlinks including ancestors."""
    if not path.is_absolute() or ".." in path.parts:
        raise _error("The image path must be absolute and contain no parent traversal")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _bytes(fd: int, limit: int, *, private: bool = False) -> bytes:
    before = os.fstat(fd)
    if not stat.S_ISREG(before.st_mode):
        raise _error("Only regular local image files are supported")
    if private and (before.st_uid != os.getuid() or before.st_mode & 0o077
                    or before.st_nlink != 1):
        raise _error("The saved image is not a private owned file")
    if before.st_size <= 0:
        raise _error(EMPTY_FILE)
    if before.st_size > limit:
        raise _error(TOO_MANY_BYTES)
    chunks = bytearray()
    while len(chunks) <= limit:
        chunk = os.read(fd, min(1024 * 1024, limit + 1 - len(chunks)))
        if not chunk:
            break
        chunks.extend(chunk)
    after = os.fstat(fd)
    fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(before, key) != getattr(after, key) for key in fields):
        raise _error(CHANGED)
    if len(chunks) != before.st_size or len(chunks) > limit:
        raise _error("The image is incomplete or exceeds its byte limit")
    return bytes(chunks)


def _check_container(raw: bytes, format_: bytes) -> None:
    """Reject incomplete files even when an image plugin tolerates missing tails."""
    if format_ == b"png":
        position = 8
        first = True
        while position + 12 <= len(raw):
            length = int.from_bytes(raw[position:position + 4], "big")
            end = position + length + 12
            kind = raw[position + 4:position + 8]
            if end > len(raw) or first and (kind != b"IHDR" or length != 13) \
                    or zlib.crc32(raw[position + 4:end - 4]) != int.from_bytes(raw[end - 4:end], "big"):
                break
            # Some readers expose APNG's first frame without reporting animation.
            if kind == b"acTL":
                raise _error(ANIMATED)
            if kind == b"IEND":
                if length == 0 and end == len(raw):
                    return
                break
            first = False
            position = end
    elif format_ == b"jpeg" and raw.endswith(b"\xff\xd9"):
        return
    elif format_ == b"gif" and raw.endswith(b";"):
        return
    elif format_ == b"webp" and len(raw) >= 12 and int.from_bytes(raw[4:8], "little") + 8 == len(raw):
        return
    raise _error(DAMAGED)


def _heif(raw: bytes) -> bool:
    """An ISO media file whose brands are those of HEIF photos (not AVIF)."""
    if len(raw) < 16 or raw[4:8] != b"ftyp":
        return False
    end = min(len(raw), int.from_bytes(raw[:4], "big"), 256)
    brands = {raw[8:12], *(raw[at:at + 4] for at in range(16, end - 3, 4))}
    return bool(brands & HEIF_BRANDS) and b"avif" not in brands and b"avis" not in brands


def _format(raw: bytes) -> bytes:
    """The format the first bytes name (b"" for any other), before any decoder reads the file."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return b"png"
    if raw.startswith(b"\xff\xd8\xff"):
        return b"jpeg"
    if raw[:6] in {b"GIF87a", b"GIF89a"}:
        return b"gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return b"webp"
    return b""


def _orientation(image: Image.Image, format_: bytes) -> int:
    """The EXIF orientation of a JPEG photo (1: as stored); other formats are shown as stored.

    Kira Desktop's window shows a picture as Qt reads it: Qt turns a JPEG by its EXIF
    orientation and leaves PNG, WebP and GIF as stored, so the model gets the same picture.
    A JPEG's EXIF comes with its header (APP1): reading it decodes no pixel.
    """
    if format_ != b"jpeg" or not image.info.get("exif"):
        return 1
    try:
        value = image.getexif().get(ORIENTATION_TAG, 1)
    except (OSError, ValueError, SyntaxError, struct.error, TypeError):
        return 1
    return value if type(value) is int and 1 <= value <= 8 else 1


def _eight_bits(image: Image.Image) -> Image.Image:
    """16-bit grey (PNG) as 8-bit grey: the levels scaled, never clipped to white."""
    if image.mode not in {"I", "I;16", "I;16B", "I;16L", "I;16N"}:
        return image
    alpha = image.convert("RGBA").getchannel("A") if "transparency" in image.info else None
    grey = image.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    if alpha is not None:
        grey = grey.convert("LA")
        grey.putalpha(alpha)
    if "icc_profile" in image.info:
        grey.info["icc_profile"] = image.info["icc_profile"]
    return grey


def _to_srgb(image: Image.Image) -> Image.Image:
    """The pixels in sRGB, RGB or RGBA: an embedded colour profile is applied, as Qt applied it.

    A profile that cannot be read, or that does not fit the pixels, is left out: the pixels
    are then taken as sRGB, like a picture that carries no profile.
    """
    image = _eight_bits(image)
    profile = image.info.get("icc_profile")
    alpha: Image.Image | None = None
    if image.mode in {"RGBA", "LA", "PA"}:
        alpha = image.getchannel("A")
    elif "transparency" in image.info:
        alpha = image.convert("RGBA").getchannel("A")
    converted: Image.Image | None = None
    if isinstance(profile, bytes) and profile:
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            space = str(source.profile.xcolor_space).strip()
            grey = image.mode in {"1", "L", "LA"}
            mode = {"RGB": "RGB", "GRAY": "L", "CMYK": "CMYK"}.get(space)
            fits = (mode == "CMYK" and image.mode == "CMYK" or mode == "L" and grey
                    or mode == "RGB" and image.mode != "CMYK")
            if mode is not None and fits:
                pixels = image if image.mode == mode else image.convert(mode)
                converted = ImageCms.profileToProfile(pixels, source, _SRGB, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
            converted = None
    if converted is None:
        converted = image.convert("RGB")
    if alpha is not None:
        converted = converted.convert("RGBA")
        converted.putalpha(alpha)
    return converted


def _without_png_metadata(raw: bytes) -> bytes:
    """The PNG without its colour profile and text chunks (the container is already checked)."""
    parts, position = [raw[:8]], 8
    while position + 12 <= len(raw):
        length = int.from_bytes(raw[position:position + 4], "big")
        end = position + length + 12
        if raw[position + 4:position + 8] not in _PNG_METADATA:
            parts.append(raw[position:end])
        position = end
    return b"".join(parts)


def _open(raw: bytes, format_: bytes) -> Image.Image:
    """Pillow's image of ``raw`` with its header read and no pixel decoded."""
    attempts = [raw]
    if format_ == b"png":
        attempts.append(_without_png_metadata(raw))
    for attempt, data in enumerate(attempts):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                image = _OPENERS[format_](io.BytesIO(data))
        except Image.DecompressionBombError as exc:
            # A frame beyond Pillow's own limit (GIF): an image, not a photo.
            raise _error(WHOLE_PIXELS) from exc
        except ValueError as exc:
            # A colour profile or text beyond Pillow's bound: read again without them.
            if attempt + 1 < len(attempts):
                continue
            raise _error(UNDECODABLE) from exc
        except (OSError, SyntaxError, IndexError, struct.error, EOFError, TypeError, KeyError) as exc:
            raise _error(UNDECODABLE) from exc
        if FORMAT_NAMES.get(str(image.format or "")) != format_:
            image.close()
            raise _error(UNDECODABLE)
        return image
    raise _error(UNDECODABLE)


def _read(raw: bytes, *, photo: bool = False) -> tuple[Image.Image, int, int]:
    """Decode one complete still image into sRGB pixels, refusing anything else.

    Returns the pixels and the size of the image as it is seen (orientation applied). With
    ``photo`` a JPEG beyond MAX_PIXELS is decoded already reduced by a power of two, so the
    pixels are smaller than that size; without it, such an image is refused.
    """
    format_ = _format(raw)
    if format_ not in SUPPORTED_FORMATS:
        raise _error(HEIF_PHOTO if _heif(raw) else NOT_AN_IMAGE)
    _check_container(raw, format_)
    image = _open(raw, format_)
    try:
        # Kira's limits, from the header alone: no pixel has been decoded yet. A quarter turn
        # does not change how many pixels there are.
        stored_width, stored_height = image.size
        if stored_width <= 0 or stored_height <= 0:
            raise _error(UNDECODABLE)
        if stored_width * stored_height > MAX_PIXELS:
            if not photo:
                raise _error("The image has invalid dimensions or exceeds 32 million pixels")
            if format_ != b"jpeg":
                raise _error(WHOLE_PIXELS)
            if stored_width * stored_height > MAX_PHOTO_PIXELS:
                raise _error(TOO_MANY_PIXELS)
            # The JPEG decoder scales by 1/2, 1/4 or 1/8 while it reads: no full-size buffer.
            step = next(step for step in (2, 4, 8)
                        if -(-stored_width // step) * -(-stored_height // step) <= MAX_PIXELS)
            image.draft(image.mode, (-(-stored_width // step), -(-stored_height // step)))
        # Only the formats that animate have frames; a JPEG's extra pictures (MPF) are not frames.
        if format_ != b"jpeg" and getattr(image, "is_animated", False):
            raise _error(ANIMATED)
        # The size as seen: a quarter turn of the EXIF orientation swaps the sides.
        orientation = _orientation(image, format_)
        turned = orientation in {5, 6, 7, 8}
        width, height = (stored_height, stored_width) if turned else (stored_width, stored_height)
        try:
            image.load()
            if image.width <= 0 or image.height <= 0 or image.width * image.height > MAX_PIXELS:
                raise _error("The decoded image exceeds the pixel limit")
            upright = ImageOps.exif_transpose(image) if orientation != 1 else image
            decoded = _to_srgb(upright)
        except KiraError:
            raise
        except (OSError, ValueError, SyntaxError, struct.error, EOFError, TypeError, MemoryError,
                Image.DecompressionBombError) as exc:
            raise _error(UNDECODABLE) from exc
    finally:
        image.close()
    if width != height and (width > height) != (decoded.width > decoded.height):
        width, height = height, width  # a reader that reported the size before turning it
    return decoded, max(width, decoded.width), max(height, decoded.height)


def _decode(raw: bytes) -> Image.Image:
    """Decode one complete still image, of at most MAX_PIXELS, into sRGB pixels."""
    return _read(raw)[0]


def _fit_box(width: int, height: int, side: int) -> tuple[int, int]:
    """The size within a ``side`` square with the same proportions (Qt's KeepAspectRatio)."""
    if width <= height:
        return max(1, side * width // height), side
    return side, max(1, side * height // width)


def _scaled(decoded: Image.Image, max_side: int) -> Image.Image:
    """The pixels with their longest side at most ``max_side`` (0: as they are)."""
    if max_side <= 0 or max(decoded.width, decoded.height) <= max_side:
        return decoded
    try:
        scaled = decoded.resize(_fit_box(decoded.width, decoded.height, max_side),
                                Image.Resampling.LANCZOS, reducing_gap=3.0)
    except (MemoryError, ValueError, OSError) as exc:
        raise _error("The image could not be resized within local memory limits") from exc
    if scaled.width <= 0 or scaled.height <= 0:
        raise _error("The image could not be resized within local memory limits")
    return scaled


def _png(decoded: Image.Image, max_side: int = 0) -> tuple[bytes, int, int]:
    """Encode decoded pixels as a metadata-free PNG, optionally bounding the longest side."""
    decoded = _scaled(decoded, max_side)
    width, height = decoded.width, decoded.height
    # A new image copies sRGB pixels, not text chunks, EXIF, ICC profiles or comments.
    # The orientation was applied while decoding, so the picture is already upright.
    # A picture without transparency is saved as RGB: a quarter fewer bytes to compress, so a
    # photo fits its byte target at the same size as before.
    try:
        opaque = decoded.mode != "RGBA" or decoded.getchannel("A").getextrema() == (255, 255)
        mode = "RGB" if opaque else "RGBA"
        pixels = decoded if decoded.mode == mode else decoded.convert(mode)
        normalized = Image.frombytes(mode, (width, height), pixels.tobytes())
        output = io.BytesIO()
        normalized.save(output, "PNG")
    except (MemoryError, ValueError, OSError) as exc:
        raise _error("The image could not be saved as a private PNG") from exc
    return output.getvalue(), width, height


def _estimate(picture: Image.Image) -> float:
    """The bytes of the PNG, estimated from five tiles; 0 for a small picture, encoded at once.

    The tiles are encoded at the picture's own size: they come within about 15% of the
    whole, a little above it, in a tenth of the time.
    """
    width, height = picture.width, picture.height
    if width * height <= ESTIMATE_PIXELS:
        return 0.0
    side = min(384, width, height)
    total = pixels = 0
    for x, y in ((0.5, 0.5), (0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
        left = min(max(0, round(width * x) - side // 2), width - side)
        top = min(max(0, round(height * y) - side // 2), height - side)
        data, tile_width, tile_height = _png(picture.crop((left, top, left + side, top + side)))
        total += len(data)
        pixels += tile_width * tile_height
    return total / pixels * width * height


def _fit(decoded: Image.Image, limit: int) -> tuple[bytes, int, int]:
    """The PNG at the largest size within ``limit`` bytes: the picture's own, else FIT_SIDES in turn.

    Encoding a photo of 12 MP takes seconds, so a size is encoded only when its estimate
    fits; the smallest size is always tried before giving up.
    """
    longest = max(decoded.width, decoded.height)
    sides = [0, *(side for side in FIT_SIDES if side < longest)]
    for side in sides:
        picture = _scaled(decoded, side)
        if side != sides[-1] and _estimate(picture) > limit * 1.05:
            continue
        data, width, height = _png(picture)
        if len(data) <= limit:
            return data, width, height
    raise _error(TOO_DETAILED)


def _normalize(raw: bytes, limit: int = MAX_IMAGE_BYTES) -> tuple[bytes, int, int, int, int]:
    """The PNG to save, reduced only as much as ``limit`` requires, and the size of the original."""
    decoded, width, height = _read(raw, photo=True)
    data, saved_width, saved_height = _fit(decoded, limit)
    return data, saved_width, saved_height, width, height


def byte_target(sizes: list[int]) -> int:
    """What the next image of a message may weigh, given the bytes of those already in it.

    An import reduces a photo only as much as this requires; every image that can still
    join the message keeps IMAGE_RESERVE_BYTES, so four photos always go in one message.
    0: no room left.
    """
    after = max(0, MAX_IMAGES - len(sizes) - 1)
    target = min(MAX_IMAGE_BYTES, MAX_MESSAGE_BYTES - sum(sizes) - after * IMAGE_RESERVE_BYTES)
    return target if target >= MIN_IMAGE_BYTES else 0


def validate_metadata(attachments: list[Json]) -> None:
    """Validate the service-owned metadata for one user message."""
    if not isinstance(attachments, list) or len(attachments) > MAX_IMAGES:
        raise _error("A message can contain at most four images")
    seen: set[str] = set()
    total = 0
    for item in attachments:
        if not isinstance(item, dict):
            raise _error("Invalid image attachment metadata")
        identity, digest = item.get("id"), item.get("sha256")
        try:
            valid_id = isinstance(identity, str) and str(UUID(identity)) == identity
        except ValueError:
            valid_id = False
        if not valid_id or not isinstance(identity, str) or identity in seen:
            raise _error("Image attachment identifiers must be unique UUIDs")
        if item.get("mime") != "image/png" or not isinstance(digest, str) \
                or len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise _error("Invalid saved image type or fingerprint")
        width, height, size = item.get("width"), item.get("height"), item.get("bytes")
        if type(width) is not int or type(height) is not int or min(width, height) <= 0 \
                or width * height > MAX_PIXELS or type(size) is not int \
                or not 0 < size <= MAX_IMAGE_BYTES:
            raise _error("Invalid saved image dimensions or byte size")
        # A photo Kira reduced to fit carries the size of the original; older images do not.
        if "original_width" in item or "original_height" in item:
            original_width, original_height = item.get("original_width"), item.get("original_height")
            if type(original_width) is not int or type(original_height) is not int \
                    or original_width < width or original_height < height \
                    or original_width * original_height <= width * height \
                    or original_width * original_height > MAX_PHOTO_PIXELS:
                raise _error("Invalid original dimensions of a reduced image")
        seen.add(identity)
        total += size
    if total > MAX_MESSAGE_BYTES:
        raise _error("The images in one message exceed 16 MiB")


class ImageAttachments:
    def __init__(self, root: Path):
        self.root = root

    def _cache(self) -> int:
        parent_fd = _directory(self.root.parent)
        try:
            try:
                os.mkdir(self.root.name, mode=0o700, dir_fd=parent_fd)
            except FileExistsError:
                pass
            fd = os.open(self.root.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                         | os.O_CLOEXEC, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            os.close(fd)
            raise _error("The image cache must be a private directory owned by this user")
        return fd

    def import_file(self, path: str, max_bytes: int | None = None) -> Json:
        """Save a private PNG of a local image, reduced only as much as ``max_bytes`` requires.

        The file itself is never changed. A reduced copy records the original's size.
        """
        if max_bytes is None:
            max_bytes = MAX_IMAGE_BYTES
        elif type(max_bytes) is not int or not MIN_IMAGE_BYTES <= max_bytes <= MAX_IMAGE_BYTES:
            raise KiraError("INVALID_ARGUMENT", "max_bytes is outside the bounds of one image")
        if not isinstance(path, str) or not path or len(path) > 4096 or "\0" in path:
            raise _error("Select a valid local image path")
        source = Path(path)
        if not source.is_absolute() or not source.name or ".." in source.parts:
            raise _error("Select an absolute local image path without parent traversal")
        try:
            parent_fd = _directory(source.parent)
            try:
                fd = os.open(source.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
                             | os.O_NONBLOCK, dir_fd=parent_fd)
            finally:
                os.close(parent_fd)
            try:
                data, width, height, original_width, original_height = _normalize(
                    _bytes(fd, MAX_SOURCE_BYTES), max_bytes)
            finally:
                os.close(fd)
            item = self._store(data, width, height, source.name)
            if (original_width, original_height) != (width, height):
                item.update(original_width=original_width, original_height=original_height)
            return item
        except OSError as exc:
            raise _error(UNREADABLE) from exc

    def import_bytes(self, raw: bytes, name: str, *, max_sides: tuple[int, ...] = (0,)) -> Json:
        """Save a private normalized copy of image bytes already held in memory.

        ``max_sides`` lists longest-side bounds to try in order (0 keeps the original size);
        the first copy within the per-image byte limit is kept.
        """
        if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_SOURCE_BYTES:
            raise _error("The image is empty or exceeds its byte limit")
        decoded = _decode(raw)
        for side in max_sides:
            data, width, height = _png(decoded, side)
            if len(data) <= MAX_IMAGE_BYTES:
                break
        else:
            raise _error("The prepared PNG exceeds 8 MiB; choose a smaller image")
        try:
            return self._store(data, width, height, Path(name).name or "image.png")
        except OSError as exc:
            raise _error("The image cannot be saved as a private regular file") from exc

    def store_image(self, image: Image.Image | tuple[bytes, int, int], name: str) -> Json:
        """Save a picture Kira drew here (a selection, a highlighted copy, a canvas) as a private PNG.

        ``image`` may also be the picture already encoded by ``_png``, to measure it first.
        """
        data, width, height = image if isinstance(image, tuple) else _png(image)
        if len(data) > MAX_IMAGE_BYTES:
            raise _error("The prepared PNG exceeds 8 MiB; choose a smaller image")
        try:
            return self._store(data, width, height, Path(name).name or "image.png")
        except OSError as exc:
            raise _error("The image cannot be saved as a private regular file") from exc

    def _store(self, data: bytes, width: int, height: int, display_name: str) -> Json:
        """Write the normalized PNG to the private cache and describe it."""
        identity = str(uuid4())
        name = identity + ".png"
        cache_fd = self._cache()
        try:
            output_fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                | os.O_CLOEXEC, 0o400, dir_fd=cache_fd)
            try:
                view = memoryview(data)
                while view:
                    count = os.write(output_fd, view)
                    if count <= 0:
                        raise OSError("Incomplete image cache write")
                    view = view[count:]
                os.fsync(output_fd)
            except BaseException:
                os.unlink(name, dir_fd=cache_fd)
                raise
            finally:
                os.close(output_fd)
            os.fsync(cache_fd)
        finally:
            os.close(cache_fd)
        return {"id": identity, "name": display_name[:255], "mime": "image/png",
                "width": width, "height": height, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "preview_url": (self.root / name).as_uri()}

    def read_png(self, item: Json) -> bytes:
        """The verified bytes of one saved PNG: private, owned, and unchanged since it was saved."""
        validate_metadata([item])
        try:
            cache_fd = self._cache()
            try:
                fd = os.open(item["id"] + ".png", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
                             | os.O_NONBLOCK, dir_fd=cache_fd)
                try:
                    data = _bytes(fd, MAX_IMAGE_BYTES, private=True)
                finally:
                    os.close(fd)
            finally:
                os.close(cache_fd)
        except OSError as exc:
            raise _error("A saved image is missing or no longer a private regular file") from exc
        if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise _error("The saved preview changed or is incomplete; attach it again")
        return data

    def read_parts(self, attachments: list[Json]) -> list[Json]:
        """Resolve verified local snapshots immediately before a provider request."""
        validate_metadata(attachments)
        return [{"type": "input_image", "image_url": "data:image/png;base64,"
                 + base64.b64encode(self.read_png(item)).decode("ascii"), "detail": "auto"}
                for item in attachments]
