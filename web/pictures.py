"""Uploaded pictures: event photos and team logos.

Every upload is opened and re-saved by Pillow (so only real JPG / PNG / WebP / GIF pictures get in, phone photos
are turned the right way up, and hidden camera data like GPS location is dropped), shrunk to a sensible size and
stored in the database (`Picture`). Served at /img/<pk>/ with a long cache - a new upload is a new Picture.
"""
import io

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Picture

MAX_UPLOAD = 15 * 1024 * 1024
SIZES = {"photo": 1600, "logo": 800, "share": 1200}
SHARE = (1200, 630)  # the shape Facebook, texts and email previews use
Image.MAX_IMAGE_PIXELS = 60_000_000  # refuse absurdly large pictures (decompression bombs)


class PictureError(Exception):
    pass


def prepare(upload, kind):
    """Upload -> a saved Picture."""
    return Picture.objects.create(**process(upload, kind))


def process(upload, kind):
    """Upload -> dict(data, content_type, width, height), not saved yet.
    kind 'photo' = JPEG (photos), 'logo' = PNG keeping a see-through background."""
    if upload.size > MAX_UPLOAD:
        raise PictureError("That picture is too big. Please use one under 15 MB.")
    raw = upload.read()
    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()                      # catches broken / fake files
        img = Image.open(io.BytesIO(raw))
        if img.format not in ("JPEG", "PNG", "WEBP", "GIF", "MPO"):
            raise PictureError("Please upload a JPG or PNG picture.")
        img = ImageOps.exif_transpose(img)
    except PictureError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise PictureError("We couldn't open that picture. Please upload a JPG or PNG "
                           "(iPhone HEIC photos: share or save them as JPG first).")
    if kind == "share":  # crop to the link-preview shape from the middle, so nothing gets squashed
        img = ImageOps.fit(img.convert("RGB"), SHARE, Image.LANCZOS)
    img.thumbnail((SIZES[kind], SIZES[kind]), Image.LANCZOS)
    out = io.BytesIO()
    if kind == "logo":
        img = img.convert("RGBA")
        img.save(out, "PNG", optimize=True)
        ctype = "image/png"
    else:
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        img = img.convert("RGB")
        img.save(out, "JPEG", quality=84, optimize=True, progressive=True)
        ctype = "image/jpeg"
    return {"data": out.getvalue(), "content_type": ctype, "width": img.width, "height": img.height}


def replace(obj, field, upload, kind):
    """Put a new picture on obj.<field>, removing the old one."""
    pic = prepare(upload, kind)
    old = getattr(obj, f"{field}_id")
    setattr(obj, field, pic)
    obj.save(update_fields=[field])
    if old:
        Picture.objects.filter(pk=old).delete()
    return pic


def remove(obj, field):
    old = getattr(obj, f"{field}_id")
    if old:
        setattr(obj, field, None)
        obj.save(update_fields=[field])
        Picture.objects.filter(pk=old).delete()


def serve(request, pk):
    pic = get_object_or_404(Picture.objects.only("data", "content_type"), pk=pk)
    if not pic.data:
        raise Http404
    r = HttpResponse(bytes(pic.data), content_type=pic.content_type)
    r["Cache-Control"] = "public, max-age=31536000, immutable"
    r["X-Content-Type-Options"] = "nosniff"
    return r
