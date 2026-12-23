"""Draw a label with Cairo. One code path serves the on-screen preview and
printing, so the preview matches the printout. Everything is in points."""
from __future__ import annotations

import datetime
import math
import re
from dataclasses import dataclass, field

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Pango, PangoCairo  # noqa: E402

from .model import PAPER_HEIGHT, PAPER_WIDTH, Item, Label  # noqa: E402
from .scan import human_size  # noqa: E402

PT = 72.0           # points per inch
HAIR = 0.72         # outline width
RULE = 0.375        # ruled line width
PAGE = (PAPER_WIDTH * PT, PAPER_HEIGHT * PT)
COMMENT_RESERVE = 0.30   # inches kept free below the last row for the comment line
BOTTOM_MARGIN = 0.10     # inches kept free below the last row when there is no comment


# --------------------------------------------------------------------------- macros
def macro_values(label: Label) -> dict[str, str]:
    files = sum(1 for e in label.entries if not e.is_dir)
    folders = sum(1 for e in label.entries if e.is_dir)
    used = sum(e.size for e in label.entries if e.depth == 0)
    total = used + label.space_free
    try:
        d = datetime.date.fromisoformat(label.scan_date) if label.scan_date else datetime.date.today()
    except ValueError:
        d = datetime.date.today()
    return {
        "files": str(files), "folders": str(folders),
        "spacefree": human_size(label.space_free), "spaceused": human_size(used),
        "pctfree": f"{100 * label.space_free / total:.1f}%" if total else "0.0%",
        "pctused": f"{100 * used / total:.1f}%" if total else "0.0%",
        "shortdate": d.strftime("%x"), "longdate": d.strftime("%A, %B %d, %Y"),
    }


def expand_macros(text: str, label: Label) -> str:
    values = macro_values(label)
    return re.sub(r"%(\w+)%", lambda m: values.get(m.group(1), m.group(0)), text)


# --------------------------------------------------------------------------- text helpers
def _desc(font: str, bold: bool = False) -> Pango.FontDescription:
    if bold and font.endswith(" Bold"):
        bold = False  # already bold
    desc = Pango.FontDescription(font)
    if bold:
        desc.set_weight(Pango.Weight.BOLD)
    return desc


def _layout(cr, text, font, width=None, align=Pango.Alignment.LEFT, ellipsize=True, bold=False):
    lay = PangoCairo.create_layout(cr)
    PangoCairo.context_set_resolution(lay.get_context(), 72.0)  # 1pt == 1 user unit
    lay.set_font_description(_desc(font, bold))
    lay.set_text(text, -1)
    lay.set_alignment(align)
    if width is not None:
        lay.set_width(int(width * Pango.SCALE))
        if ellipsize:
            lay.set_ellipsize(Pango.EllipsizeMode.END)
    return lay


def _text_at(cr, lay, x, y):
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, lay)


def _rgb(cr, spec: str, default=(0, 0, 0)):
    c = Gdk.RGBA()
    if spec and c.parse(spec):
        cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)
    else:
        cr.set_source_rgb(*default)


_ALIGN = {"left": Pango.Alignment.LEFT, "center": Pango.Alignment.CENTER, "right": Pango.Alignment.RIGHT}


# --------------------------------------------------------------------------- panels
@dataclass
class Panel:
    name: str
    x: float
    y: float
    w: float
    h: float                                     # bounding box (background images, hit tests)
    slots: list = field(default_factory=list)    # (x, y_rule, width): one text row each
    dividers: list = field(default_factory=list)  # (x, y0, y1)
    comment: tuple | None = None                 # (x, y, w, h) box for the comment line
    circle: tuple | None = None                  # (cx, cy, r_outer, r_inner) for round panels


def _column_slots(label: Label, x, y, w, h, rows):
    m, g = label.column_margin * PT, label.column_gap * PT
    colw = (w - 2 * m - g) / 2
    pitch, first = label.row_pitch * PT, y + label.first_row_offset * PT
    cols = [x + m, x + m + colw + g]
    slots = [(cx, first + r * pitch, colw) for cx in cols for r in range(rows)]
    last = first + (rows - 1) * pitch
    divider = (x + m + colw + g / 2, y + 0.08 * PT, last + 0.05 * PT)
    return slots, [divider], first, last


def has_comment(label: Label) -> bool:
    return bool(label.show_comment and label.comment)


def _rows_for(label: Label, height_in: float, reserve_in: float) -> int:
    """Rows of text that fit in a label of this height, leaving reserve_in free at the bottom."""
    return max(1, int((height_in - label.first_row_offset - reserve_in) / label.row_pitch) + 1)


def _front_panel(label: Label, fy: float) -> Panel:
    f = label.fmt
    fw, fh = f.front_width * PT, f.front_height * PT
    fx = f.x * PT + (f.back_width * PT - fw) / 2
    slots, divs, _first, _last = _column_slots(label, fx, fy, fw, fh, f.front_rows)
    return Panel("front", fx, fy, fw, fh, slots, divs)


def extra_fronts(label: Label) -> list[Panel]:
    """Fronts on a second or later sheet: stacked from where the back sits on the first sheet, as many as fit."""
    f = label.fmt
    top, fh = f.y * PT, f.front_height * PT
    n = max(1, int((PAGE[1] - top) // fh))
    return [_front_panel(label, top + i * fh) for i in range(n)]


def _standard_panels(label: Label) -> list[Panel]:
    f = label.fmt
    comment = has_comment(label)
    bx, by, bw, bh, sw = f.x * PT, f.y * PT, f.back_width * PT, f.back_height * PT, f.spine_width * PT
    # The back keeps room for the comment line; without one that room holds more rows.
    rows = f.back_rows if comment else max(f.back_rows, _rows_for(label, f.back_height, BOTTOM_MARGIN))
    slots, divs, _first, last = _column_slots(label, bx + sw, by, bw - 2 * sw, bh, rows)
    back = Panel("back", bx, by, bw, bh, slots, divs,
                 comment=(bx + sw, last, bw - 2 * sw, by + bh - last) if comment else None)
    return [back, _front_panel(label, by + bh)]


def _slimline_panels(label: Label) -> list[Panel]:
    f = label.fmt
    comment = has_comment(label)
    x0, y0 = f.x * PT, f.y * PT
    bw, bh = f.body_width * PT, f.body_height * PT
    rows = _rows_for(label, f.body_height, COMMENT_RESERVE if comment else BOTTOM_MARGIN)
    slots, divs, _first, last = _column_slots(label, x0, y0, bw, bh, rows)
    return [Panel("body", x0, y0, bw, bh, slots, divs, comment=(x0, last, bw, y0 + bh - last) if comment else None)]


def _ring_row(cx, cy, ro, ri, top, bot):
    """The left and right text slots of one row of a disc, or None if the ring is too narrow there."""
    far = max(abs(top - cy), abs(bot - cy))
    wo = math.sqrt(max(ro * ro - far * far, 0))
    wi = 0.0
    if bot > cy - ri and top < cy + ri:
        near = 0.0 if top <= cy <= bot else min(abs(top - cy), abs(bot - cy))
        wi = math.sqrt(max(ri * ri - near * near, 0))
    wi = max(wi, 0.04 * PT)     # gap between the halves
    w = wo - wi
    if w < 0.7 * PT:
        return None
    return (cx - wo, bot, w), (cx + wi, bot, w)


def _circular_panels(label: Label) -> list[Panel]:
    f = label.fmt
    comment = has_comment(label)
    pitch = label.row_pitch * PT
    cx, cy = f.center_x * PT, f.center_y * PT
    ro = f.outer_diameter / 2 * PT - f.outer_margin * PT
    ri = f.inner_diameter / 2 * PT + f.inner_margin * PT
    rows = []
    y = cy - ro + 0.22 * PT
    while y <= cy + ro - (0.45 if comment else 0.20) * PT:
        rows.append(_ring_row(cx, cy, ro, ri, y - pitch, y))
        y += pitch
    slots = [row[side] for side in (0, 1) for row in rows if row]
    panel = Panel("disc", cx - ro, cy - ro, 2 * ro, 2 * ro, slots, [],
                  comment=(cx - ro * 0.55, cy + ro - 0.40 * PT, ro * 1.1, 0.3 * PT) if comment else None,
                  circle=(cx, cy, f.outer_diameter / 2 * PT, f.inner_diameter / 2 * PT))
    return [panel]


_PANELS = {"standard": _standard_panels, "slimline": _slimline_panels, "circular": _circular_panels}


def build_panels(label: Label) -> list[Panel]:
    return _PANELS[label.kind](label)


# --------------------------------------------------------------------------- frames
def _outside(lo: float, hi: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The parts of [lo, hi] not covered by any of the intervals in cuts."""
    parts = [(lo, hi)]
    for c0, c1 in cuts:
        nxt = []
        for a, b in parts:
            if c1 <= a or c0 >= b:
                nxt.append((a, b))
                continue
            if a < c0:
                nxt.append((a, c0))
            if c1 < b:
                nxt.append((c1, b))
        parts = nxt
    return [(a, b) for a, b in parts if b - a > 0.01]


def _tick(cr, shapes, x0, y0, x1, y1):
    """Stroke a horizontal or vertical mark, leaving out every part that lies on or inside a label."""
    eps = 0.6  # also keeps marks off the cut line itself
    if y0 == y1:
        cuts = [(x - eps, x + w + eps) for x, y, w, h in shapes if y - eps <= y0 <= y + h + eps]
        for a, b in _outside(min(x0, x1), max(x0, x1), cuts):
            cr.move_to(a, y0)
            cr.line_to(b, y0)
    else:
        cuts = [(y - eps, y + h + eps) for x, y, w, h in shapes if x - eps <= x0 <= x + w + eps]
        for a, b in _outside(min(y0, y1), max(y0, y1), cuts):
            cr.move_to(x0, a)
            cr.line_to(x0, b)


def _crop_rect(cr, x, y, w, h, shapes):
    """Corner marks for one label rectangle, never touching any label in shapes."""
    t, off = 0.15 * PT, 0.04 * PT
    for px, sx in ((x, -1), (x + w, 1)):
        for py, sy in ((y, -1), (y + h, 1)):
            _tick(cr, shapes, px + sx * off, py, px + sx * (off + t), py)
            _tick(cr, shapes, px, py + sy * off, px, py + sy * (off + t))
    cr.stroke()


def _standard_frames(cr, label: Label, panels, with_back: bool):
    back, front = panels[0], panels[-1]
    fronts = [front] if with_back else panels
    sw = label.fmt.spine_width * PT
    outlines = [back, front] if with_back else fronts
    for r in outlines:
        cr.rectangle(r.x, r.y, r.w, r.h)
    if with_back:
        for x in (back.x + sw, back.x + back.w - sw):
            cr.move_to(x, back.y)
            cr.line_to(x, back.y + back.h)
    cr.stroke()
    if label.crop_marks:
        shapes = [(r.x, r.y, r.w, r.h) for r in outlines]
        for r in shapes:
            _crop_rect(cr, *r, shapes)


def _slimline_sections(f) -> list[tuple[float, float]]:
    """(width, inset from the top and bottom edge) of each part of a slimline insert, left to right."""
    inset = f.spine_standoff * PT / 2
    secs = [(f.body_width, 0), (f.slim_foldover, inset), (f.spine_width, inset),
            (f.slim_foldunder, inset), (f.fat_foldunder, 0)]
    return [(w * PT, i) for w, i in secs if w > 0]


def _outline(cr, x0, y0, length, secs):
    x, top, bot = x0, [], []
    for w, i in secs:
        top += [(x, y0 + i), (x + w, y0 + i)]
        bot += [(x, y0 + length - i), (x + w, y0 + length - i)]
        x += w
    pts = top + bot[::-1]
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()
    cr.stroke()


def _fold_lines(cr, x0, y0, length, secs):
    cr.set_dash([3, 3])
    x = x0
    for (w, i), (_w, i2) in zip(secs, secs[1:]):
        x += w
        m = max(i, i2)
        cr.move_to(x, y0 + m)
        cr.line_to(x, y0 + length - m)
    cr.stroke()
    cr.set_dash([])


def _slimline_frames(cr, label: Label, panels, with_back: bool):
    f = label.fmt
    x0, y0, length = f.x * PT, f.y * PT, f.body_height * PT
    secs = _slimline_sections(f)
    _outline(cr, x0, y0, length, secs)
    _fold_lines(cr, x0, y0, length, secs)
    if label.crop_marks:
        box = (x0, y0, sum(w for w, _ in secs), length)
        _crop_rect(cr, *box, [box])


def _circular_frames(cr, label: Label, panels, with_back: bool):
    cx, cy, ro, ri = panels[0].circle
    for radius in (ro, ri):
        cr.arc(cx, cy, radius, 0, 2 * math.pi)
        cr.stroke()
    if label.crop_marks:
        d = 0.15 * PT
        cr.move_to(cx - d, cy)
        cr.line_to(cx + d, cy)
        cr.move_to(cx, cy - d)
        cr.line_to(cx, cy + d)
        cr.stroke()


_FRAMES = {"standard": _standard_frames, "slimline": _slimline_frames, "circular": _circular_frames}


def _draw_frames(cr, label: Label, panels, with_back: bool = True):
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(HAIR)
    _FRAMES[label.kind](cr, label, panels, with_back)


def _draw_rules(cr, label: Label, panels):
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(RULE)
    for p in panels:
        if label.show_rules:
            for x, y, w in p.slots:
                cr.move_to(x, y)
                cr.line_to(x + w, y)
            for x, y0, y1 in p.dividers:
                cr.move_to(x, y0)
                cr.line_to(x, y1)
        cr.stroke()


# --------------------------------------------------------------------------- entries, spine, comment
def panel_chunks(label: Label, panels, page: int = 0) -> list[tuple[Panel, list]]:
    """Which entries go on which panel for one sheet. Normally every panel repeats the same entries. When the top
    (back) panel is the second page, the bottom (front) panel is filled first and the list carries on at the top."""
    cap = capacity(label)
    entries = label.visible_entries()
    chunk = entries[page * cap:(page + 1) * cap]
    if label.kind == "standard" and label.back_mode != "continue":
        back, front = panels                   # there is only one back: it is on the first sheet, later sheets are fronts
        if page == 0:
            return [(back, entries[:cap]), (front, entries[:cap])]
        fronts = extra_fronts(label)
        first = 1 + (page - 1) * len(fronts)   # fronts counted from the one on the first sheet
        return [(p, entries[(first + i) * cap:(first + i + 1) * cap]) for i, p in enumerate(fronts)
                if entries[(first + i) * cap:(first + i + 1) * cap]]
    if not (label.kind == "standard" and label.back_mode == "continue"):
        return [(p, chunk) for p in panels]
    out = []
    for p in reversed(panels):                 # panels are [back (top), front (bottom)]
        out.append((p, chunk[:len(p.slots)]))
        chunk = chunk[len(p.slots):]
    return out


def _draw_entries(cr, label: Label, panels, page: int = 0):
    for p, part in panel_chunks(label, panels, page):
        for e, (x, y, w) in zip(part, p.slots):
            indent = e.depth * 0.12 * PT
            comment_w = 0.0
            if e.comment:
                cl = _layout(cr, e.comment, label.font, align=Pango.Alignment.RIGHT)
                cw_, ch = cl.get_pixel_size()
                comment_w = cw_ + 3
                cr.set_source_rgb(0.25, 0.25, 0.25)
                _text_at(cr, cl, x + w - cw_ - 1, y - ch - 0.5)
            lay = _layout(cr, e.name, label.font, width=max(w - indent - comment_w - 2, 10),
                          align=_ALIGN.get(e.align, Pango.Alignment.LEFT), bold=e.is_dir)
            cr.set_source_rgb(0, 0, 0)
            _text_at(cr, lay, x + indent + 1, y - lay.get_pixel_size()[1] - 0.5)


def _draw_spine_strip(cr, label: Label, x, top, width, height, side: str):
    """'right': text reads top-to-bottom from the top; 'left': bottom-to-top from the bottom."""
    if not (label.spine_text or label.initials):
        return
    tag_h = 0.13 * PT
    avail = height - 0.2 * PT - (tag_h + 4 if label.initials else 0)
    title = _layout(cr, label.spine_text, label.spine_font, width=max(avail, 10))
    tw, th = title.get_pixel_size()
    if not label.spine_text:
        tw = 0
    cr.save()
    if side == "right":
        cr.translate(x + (width - th) / 2 + th, top + 0.08 * PT)
        cr.rotate(math.pi / 2)
    else:
        cr.translate(x + (width - th) / 2, top + height - 0.08 * PT)
        cr.rotate(-math.pi / 2)
    cr.set_source_rgb(0, 0, 0)
    _text_at(cr, title, 0, 0)
    cr.restore()
    if label.initials:
        gap = 3 if tw else 0
        ty = top + 0.08 * PT + tw + gap if side == "right" else top + height - 0.08 * PT - tw - gap - tag_h
        cr.set_source_rgb(0.502, 0.502, 0.502)
        cr.rectangle(x, ty, width, tag_h)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        ini = _layout(cr, label.initials, "Sans Bold 6.5", width=width, align=Pango.Alignment.CENTER)
        _text_at(cr, ini, x, ty + (tag_h - ini.get_pixel_size()[1]) / 2)


def _draw_spines(cr, label: Label, panels):
    f = label.fmt
    if label.kind == "standard":
        b = panels[0]
        sw = f.spine_width * PT
        _draw_spine_strip(cr, label, b.x, b.y, sw, b.h, "left")
        _draw_spine_strip(cr, label, b.x + b.w - sw, b.y, sw, b.h, "right")
    elif label.kind == "slimline":
        x = f.x * PT + (f.body_width + f.slim_foldover) * PT
        inset = f.spine_standoff * PT / 2
        _draw_spine_strip(cr, label, x, f.y * PT + inset, f.spine_width * PT,
                          f.body_height * PT - 2 * inset, "right")


def _draw_comment(cr, label: Label, panels):
    if not (label.show_comment and label.comment):
        return
    text = expand_macros(label.comment, label)
    for p in panels:
        if not p.comment:
            continue
        x, y, w, h = p.comment
        lay = _layout(cr, text, label.font, width=w - 8, align=Pango.Alignment.CENTER)
        lh = lay.get_pixel_size()[1]
        cr.set_source_rgb(0, 0, 0)
        _text_at(cr, lay, x + 4, y + max((h - lh) / 2, 0))


# --------------------------------------------------------------------------- items
_pixbufs: dict[str, GdkPixbuf.Pixbuf | None] = {}


def load_pixbuf(path: str):
    if path not in _pixbufs:
        try:
            _pixbufs[path] = GdkPixbuf.Pixbuf.new_from_file(path)
        except Exception:  # noqa: BLE001 - missing/corrupt image: draw a placeholder
            _pixbufs[path] = None
    return _pixbufs[path]


def image_size(path: str):
    pb = load_pixbuf(path)
    return (pb.get_width(), pb.get_height()) if pb else None


def has_effects(it: Item) -> bool:
    return bool(it.flip_h or it.flip_v or it.turn or it.brightness or it.contrast or it.blur)


_fx_cache: dict = {}


def _apply_effects(it: Item):
    """The picture as a Pillow (colour, alpha) pair with the item's effects applied."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    im = Image.open(it.path).convert("RGBA")
    alpha = im.getchannel("A")
    rgb = im.convert("RGB")
    for wanted, op in ((it.flip_h, ImageOps.mirror), (it.flip_v, ImageOps.flip)):
        if wanted:
            rgb, alpha = op(rgb), op(alpha)
    if it.turn:
        rot = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}[it.turn]  # clockwise
        rgb, alpha = rgb.transpose(rot), alpha.transpose(rot)
    for amount, enhancer in ((it.brightness, ImageEnhance.Brightness), (it.contrast, ImageEnhance.Contrast)):
        if amount:
            rgb = enhancer(rgb).enhance(1 + amount)
    if it.blur:
        rgb = rgb.filter(ImageFilter.GaussianBlur(it.blur))
    return rgb, alpha


def _premultiplied_surface(rgb, alpha):
    """A Cairo surface and the buffer behind it."""
    import numpy as np
    arr = np.dstack([np.asarray(rgb, dtype=np.float32), np.asarray(alpha, dtype=np.float32)[..., None]])
    a = arr[..., 3:4] / 255.0
    bgra = np.concatenate([arr[..., 2::-1] * a, arr[..., 3:4]], axis=2).round().astype(np.uint8)
    data = bytearray(np.ascontiguousarray(bgra).tobytes())
    h, w = bgra.shape[:2]
    return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, w, h, w * 4), data


def effects_surface(it: Item):
    """Picture with flip / rotate / brightness / contrast / blur applied, as a Cairo surface.
    Needs Pillow and numpy; returns None if they are missing or the file cannot be read."""
    key = (it.path, it.flip_h, it.flip_v, it.turn, round(it.brightness, 3), round(it.contrast, 3), round(it.blur, 2))
    if key in _fx_cache:
        return _fx_cache[key][0]
    try:
        surf, data = _premultiplied_surface(*_apply_effects(it))
    except Exception:  # noqa: BLE001 - effects are optional; fall back to the plain picture
        surf, data = None, None
    if len(_fx_cache) > 24:
        _fx_cache.pop(next(iter(_fx_cache)))
    _fx_cache[key] = (surf, data)  # keep the buffer alive with the surface
    return surf


def item_rect(it: Item):
    return it.x * PT, it.y * PT, it.w * PT, it.h * PT


def measure_text_item(it: Item) -> tuple[float, float]:
    """Natural size (inches) of a text item: used by Auto Size."""
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    lay = _layout(cr, it.text or " ", it.font, ellipsize=False)
    w, h = lay.get_pixel_size()
    w, h = (w + 4) / PT, (h + 4) / PT
    return (h, w) if it.rotation in (90, 270) else (w, h)


def _draw_text_item(cr, it: Item):
    x, y, w, h = item_rect(it)
    cr.save()
    cr.translate(x, y)
    iw, ih = w, h
    if it.rotation == 90:
        cr.translate(w, 0); cr.rotate(math.pi / 2); iw, ih = h, w
    elif it.rotation == 180:
        cr.translate(w, h); cr.rotate(math.pi)
    elif it.rotation == 270:
        cr.translate(0, h); cr.rotate(-math.pi / 2); iw, ih = h, w
    if it.bg:
        _rgb(cr, it.bg, (1, 1, 1))
        cr.rectangle(0, 0, iw, ih)
        cr.fill()
    lay = _layout(cr, it.text, it.font, width=max(iw - 4, 1), align=_ALIGN.get(it.halign, Pango.Alignment.LEFT),
                  ellipsize=False)
    lh = lay.get_pixel_size()[1]
    oy = {"top": 2, "middle": (ih - lh) / 2, "bottom": ih - lh - 2}.get(it.valign, 2)
    cr.rectangle(0, 0, iw, ih)
    cr.clip()
    _rgb(cr, it.color)
    _text_at(cr, lay, 2, oy)
    cr.restore()


def _draw_image(cr, path: str, x, y, w, h, item: Item | None = None):
    if item is not None and has_effects(item):
        surf = effects_surface(item)
        if surf is not None:
            cr.save()
            cr.translate(x, y)
            cr.scale(w / surf.get_width(), h / surf.get_height())
            cr.set_source_surface(surf, 0, 0)
            cr.get_source().set_filter(cairo.FILTER_BEST)
            cr.paint()
            cr.restore()
            return
    pb = load_pixbuf(path)
    cr.save()
    if pb is None:  # placeholder
        cr.set_source_rgb(0.9, 0.9, 0.9)
        cr.rectangle(x, y, w, h)
        cr.fill_preserve()
        cr.set_source_rgb(0.5, 0.5, 0.5)
        cr.set_line_width(HAIR)
        cr.move_to(x, y); cr.line_to(x + w, y + h)
        cr.move_to(x + w, y); cr.line_to(x, y + h)
        cr.stroke()
    else:
        cr.translate(x, y)
        cr.scale(w / pb.get_width(), h / pb.get_height())
        Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint()
    cr.restore()


def panel_at(panels, px, py):
    for p in panels:
        if p.x <= px <= p.x + p.w and p.y <= py <= p.y + p.h:
            return p
    return panels[0] if panels else None


def _draw_background(cr, it: Item, panels):
    p = panel_at(panels, (it.x + it.w / 2) * PT, (it.y + it.h / 2) * PT)
    if p is None:
        return
    cr.save()
    if p.circle:
        cx, cy, ro, ri = p.circle
        cr.arc(cx, cy, ro, 0, 2 * math.pi)
        cr.new_sub_path()
        cr.arc(cx, cy, ri, 0, 2 * math.pi)
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.clip()
    else:
        cr.rectangle(p.x, p.y, p.w, p.h)
        cr.clip()
    _draw_image(cr, it.path, p.x, p.y, p.w, p.h, it)
    cr.restore()


def _draw_item(cr, it: Item):
    if it.kind == "image":
        _draw_image(cr, it.path, *item_rect(it), item=it)
    else:
        _draw_text_item(cr, it)


# --------------------------------------------------------------------------- entry point
def page_count(label: Label) -> int:
    """Sheets needed: entries that do not fit continue on further sheets."""
    cap = capacity(label)
    n = len(label.visible_entries())
    if cap and label.kind == "standard" and label.back_mode != "continue":
        fronts = -(-n // cap)                  # one front per chunk; the first sheet holds one, later sheets several
        return 1 + max(0, -(-(fronts - 1) // len(extra_fronts(label))))
    return max(1, -(-n // cap)) if cap else 1


def _is_background(it: Item) -> bool:
    return it.kind == "image" and it.background


def _draw_items(cr, items, below: bool):
    """The items of one layer: under the entry text, or over it. Backgrounds are drawn separately."""
    for it in items:
        if not _is_background(it) and (it.layer == "below") == below:
            _draw_item(cr, it)


def draw_label(cr, label: Label, page: int = 0) -> None:
    """Draw one sheet of the label for the current format (units: points).
    Free-form items and the comment line belong to the first sheet only."""
    panels = build_panels(label)
    first = page == 0
    items = label.items if first else []
    for it in filter(_is_background, items):
        _draw_background(cr, it, panels)
    only_front = label.kind == "standard" and label.back_mode != "continue" and not first
    # a second sheet never carries a second back: it shows only the fronts that have entries
    shown = [p for p, _ in panel_chunks(label, panels, page)] if only_front else panels
    _draw_frames(cr, label, shown, with_back=not only_front)
    _draw_rules(cr, label, shown)
    _draw_items(cr, items, below=True)
    _draw_entries(cr, label, panels, page)
    if not only_front:
        _draw_spines(cr, label, panels)
    if first:
        _draw_comment(cr, label, panels)
    _draw_items(cr, items, below=False)


def capacity(label: Label) -> int:
    """Entries per sheet. Panels repeat the same entries (the smallest limits a standard case), unless the back
    is a second page: then the back is filled first and the list continues on the front."""
    panels = build_panels(label)
    if label.kind == "standard" and label.back_mode == "continue":
        return sum(len(p.slots) for p in panels)
    return min((len(p.slots) for p in panels), default=0)
