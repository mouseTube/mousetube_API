"""The picture of a news. What is sent is never kept: only its pixels are, in a file written here,
so that no metadata (GPS position, camera) and nothing hidden in the file is published."""

import uuid
from io import BytesIO

from django.core.files.base import ContentFile
from PIL import Image, ImageOps
from rest_framework.exceptions import ValidationError

MAX_BYTES = 5 * 1024 * 1024
# checked before the pixels are read: a small file can hold a picture that fills the memory
MAX_PIXELS = 25_000_000
MAX_SIDE = 1600
FORMATS = ["JPEG", "PNG", "WEBP"]  # no SVG: it can hold scripts


def _refuse(why):
    raise ValidationError({"image": [why]})


def clean_picture(upload):
    """The uploaded picture written again as a WebP file with a random name."""
    if upload is None:
        _refuse("Choose an image.")
    if upload.size > MAX_BYTES:
        _refuse("The image is over 5 MB.")
    try:
        with Image.open(upload, formats=FORMATS) as sent:
            if sent.width * sent.height > MAX_PIXELS:
                _refuse("The image has more than 25 million pixels.")
            # turned as the camera says, before this information is dropped
            picture = ImageOps.exif_transpose(sent)
            mode = "RGBA" if picture.has_transparency_data else "RGB"
            picture = picture.convert(mode)
        picture.thumbnail((MAX_SIDE, MAX_SIDE))
        picture.info = {}
        out = BytesIO()
        picture.save(out, "WEBP", quality=85)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        _refuse("Send a JPEG, PNG or WebP image.")
    # random: the address of the image of a draft cannot be guessed
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.webp")
