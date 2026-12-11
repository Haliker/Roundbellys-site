"""In-store signs for wholesale stores: "Now carrying Roundbelly's Pizza".

Each sign lists only the flavors (and sizes) that store carries - WholesaleCustomer.carries_flavors / carries_sizes,
set in the office (Wholesale customers) or by the store on /wholesale/signs/.
  poster   - Letter 8.5x11 PDF (door, end cap, bulletin board)
  door     - 5x7 in waterproof vinyl sticker (removable adhesive) for the outside of the freezer door. Signs with the
             pizzas always end up on a freezer door; static cling won't hold on cold, damp glass. No price boxes.
  cling    - 8x12 in PDF for a sign shop (CLING_IN) (static cling or window film)
  social   - 1080x1080 JPG for the store's Facebook / Instagram ("Now at <store>")
Prices are left blank: every store sets its own shelf price. Colors and fonts = the website's (the Bus).
"""
import io
import re

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from . import content
from .flyer import FONTS, IMG, _register_fonts, wrap

RED, YELLOW, EMBER = HexColor("#a3281c"), HexColor("#f6b400"), HexColor("#ff7a1a")
INK, SOOT = HexColor("#1b1714"), HexColor("#241a15")
CREAM, TAN, MUTED, SAND = HexColor("#fbf3e4"), HexColor("#ecd9b8"), HexColor("#5a4a3e"), HexColor("#f3dcc0")
SIZE_LABEL = {"10": '10"', "12": '12"', "gf": 'Gluten-free 12"'}
SITE = "roundbellyspizza.com"
# what "Email sign proofs" ticks by default (the 10 in sign-shop corner is left off; the print-yourself sheet goes)
PROOF_KINDS = ("poster", "door", "cling", "circle", "corner_sheet", "social")
CLING_IN = (8, 12)  # window cling size in inches (keep it 2:3)
DOOR_IN = (5, 7)    # freezer door sticker, inches (keep it 5:7)
CIRCLE_IN = 8       # round cling diameter, inches
CORNER_IN = 10      # corner decal: length of each straight edge, inches
KINDS = {
    "poster": ("Store poster", "Letter size (8.5 x 11). Print it on any printer.", "Roundbellys-poster.pdf"),
    "door": ("Freezer door sticker", "5 x 7 in waterproof vinyl sticker for the outside of the freezer door, right in "
             "front of the pizzas. Ask for removable adhesive so it peels off clean.", "Roundbellys-freezer-door-sticker.pdf"),
    "cling": ("Window cling", "8 x 12 in. Send this file to a sign shop or online printer.", "Roundbellys-window-cling.pdf"),
    "circle": ("Round window cling", "8 in circle with the Pizza Bus. Send to a sign shop.", "Roundbellys-round-cling.pdf"),
    "corner": ("Door corner decal", "10 in triangle for the bottom corner of a door or window. Page 1 = left corner, "
               "page 2 = right corner.", "Roundbellys-corner-decal.pdf"),
    "corner_sheet": ("Corner decals to print yourself", "Two 8 in corner decals per letter sheet, for laser-printer "
                     "static cling (e.g. Avery 22844 white). Page 1 = left corners, page 2 = right corners.",
                     "Roundbellys-corner-decals-print-yourself.pdf"),
    "social": ("Social post", "Square picture for Facebook or Instagram.", "Roundbellys-social-post.jpg"),
}


def carried(store):
    """(flavor dicts, size codes) this store carries, in menu order. Nothing ticked = the whole menu."""
    picked = set(store.carries_flavors or [])
    flavors = [f for f in content.FLAVORS if f["slug"] in picked] or list(content.FLAVORS)
    sizes = [s for s, _ in content.SIZES if s in set(store.carries_sizes or [])] or ["10", "12"]
    return flavors, sizes


def make(kind, store):
    """(bytes, content type, file name) for one sign."""
    flavors, sizes = carried(store)
    if kind == "social":
        return social(store, flavors, sizes), "image/jpeg", KINDS[kind][2]
    _register_fonts()
    buf = io.BytesIO()
    if kind == "poster":
        c = canvas.Canvas(buf, pagesize=letter)
        poster(c, flavors, sizes)
    elif kind == "door":
        c = canvas.Canvas(buf, pagesize=(DOOR_IN[0] * 72, DOOR_IN[1] * 72))
        c.scale(DOOR_IN[0] / 5, DOOR_IN[0] / 5)   # laid out at 5 x 7 in
        door(c, flavors, sizes)
    elif kind == "circle":
        c = canvas.Canvas(buf, pagesize=(CIRCLE_IN * 72, CIRCLE_IN * 72))
        c.scale(CIRCLE_IN / 8, CIRCLE_IN / 8)
        circle(c)
    elif kind == "corner":
        c = canvas.Canvas(buf, pagesize=(CORNER_IN * 72, CORNER_IN * 72))
        c.scale(CORNER_IN / 10, CORNER_IN / 10)
        corner_logo(c, right=False)      # photo version: corner(c, right, which) - Adam picked logo-only (Dec 10)
        c.showPage()
        c.scale(CORNER_IN / 10, CORNER_IN / 10)
        corner_logo(c, right=True)
    elif kind == "corner_sheet":
        c = canvas.Canvas(buf, pagesize=letter)
        corner_sheet(c, right=False)
        c.showPage()
        corner_sheet(c, right=True)
    elif kind == "cling":
        c = canvas.Canvas(buf, pagesize=(CLING_IN[0] * 72, CLING_IN[1] * 72))
        c.scale(CLING_IN[0] / 12, CLING_IN[0] / 12)   # laid out at 12 x 18 in, printed at the size below (same shape)
        cling(c, flavors, sizes)
    else:
        raise KeyError(kind)
    c.setTitle(f"Roundbelly's {KINDS[kind][0].lower()} - {store.business}")
    c.showPage()
    c.save()
    return buf.getvalue(), "application/pdf", KINDS[kind][2]


# ---------------------------------------------------------------- drawing helpers
def photo(c, x, y, w, h, name="bus.jpg", anchor=0.5):
    """Fill the box with the picture, cropping the overflow (anchor 0 = keep the bottom, 1 = keep the top)."""
    img = ImageReader(IMG(name))
    iw, ih = img.getSize()
    s = max(w / iw, h / ih)
    dw, dh = iw * s, ih * s
    c.saveState()
    p = c.beginPath(); p.rect(x, y, w, h); c.clipPath(p, stroke=0, fill=0)
    c.drawImage(img, x + (w - dw) / 2, y - (dh - h) * anchor, dw, dh)
    c.restoreState()


def logo(c, cx, y, w):
    img = ImageReader(IMG("logo.png"))
    iw, ih = img.getSize()
    c.drawImage(img, cx - w / 2, y, w, w * ih / iw, mask="auto")
    return w * ih / iw


def spaced(c, text, font, size, x, y, track=0.12, align="left"):
    """Letter-spaced caps line, like the website's kickers."""
    w = c.stringWidth(text, font, size) + track * size * (len(text) - 1)
    if align == "center":
        x -= w / 2
    t = c.beginText(x, y); t.setFont(font, size); t.setCharSpace(track * size); t.textOut(text); t.setCharSpace(0)
    c.drawText(t)
    return w


def fit(c, text, font, size, maxw, smallest=8):
    while size > smallest and c.stringWidth(text, font, size) > maxw:
        size -= 0.5
    return size


def pill(c, x, y, w, h, fill):
    c.setFillColor(fill); c.roundRect(x, y, w, h, h / 2, fill=1, stroke=0)


def arrow(c, x, y, size, color, down=False):
    c.setStrokeColor(color); c.setLineWidth(size * 0.14); c.setLineCap(1); c.setLineJoin(1)
    if down:
        c.line(x, y + size, x, y); c.lines([(x - size * .4, y + size * .4, x, y), (x, y, x + size * .4, y + size * .4)])
    else:
        c.line(x, y, x + size, y); c.lines([(x + size * .6, y + size * .4, x + size, y), (x + size, y, x + size * .6, y - size * .4)])


def price_boxes(c, sizes, x, y, w, h, fill=white, label=RED, ink=INK, gap=8):
    """One 'size  $____' box per size carried, side by side across w."""
    n = len(sizes)
    bw = (w - gap * (n - 1)) / n
    for i, s in enumerate(sizes):
        bx = x + i * (bw + gap)
        c.setFillColor(fill); c.roundRect(bx, y, bw, h, 8, fill=1, stroke=0)
        c.setFillColor(label)
        lab = {"10": '10" PIZZA', "12": '12" PIZZA', "gf": 'GLUTEN-FREE 12"'}[s]
        spaced(c, lab, "BodyB", fit(c, lab, "BodyB", h * .2, bw - 16), bx + bw / 2, y + h * .66, .08, "center")
        c.setFillColor(ink); c.setFont("Black", h * .32)
        c.drawCentredString(bx + bw / 2, y + h * .18, "$_____")


def size_line(sizes):
    plain = [SIZE_LABEL[s] for s in sizes if s != "gf"]
    out = ("Sizes: " + " & ".join(plain)) if plain else ""
    if "gf" in sizes:
        out += (" · " if out else "") + 'Gluten-free crust (12")'
    return out


# ---------------------------------------------------------------- poster (Letter)
def poster(c, flavors, sizes):
    W, H = letter
    c.setFillColor(CREAM); c.rect(0, 0, W, H, fill=1, stroke=0)
    img = ImageReader(IMG("bus-logo.jpg")); iw, ih = img.getSize()     # the Bus with the logo across it
    ph = W * ih / iw
    c.drawImage(img, 0, H - ph, W, ph)
    c.setFillColor(YELLOW); c.rect(0, H - ph - 6, W, 6, fill=1, stroke=0)
    # pill on the photo
    t = "NOW IN OUR FREEZER AISLE"
    pw = c.stringWidth(t, "BodyB", 13) + 13 * .14 * len(t) + 36
    pill(c, 36, H - 66, pw, 32, RED); c.setFillColor(YELLOW)
    spaced(c, t, "BodyB", 13, 54, H - 55, .14)

    y = H - ph - 32
    c.setFillColor(RED); spaced(c, "NOW CARRYING", "BodyB", 15, 48, y, .2)
    y -= 40
    c.setFillColor(INK); c.setFont("Black", 36); c.drawString(48, y, "Local frozen pizza")
    y -= 22
    c.setFillColor(MUTED); c.setFont("Body", 13)
    for ln in wrap(c, "Made in our USDA-inspected kitchen in South Bend, Indiana, by the folks behind the "
                      "wood-fire Pizza Bus.", "Body", 13, W - 96):
        c.drawString(48, y, ln); y -= 16

    # flavor cards: two columns (one wide column for 1-2 flavors)
    bottom = 104 + (26 if sizes else 0)
    cols = 1 if len(flavors) <= 2 else 2
    rows = -(-len(flavors) // cols)
    gap = 10
    cw = (W - 96 - gap * (cols - 1)) / cols
    avail = y - 12 - bottom
    ch = min(84, (avail - gap * (rows - 1)) / rows)
    top = y - 12 - max(0, (avail - rows * ch - gap * (rows - 1)) / 2)
    d = min(ch - 14, 58)
    for i, f in enumerate(flavors):
        col, row = i % cols, i // cols
        x, cy = 48 + col * (cw + gap), top - row * (ch + gap) - ch
        c.setFillColor(white); c.setStrokeColor(TAN); c.setLineWidth(1.5)
        c.roundRect(x, cy, cw, ch, 10, fill=1, stroke=1)
        c.setFillColor(TAN); c.circle(x + 10 + d / 2, cy + ch / 2, d / 2 + 3, fill=1, stroke=0)
        c.drawImage(IMG(f["slug"] + ".png"), x + 10, cy + ch / 2 - d / 2, d, d, mask="auto")
        tx, tw = x + d + 24, cw - d - 34
        fs = 10 if ch >= 66 else 9
        lines = wrap(c, f["ingredients"], "Body", fs, tw)[:3]
        block = 13 + (fs + 1.5) * len(lines)
        ty = cy + ch / 2 + block / 2 - 10
        c.setFillColor(INK); c.setFont("Black", fit(c, f["name"], "Black", 13, tw)); c.drawString(tx, ty, f["name"])
        c.setFillColor(MUTED); c.setFont("Body", fs)
        for ln in lines:
            ty -= fs + 1.5; c.drawString(tx, ty, ln)
    if sizes:
        c.setFillColor(RED); c.setFont("BodyB", 13)
        c.drawCentredString(W / 2, 112, size_line(sizes))

    # bottom band: tagline + price boxes
    c.setFillColor(RED); c.rect(0, 0, W, 96, fill=1, stroke=0)
    c.setFillColor(YELLOW); c.setFont("Black", 20); c.drawString(36, 54, "Grab one for tonight.")
    c.setFillColor(white); c.setFont("BodyB", 12.5); c.drawString(36, 32, SITE)
    bw = 92 * len(sizes) + 8 * (len(sizes) - 1)
    price_boxes(c, sizes, W - 36 - bw, 16, bw, 64)


# ---------------------------------------------------------------- freezer door sticker (5 x 7 in, waterproof vinyl)
def door(c, flavors, sizes):
    W, H = 5 * 72, 7 * 72
    cx = W / 2
    c.setFillColor(RED); c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(SOOT); c.roundRect(10, 10, W - 20, H - 20, 10, fill=1, stroke=0)
    lh = logo(c, cx, H - 30 - 40, W - 70)
    y = H - 30 - 40 - 34
    t = "NEW HERE!"
    pw = c.stringWidth(t, "Black", 15) + 15 * .12 * (len(t) - 1) + 40
    pill(c, cx - pw / 2, y - 9, pw, 30, YELLOW)
    c.setFillColor(INK); spaced(c, t, "Black", 15, cx, y, .12, "center")
    y -= 40
    c.setFillColor(white); c.setFont("Black", 25); c.drawCentredString(cx, y, "Local frozen pizza")
    y -= 20
    c.setFillColor(SAND); c.setFont("Body", 12.5); c.drawCentredString(cx, y, "Made in South Bend, Indiana")
    # flavors, centred in the space above the bottom band
    names = [f["name"] for f in flavors]
    size = 24 if len(names) <= 3 else 20 if len(names) <= 5 else 17
    lead = size + 7
    gf = "gf" in sizes
    block = lead * len(names) + (22 if gf else 0)
    top, bottom = y - 14, 84
    y = bottom + (top - bottom + block) / 2 - size
    c.setFillColor(white); c.setFont("BodyB", size)
    for n in names:
        c.drawCentredString(cx, y, n); y -= lead
    if gf:
        c.setFillColor(YELLOW); c.setFont("BodyB", 12.5); c.drawCentredString(cx, y - 2, 'Gluten-free crust available (12")')
    # bottom band: behind this door
    c.setFillColor(EMBER); c.roundRect(24, 24, W - 48, 46, 8, fill=1, stroke=0)
    c.setFillColor(INK)
    w = spaced(c, "BEHIND THIS DOOR", "Black", 15, cx, 41, .1, "center")
    arrow(c, cx - w / 2 - 18, 38, 13, INK, down=True)
    arrow(c, cx + w / 2 + 18, 38, 13, INK, down=True)


# ---------------------------------------------------------------- window cling (12 x 18 in)
def cling(c, flavors, sizes):
    W, H = 12 * 72, 18 * 72
    c.setFillColor(SOOT); c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(RED); c.rect(0, H - 64, W, 64, fill=1, stroke=0)
    c.setFillColor(YELLOW); spaced(c, "NOW AVAILABLE INSIDE", "Black", 26, W / 2, H - 43, .16, "center")
    # the Bus with the logo already across it (the website's share picture, tagline cropped off)
    img = ImageReader(IMG("bus-logo.jpg")); iw, ih = img.getSize()
    ph = W * ih / iw
    c.drawImage(img, 0, H - 64 - ph, W, ph)
    y = H - 64 - ph
    c.setFillColor(EMBER); c.rect(0, y - 10, W, 10, fill=1, stroke=0)
    # words: centred between the picture and the bottom row, sized to fill
    sub = wrap(c, "Made in our USDA-inspected kitchen in South Bend, Indiana.", "Body", 28, W - 112)
    ch, fs, gap = 52, 25, 14
    rows, x = 1, 56
    for f in flavors:
        w = c.stringWidth(f["name"], "BodyB", fs) + 40
        if x + w > W - 56:
            rows, x = rows + 1, 56
        x += w + gap
    gf = "gf" in sizes
    block = 26 + 30 + 2 * 96 + 18 + 36 * len(sub) + 34 + rows * ch + (rows - 1) * gap + (48 if gf else 0)
    top, bottom = y - 10, 130
    y = top - max(40, (top - bottom - block) / 2) - 26
    c.setFillColor(YELLOW); spaced(c, "FROM THE PIZZA BUS TO YOUR FREEZER", "BodyB", 26, 56, y, .14)
    y -= 30 + 86
    c.setFillColor(white); c.setFont("Black", 92)
    c.drawString(56, y, "Now in our"); y -= 96
    c.drawString(56, y, "freezer aisle"); y -= 18 + 36
    c.setFillColor(SAND); c.setFont("Body", 28)
    for ln in sub:
        c.drawString(56, y, ln); y -= 36
    y -= 34 - 36 + 8
    # flavor chips (y = top of the first row)
    x = 56
    for f in flavors:
        w = c.stringWidth(f["name"], "BodyB", fs) + 40
        if x + w > W - 56:
            x, y = 56, y - ch - gap
        pill(c, x, y - ch, w, ch, EMBER)
        c.setFillColor(white); c.setFont("BodyB", fs); c.drawString(x + 20, y - ch + 17, f["name"])
        x += w + gap
    y -= ch + 40
    if gf:
        c.setFillColor(YELLOW); c.setFont("BodyB", 26); c.drawString(56, y, 'Gluten-free crust available (12")')
    # bottom row
    c.setFillColor(SAND); c.setFont("BodyB", 22); c.drawString(56, 66, SITE)
    t = "LOOK FOR US INSIDE"
    tw = c.stringWidth(t, "Black", 20) + 20 * .08 * (len(t) - 1)
    bw = tw + 90
    c.setFillColor(YELLOW); c.roundRect(W - 56 - bw, 46, bw, 58, 10, fill=1, stroke=0)
    c.setFillColor(INK); spaced(c, t, "Black", 20, W - 56 - bw + 24, 68, .08)
    arrow(c, W - 56 - 52, 75, 26, INK)


# ---------------------------------------------------------------- round cling (drawn at 8 in)
def arc_text(c, text, font, size, cx, cy, r, mid_deg, track=0.1, bottom=False):
    """Text bent around a circle, centred on mid_deg (90 = top). Bottom text reads left to right, tops inward."""
    widths = [c.stringWidth(ch, font, size) + track * size for ch in text]
    total = sum(widths) - track * size
    span = total / r                                   # radians
    import math
    a = math.radians(mid_deg) + (span / 2 if not bottom else -span / 2)
    c.setFont(font, size)
    for ch, w in zip(text, widths):
        step = w / r
        mid = a - step / 2 if not bottom else a + step / 2
        x, y = cx + r * math.cos(mid), cy + r * math.sin(mid)
        c.saveState(); c.translate(x, y)
        c.rotate(math.degrees(mid) - 90 if not bottom else math.degrees(mid) + 90)
        c.drawCentredString(0, 0, ch)
        c.restoreState()
        a = a - step if not bottom else a + step


_ROUND_PHOTO = None


def round_photo():
    """The Bus photo, square, with a dark fade and the logo set across the bottom of the bus (like the share picture)."""
    global _ROUND_PHOTO
    if _ROUND_PHOTO is None:
        src = Image.open(FONTS.parent / "static" / "web" / "img" / "photos" / "bus-trees.webp").convert("RGB")
        # square crop on the Bus: starts right of the two people at the table, keeps the front of the bus
        x0, y0, S = 285, 205, 739
        im = src.crop((x0, y0, x0 + S, y0 + S))
        fade = Image.new("L", (1, S))
        for yy in range(S):                       # clear above 55%, soot by 82%
            t = min(1, max(0, (yy / S - .55) / .27))
            fade.putpixel((0, yy), round(235 * t))
        dark = Image.new("RGB", (S, S), (36, 26, 21))
        im = Image.composite(dark, im, fade.resize((S, S)))
        lg = Image.open(IMG("logo.png")).convert("RGBA")
        lw = round(S * .80)
        lg = lg.resize((lw, round(lg.height * lw / lg.width)), Image.LANCZOS)
        im.paste(lg, ((S - lw) // 2, round(S * .68)), lg)
        b = io.BytesIO(); im.save(b, "JPEG", quality=90); b.seek(0)
        _ROUND_PHOTO = b.getvalue()
    return ImageReader(io.BytesIO(_ROUND_PHOTO))


def circle(c):
    import math
    D = 8 * 72
    R, cx, cy = D / 2, D / 2, D / 2
    c.setFillColor(RED); c.circle(cx, cy, R, fill=1, stroke=0)
    c.setFillColor(YELLOW)
    # ring is 56 pt wide (R-56 .. R); both lines sit centred in it (bottom letters point their tops inward)
    arc_text(c, "NOW CARRYING", "Black", 30, cx, cy, R - 37, 90, .12)
    arc_text(c, "IN OUR FREEZER AISLE", "Black", 22, cx, cy, R - 20, 270, .1, bottom=True)
    for ang in (180, 0):                                       # dots between the two lines
        c.circle(cx + (R - 28) * math.cos(math.radians(ang)), cy + (R - 28) * math.sin(math.radians(ang)), 5,
                 fill=1, stroke=0)
    ri = R - 56
    c.saveState()
    p = c.beginPath(); p.circle(cx, cy, ri); c.clipPath(p, stroke=0, fill=0)
    c.drawImage(round_photo(), cx - ri, cy - ri, 2 * ri, 2 * ri)
    c.restoreState()
    c.setStrokeColor(YELLOW); c.setLineWidth(3); c.circle(cx, cy, ri, fill=0, stroke=1)


# ---------------------------------------------------------------- corner decal (drawn at 10 in)
_CORNER_PHOTOS = {}


CORNER_PHOTOS = {   # photo file in img/photos -> square crop (left, top, size) for the left and right corner
    "bus": ("bus-trees.webp", (240, 200, 784), (300, 240, 724)),
    "deluxe": ("deluxe-table.webp", (180, 0, 960), (180, 0, 960)),
    "oven": ("oven-glow.webp", (330, 0, 840), (330, 0, 840)),
    "oven4": ("oven-two.webp", (150, 0, 1200), (250, 0, 1200)),
}
CORNER_PHOTO = "bus"


def corner_photo(right, which=None):
    """Square picture for the corner decal: the Bus filling the triangle, a soft dark fade along the long edge and a
    darker pool in the right-angle corner for the words. Corner = bottom-left (or bottom-right when right=True)."""
    which = which or CORNER_PHOTO
    key = (which, right)
    if key not in _CORNER_PHOTOS:
        fname, lbox, rbox = CORNER_PHOTOS[which]
        src = Image.open(FONTS.parent / "static" / "web" / "img" / "photos" / fname).convert("RGB")
        x, y, n0 = rbox if right else lbox
        S = 1024
        im = src.crop((x, y, x + n0, y + n0)).resize((S, S), Image.LANCZOS)
        n = 256                                       # build the shading small, then smooth it up
        mask = Image.new("L", (n, n))
        px = mask.load()
        for j in range(n):
            v = 1 - (j + .5) / n                      # 0 at the bottom edge, 1 at the top
            for i in range(n):
                u = (i + .5) / n
                if right:
                    u = 1 - u                         # measure from the right-hand corner
                edge = (1 - u - v) / 1.4142           # distance to the long edge (0..0.71)
                a_edge = max(0.0, 1 - edge / .10) * .80
                r = (u * u + v * v) ** .5
                a_corner = max(0.0, min(1.0, (.62 - r) / .34)) * .88
                px[i, j] = round(255 * max(a_edge, a_corner))
        mask = mask.resize((S, S), Image.BICUBIC)
        im = Image.composite(Image.new("RGB", (S, S), (36, 26, 21)), im, mask)
        b = io.BytesIO(); im.save(b, "JPEG", quality=90)
        _CORNER_PHOTOS[key] = b.getvalue()
    return ImageReader(io.BytesIO(_CORNER_PHOTOS[key]))


def corner_logo(c, right=False):
    """Logo-only corner decal: dark triangle, the logo turned 45 degrees to run along the long edge."""
    import math
    W = 10 * 72
    H = W / math.sqrt(2)
    X = (lambda x: W - x) if right else (lambda x: x)

    def tri(inset=0.0):
        L = W - inset * math.sqrt(2)
        p = c.beginPath(); p.moveTo(X(0), 0); p.lineTo(X(L), 0); p.lineTo(X(0), L); p.close()
        return p
    c.setFillColor(RED); c.drawPath(tri(), fill=1, stroke=0)
    c.setFillColor(SOOT); c.drawPath(tri(14), fill=1, stroke=0)
    c.setStrokeColor(YELLOW); c.setLineWidth(2.5)
    L3 = W - 17 * math.sqrt(2)
    c.line(X(L3), 0, X(0), L3)

    def along(d, draw):
        c.saveState()
        c.translate(X(d / math.sqrt(2)), d / math.sqrt(2))
        c.rotate(45 if right else -45)
        draw()
        c.restoreState()
    c.setFillColor(YELLOW)
    # distances from the corner (long edge at 509): words 432, logo 338-403, freezer line 302
    along(432, lambda: spaced(c, "NOW CARRYING", "Black", 24, 0, 0, .18, "center"))
    along(338, lambda: logo(c, 0, 0, 520))
    c.setFillColor(SAND)
    along(302, lambda: spaced(c, "IN OUR FREEZER AISLE", "BodyB", 17, 0, 0, .14, "center"))


def corner_sheet(c, right=False):
    """Two 8 in corner decals on one Letter page. They fit together as a square and share the diagonal cut;
    the second one is printed upside down (turn it round after cutting)."""
    W, H = letter
    side = 8 * 72
    x0, y0 = (W - side) / 2, H - 36 - side
    for flip in (False, True):
        c.saveState()
        if flip:
            c.translate(x0 + side, y0 + side); c.rotate(180)
        else:
            c.translate(x0, y0)
        c.scale(side / 720, side / 720)
        corner_logo(c, right=right)
        c.restoreState()
    # cut guides: thin line on the shared diagonal + corner marks outside the square
    c.setStrokeColor(HexColor("#bbbbbb")); c.setLineWidth(.5)
    if right:
        c.line(x0, y0, x0 + side, y0 + side)
    else:
        c.line(x0 + side, y0, x0, y0 + side)
    for cx_, cy_ in ((x0, y0), (x0 + side, y0), (x0, y0 + side), (x0 + side, y0 + side)):
        sx = -1 if cx_ == x0 else 1
        sy = -1 if cy_ == y0 else 1
        c.line(cx_ + sx * 4, cy_, cx_ + sx * 16, cy_)
        c.line(cx_, cy_ + sy * 4, cx_, cy_ + sy * 16)
    c.setFillColor(MUTED); c.setFont("Body", 10)
    side_name = "RIGHT-hand" if right else "LEFT-hand"
    for i, ln in enumerate([
            f"{side_name} door corners (2). Cut out the square, then cut along the diagonal line.",
            "Print at Actual size / 100% (not \"fit to page\") on WHITE static cling made for laser printers.",
            "Feed one sheet at a time through the manual / bypass tray."]):
        c.drawCentredString(W / 2, y0 - 40 - 14 * i, ln)


def corner(c, right=False, which=None):
    """Right-angle triangle for the bottom corner of a door: the Bus fills it, the words sit in the corner."""
    import math
    W = 10 * 72
    X = (lambda x: W - x) if right else (lambda x: x)

    def tri(inset=0.0):              # the triangle, pulled in from the long edge by `inset`
        L = W - inset * math.sqrt(2)
        p = c.beginPath(); p.moveTo(X(0), 0); p.lineTo(X(L), 0); p.lineTo(X(0), L); p.close()
        return p
    c.saveState(); c.clipPath(tri(), stroke=0, fill=0)
    c.drawImage(corner_photo(right, which), 0, 0, W, W)
    c.restoreState()
    # a thin red rim with a yellow pinstripe finishes the long edge
    c.saveState()
    p = c.beginPath(); L1, L2 = W, W - 14 * math.sqrt(2)
    p.moveTo(X(L1), 0); p.lineTo(X(L2), 0); p.lineTo(X(0), L2); p.lineTo(X(0), L1); p.close()
    c.setFillColor(RED); c.drawPath(p, fill=1, stroke=0)
    c.setStrokeColor(YELLOW); c.setLineWidth(2.5)
    L3 = W - 17 * math.sqrt(2)
    c.line(X(L3), 0, X(0), L3)
    c.restoreState()
    # words in the corner
    lw = 330
    lx = 40 if not right else W - 40 - lw
    h = logo(c, lx + lw / 2, 40, lw)
    c.setFillColor(YELLOW)
    t = "NOW CARRYING"
    tw = c.stringWidth(t, "Black", 21) + 21 * .16 * (len(t) - 1)
    spaced(c, t, "Black", 21, lx + 4 if not right else lx + lw - 4 - tw, 40 + h + 14, .16)


# ---------------------------------------------------------------- social post (1080 x 1080 JPG)
def _font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


def social(store, flavors, sizes):
    S = 1080
    im = Image.new("RGB", (S, S), "#241a15")
    bus = Image.open(IMG("bus-logo.jpg")).convert("RGB")         # the Bus with the logo already across it
    bus = bus.resize((S, round(bus.height * S / bus.width)), Image.LANCZOS)
    ph = bus.height
    im.paste(bus, (0, 0))
    d = ImageDraw.Draw(im)
    # "NOW IN STOCK" pill on the photo
    f = _font("ArchivoBlack-Regular.ttf", 30)
    t = "NOW IN STOCK"
    tw = d.textlength(t, font=f)
    d.rounded_rectangle((48, 44, 48 + tw + 64, 44 + 64), radius=32, fill="#f6b400")
    d.text((48 + 32, 44 + 32), t, font=f, fill="#1b1714", anchor="lm")
    d.rectangle((0, ph, S, ph + 12), fill="#ff7a1a")
    # words, centred in the space below the picture
    kick = _font("Carlito-Bold.ttf", 36)
    name = re.sub(r"\s+", " ", store.business).strip()
    size = 84
    while size > 40 and d.textlength(name, font=_font("ArchivoBlack-Regular.ttf", size)) > S - 120:
        size -= 2
    big = _font("ArchivoBlack-Regular.ttf", size)
    body = _font("Carlito-Regular.ttf", 36)
    lines, cur = [], ""
    for w in [f["name"] for f in flavors]:
        x = f"{cur} · {w}" if cur else w
        if d.textlength(x, font=body) <= S - 140:
            cur = x
        else:
            lines.append(cur); cur = w
    lines.append(cur)
    if "gf" in sizes:
        lines.append('Gluten-free crust available (12")')
    lines = lines[:4]
    block = 40 + 30 + size + 40 + 48 * len(lines)
    y = ph + 12 + (S - ph - 12 - block) / 2
    d.text((S // 2, y + 20), "NOW IN THE FREEZER AISLE AT", font=kick, fill="#f6b400", anchor="mm")
    y += 40 + 30
    d.text((S // 2, y + size / 2), name, font=big, fill="#ffffff", anchor="mm")
    y += size + 40
    for ln in lines:
        d.text((S // 2, y + 18), ln, font=body, fill="#f3dcc0", anchor="mm"); y += 48
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue()
