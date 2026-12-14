"""
photos.py: photo uploads (profile photos and post photos). All the Pillow
(image) code lives here, the same way SQL lives in db.py and TMDB calls
live in tmdb.py.

What happens to an upload:
  1. Too big (over 5 MB)?                         -> refused
  2. Pillow opens it. Not really an image, or not
     JPEG / PNG / WebP / GIF?                     -> refused
  3. Huge width x height (a "decompression bomb":
     a tiny file that unpacks into a giant image)? -> refused
  4. Turned the right way up (phones store "rotate me" in hidden data).
     Profile photos: cropped to the square chosen in the cropper (or the
     middle square), shrunk to 256 x 256.
     Post photos: NOT cropped, just shrunk to fit inside 1080 x 1080.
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
UPLOADS_ROOT = os.path.join(HERE, "uploads")           # everything uploaded (backed up)
UPLOAD_DIR = os.path.join(UPLOADS_ROOT, "avatars")      # profile photos
POST_UPLOAD_DIR = os.path.join(UPLOADS_ROOT, "posts")   # photos in posts

MAX_BYTES = 5 * 1024 * 1024                      # 5 MB
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
MAX_PIXELS = 40_000_000                          # e.g. 8000 x 5000
SIZE = 256                                       # saved as 256 x 256
POST_MAX_SIDE = 1080                             # post photos fit inside 1080 x 1080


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


def open_photo(data, max_side=None):
    """
    The safety checks every upload goes through (steps 1-3 above), then
    turn it the right way up. Returns a Pillow Image, or raises PhotoError.
    Shared by profile photos and post photos.

    max_side: shrink it to fit inside max_side x max_side AS it's read, before
    any full-size copies are made. A huge phone photo can take ~160 MB of
    memory at full size; shrinking first keeps uploads light on the server.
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
        if max_side:
            # JPEGs can be read at a smaller size straight away ("draft" mode)
            image.draft("RGB", (max_side * 2, max_side * 2))
        image.load()                       # actually read the pixels (catches broken files)
        if max_side:
            # A square box, so it's the same whichever way up the photo is
            image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        image = ImageOps.exif_transpose(image)              # right way up
        return image.convert("RGBA")                         # keeps see-through PNGs; GIFs -> first frame
    except PhotoError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise PhotoError("That file isn't a photo we can read. Please use a JPEG, PNG, WebP or GIF.")


def process_photo(data, crop=None):
    """
    Check the uploaded bytes and make the 256 x 256 square (profile photos).
    crop = (x, y, size) from read_crop(), or None for the middle square.
    Returns the new image (a Pillow Image), or raises PhotoError.
    """
    image = open_photo(data)
    try:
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
    except (OSError, ValueError):
        # Anything going wrong while cropping it
        raise PhotoError("That file isn't a photo we can read. Please use a JPEG, PNG, WebP or GIF.")
    return image


def process_post_photo(data):
    """
    A photo for a post: the same checks, then shrunk (never stretched) to
    fit inside 1080 x 1080, keeping its shape. Returns a Pillow Image.
    """
    # open_photo shrinks it while reading, so it never sits in memory at full size
    return open_photo(data, max_side=POST_MAX_SIDE)


def save_post_photos(uploads):
    """
    Check and save a post's photos (a list of bytes). All or nothing: if any
    one is a problem, the ones already saved are deleted again and
    PhotoError says which photo. Returns the new file names, in order.
    """
    return save_post_images(check_post_photos(uploads))


def check_post_photos(uploads):
    """
    Check and shrink every photo FIRST, so nothing is saved if one is bad.
    Returns the Pillow images, or raises PhotoError saying which photo.
    """
    images = []
    for number, data in enumerate(uploads, start=1):
        try:
            images.append(process_post_photo(data))
        except PhotoError as problem:
            raise PhotoError(f"Photo {number}: {problem}" if len(uploads) > 1 else str(problem))
    return images


def save_post_images(images):
    """Save already-checked images under new random names. Returns the names, in order."""
    os.makedirs(POST_UPLOAD_DIR, exist_ok=True)
    names = []
    try:
        for image in images:
            name = secrets.token_hex(16) + ".webp"     # random: can't be guessed
            image.save(os.path.join(POST_UPLOAD_DIR, name), "WEBP", quality=85)
            names.append(name)
    except OSError:
        for name in names:
            delete_post_photo(name)
        raise PhotoError("Something went wrong saving your photos. Please try again.")
    return names


def delete_post_photo(name):
    """Remove a post photo file (when its post or account is deleted)."""
    if not name:
        return
    path = os.path.join(POST_UPLOAD_DIR, os.path.basename(name))   # only ever inside POST_UPLOAD_DIR
    if os.path.exists(path):
        os.remove(path)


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
