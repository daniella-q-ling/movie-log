"""
photos.py: profile photo uploads. All the Pillow (image) code lives here,
the same way SQL lives in db.py and TMDB calls live in tmdb.py.

What happens to an upload:
  1. Too big (over 5 MB)?                         -> refused
  2. Pillow opens it. Not really an image, or not
     JPEG / PNG / WebP / GIF?                     -> refused
  3. Huge width x height (a "decompression bomb":
     a tiny file that unpacks into a giant image)? -> refused
  4. Turned the right way up (phones store "rotate me" in hidden data),
     cropped to the square the person chose in the cropper (or the middle
     square if they didn't), shrunk to 256 x 256.
  5. Saved as a NEW WebP file with a random name. Because it's a brand
     new file, none of the original's hidden data (EXIF: camera, date,
     GPS location...) comes along.
"""

import os
import secrets
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

HERE = os.path.dirname(os.path.abspath(__file__))
# Not inside static/: photos are served by a route in app.py, which checks
# that the photo isn't hidden and its owner isn't banned
UPLOAD_DIR = os.path.join(HERE, "uploads", "avatars")

MAX_BYTES = 5 * 1024 * 1024                      # 5 MB
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
MAX_PIXELS = 40_000_000                          # e.g. 8000 x 5000
SIZE = 256                                       # saved as 256 x 256


class PhotoError(Exception):
    """An upload we can't use. The message is shown to the person."""


def read_crop(form):
    """
    The square chosen in the cropper, from the form's crop_x, crop_y and
    crop_size. They're fractions (0 to 1) of the photo's width and height,
    so they work whatever size the photo is. Returns (x, y, size) or None
    if they're missing or don't make sense (then the middle is used).
    """
    try:
        x, y, size = (float(form.get(k, "")) for k in ("crop_x", "crop_y", "crop_size"))
    except ValueError:
        return None
    # Tiny overshoots from rounding (like 1.0000000000000002) are fine: trim them
    if not (-0.001 <= x < 1 and -0.001 <= y < 1 and 0 < size <= 1.001):   # also rules out "nan"
        return None
    return (max(0.0, x), max(0.0, y), min(1.0, size))


def process_photo(data, crop=None):
    """
    Check the uploaded bytes and make the 256 x 256 square.
    crop = (x, y, size) from read_crop(), or None for the middle square.
    Returns the new image (a Pillow Image), or raises PhotoError.
    """
    if not data:
        raise PhotoError("Please choose a photo first.")
    if len(data) > MAX_BYTES:
        raise PhotoError("That photo is bigger than 5 MB. Please pick a smaller one.")

    try:
        image = Image.open(BytesIO(data))
        if image.format not in ALLOWED_FORMATS:
            raise PhotoError("Please use a JPEG, PNG, WebP or GIF photo.")
        width, height = image.size
        if width * height > MAX_PIXELS:
            raise PhotoError("That photo is too large (in width x height). Please pick a smaller one.")
        image.load()                       # actually read the pixels (catches broken files)

        image = ImageOps.exif_transpose(image)              # right way up
        image = image.convert("RGBA")                        # keeps see-through PNGs; GIFs -> first frame
        if crop:
            # Turn the fractions into pixels, and keep the square inside the photo
            width, height = image.size
            x = min(round(crop[0] * width), width - 1)
            y = min(round(crop[1] * height), height - 1)
            side = round(crop[2] * width)
            side = max(1, min(side, width - x, height - y))
            image = image.crop((x, y, x + side, y + side))
            image = image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
        else:
            image = ImageOps.fit(image, (SIZE, SIZE), Image.Resampling.LANCZOS)   # middle square
    except PhotoError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        # Also covers anything going wrong while turning or cropping it
        raise PhotoError("That file isn't a photo we can read. Please use a JPEG, PNG, WebP or GIF.")
    return image


def save_photo(data, crop=None):
    """
    process_photo(), then save it under a new random name.
    Returns the file name (e.g. "3f9c...e1.webp"), or raises PhotoError.
    """
    image = process_photo(data, crop)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    # A random name: nobody can guess other people's photo addresses, and the
    # original file name (which could say anything) is never used
    name = secrets.token_hex(16) + ".webp"
    image.save(os.path.join(UPLOAD_DIR, name), "WEBP", quality=85)
    return name


def delete_photo(name):
    """Remove a saved photo file (when it's replaced, removed or the account is deleted)."""
    if not name:
        return
    # basename: only ever delete inside UPLOAD_DIR, whatever the name says
    path = os.path.join(UPLOAD_DIR, os.path.basename(name))
    if os.path.exists(path):
        os.remove(path)
