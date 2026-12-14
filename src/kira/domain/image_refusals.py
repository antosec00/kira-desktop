"""The service's refusals of an image import, readable without Qt.

The service (``kira.service.image_attachments``) raises these messages; the interfaces
explain each one in their language (``kira.ui.service_errors``). This copy keeps the
explanations free of Qt for Kira Terminal; a test keeps it equal to the service's.
"""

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

REFUSALS = ("NOT_AN_IMAGE", "HEIF_PHOTO", "ANIMATED", "EMPTY_FILE", "TOO_MANY_BYTES", "TOO_MANY_PIXELS",
            "WHOLE_PIXELS", "DAMAGED", "UNDECODABLE", "TOO_DETAILED", "CHANGED", "UNREADABLE")
