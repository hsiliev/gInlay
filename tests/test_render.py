"""What gets drawn, and where. Every drawing call for a set of labels is compared with tests/golden/.
Text is given a fixed size, so the result does not depend on the installed fonts.
After an intended change: GOLDEN=update PYTHONPATH=. python3 tests/test_render.py, then review the diff."""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile
import cairo
from ginlay import render as r
from ginlay.model import Entry, Item, Label

GOLDEN = os.path.join(os.path.dirname(__file__), "golden")
RECORDED = ("move_to", "line_to", "rectangle", "arc", "new_sub_path", "close_path", "stroke", "fill",
            "fill_preserve", "paint", "clip", "save", "restore", "translate", "rotate", "scale",
            "set_line_width", "set_dash", "set_source_rgb", "set_source_rgba", "set_fill_rule")


def fmt(v):
    if isinstance(v, float):
        return f"{v + 0.0:.2f}"
    if isinstance(v, (list, tuple)):
        return "[" + " ".join(fmt(x) for x in v) + "]"
    return str(v)


class Recorder(cairo.Context):
    def set_source_surface(self, surface, x=0.0, y=0.0):
        self.ops.append(f"surface {surface.get_width()}x{surface.get_height()} at {fmt(float(x))} {fmt(float(y))}")
        super().set_source_surface(surface, x, y)


def _recording(name):
    def call(self, *args):
        self.ops.append(" ".join([name, *map(fmt, args)]))
        return getattr(cairo.Context, name)(self, *args)
    return call


for _name in RECORDED:
    setattr(Recorder, _name, _recording(_name))


class Text:
    """Stands in for a Pango layout: 4 units a character, 8 high."""
    def __init__(self, text, font, width=None, align=0, ellipsize=True, bold=False):
        self.spec = (text, font, fmt(float(width)) if width is not None else "-", int(align), ellipsize, bold)
        self.size = (int(min(len(text) * 4, width if width is not None else 10**6)), 8)

    def get_pixel_size(self):
        return self.size


def drawing(label):
    """Every drawing call for every sheet of the label."""
    real = r._layout, r._text_at
    r._layout = lambda _cr, *a, **k: Text(*a, **k)
    r._text_at = lambda cr, lay, x, y: cr.ops.append(f"text {fmt(float(x))} {fmt(float(y))} {lay.spec}")
    try:
        out = []
        for page in range(r.page_count(label)):
            cr = Recorder(cairo.ImageSurface(cairo.FORMAT_ARGB32, 700, 900))
            cr.ops = [f"--- sheet {page + 1} of {r.page_count(label)}, {r.capacity(label)} entries a sheet"]
            r.draw_label(cr, label, page)
            out += cr.ops
        return "\n".join(out) + "\n"
    finally:
        r._layout, r._text_at = real


def small(kind="standard", n=0, **kw):
    """A label with small dimensions, so that the recorded drawings stay short."""
    L = Label(kind=kind, comment="%files% files in %folders%", scan_date="2026-01-02", **kw)
    s, sl, c = L.standard, L.slimline, L.circular
    s.back_width, s.back_height, s.front_width, s.front_height = 4.0, 1.0, 3.0, 1.1
    s.back_rows, s.front_rows = 3, 4
    sl.body_width, sl.body_height = 2.0, 1.0
    c.outer_diameter, c.inner_diameter, c.center_y = 2.4, 0.8, 2.0
    L.entries = [Entry(f"f{i}") for i in range(n)]
    if n > 3:
        L.entries[0] = Entry("dir", True, 9, 0, "9B")
        L.entries[1] = Entry("in", False, 9, 1, "9B")
        L.entries[2] = Entry("mid", align="center")
        L.entries[3] = Entry("end", align="right")
    return L


def picture():
    path = os.path.join(tempfile.mkdtemp(), "p.png")
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 40, 20)
    cr = cairo.Context(s)
    cr.set_source_rgb(1, 0, 0)
    cr.paint()
    s.write_to_png(path)
    return path


def items():
    png = picture()
    text = [Item(text="upper", x=1, y=1, w=1, h=0.5, rotation=rot, halign=h, valign=v, color="#ff0000", bg=bg, layer=layer)
            for rot, h, v, bg, layer in ((0, "left", "top", "", "above"), (90, "center", "middle", "#00ff00", "above"),
                                         (180, "right", "bottom", "junk", "below"), (270, "left", "top", "", "above"))]
    image = lambda **kw: Item(kind="image", x=2, y=1, w=1, h=0.5, path=kw.pop("path", png), **kw)
    text.append(Item(text="x", x=1, y=1, w=0.01, h=0.5))     # narrower than the padding
    return text + [image(), image(path="/nonexistent.png"), image(flip_h=True, turn=90, layer="below"),
                   image(background=True)]


def scenarios():
    spine = dict(spine_text="Title", initials="ABC")
    plain = dict(show_rules=False, crop_marks=False, show_comment=False)
    yield "standard", small(n=14, **spine)
    yield "standard_second_page", small(n=14, back_mode="continue", **spine)
    yield "standard_plain", small(n=2, **plain)
    yield "standard_initials_only", small(initials="AB")
    yield "standard_title_only", small(spine_text="Title")
    yield "slimline", small("slimline", n=12, **spine)
    narrow = small("slimline", n=2, **plain)
    narrow.slimline.slim_foldover = 0.0
    narrow.back_mode = "continue"               # only the standard case has a back to continue on
    yield "slimline_plain", narrow
    yield "circular", small("circular", n=4, **spine)
    yield "circular_plain", small("circular", **plain)
    yield "circular_full", Label(kind="circular", entries=[Entry(f"f{i}") for i in range(3)], comment="c")
    roomy = small(n=2)
    roomy.standard.back_height = 1.6
    yield "standard_roomy", roomy
    cramped = small(n=2)
    cramped.standard.back_height = 0.6           # less room for the comment than its text needs
    yield "standard_cramped", cramped
    for kind in ("standard", "circular"):
        L = small(kind, n=2)
        L.items = items()
        back = L.items[-1]
        if kind == "standard":      # its centre is on the front, its corner is not
            back.x, back.y, back.w, back.h = 1.0, 1.4, 2.0, 0.8
        else:
            back.x, back.y = 4.0, 2.0
        yield f"items_{kind}", L


def check_goldens():
    bad = []
    for name, label in scenarios():
        got, path = drawing(label), os.path.join(GOLDEN, name + ".txt")
        if os.environ.get("GOLDEN") == "update":
            os.makedirs(GOLDEN, exist_ok=True)
            open(path, "w").write(got)
        elif not os.path.exists(path) or open(path).read() != got:
            bad.append(name)
    assert not bad, ("drawing differs from tests/golden", bad)


def close(a, b):
    return all(abs(x - y) < 1e-6 for x, y in zip(a, b)) and len(a) == len(b)


def check_macros():
    L = Label(space_free=3072, scan_date="2026-01-02", entries=[Entry("d", True, 1024), Entry("x", False, 1000, 1)])
    v = r.macro_values(L)
    assert (v["files"], v["folders"], v["spaceused"], v["spacefree"]) == ("1", "1", "1K", "3K"), v
    assert (v["pctused"], v["pctfree"]) == ("25.0%", "75.0%"), v       # folder contents are not counted twice
    empty = r.macro_values(Label())
    assert (empty["pctused"], empty["pctfree"]) == ("0.0%", "0.0%"), empty
    assert r.expand_macros("%files% of %nothing%", L) == "1 of %nothing%"
    assert r.has_comment(Label()) and not r.has_comment(Label(show_comment=False)) and not r.has_comment(Label(comment=""))
    first, implied = (cairo.ImageSurface(cairo.FORMAT_ARGB32, 700, 900) for _ in range(2))
    r.draw_label(cairo.Context(first), small(n=14), 0)
    r.draw_label(cairo.Context(implied), small(n=14))           # no page given: the first sheet
    assert bytes(first.get_data()) == bytes(implied.get_data())


def check_layouts():
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10))
    bold = r.Pango.Weight.BOLD
    assert r._desc("Sans 7").get_weight() != bold and r._desc("Sans 7", True).get_weight() == bold
    assert r._desc("Sans Bold", True).get_weight() == bold and r._desc("Sans Bold").get_weight() == bold
    lay = r._layout(cr, "some text", "Sans 7", width=50)
    assert lay.get_text() == "some text" and lay.get_width() == 50 * r.Pango.SCALE
    assert lay.get_ellipsize() == r.Pango.EllipsizeMode.END
    assert lay.get_font_description().get_weight() != bold
    assert r._layout(cr, "t", "Sans 7").get_width() == -1
    assert r._layout(cr, "t", "Sans 7", width=50, ellipsize=False).get_ellipsize() == r.Pango.EllipsizeMode.NONE

    cr = Recorder(cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10))
    cr.ops = []
    r._rgb(cr, "not a colour")
    r._rgb(cr, "#ff0000")
    assert cr.ops == ["set_source_rgb 0 0 0", "set_source_rgba 1.00 0.00 0.00 1.00"], cr.ops

    natural = r._layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)), "hello", "Sans 12",
                        ellipsize=False).get_pixel_size()
    want = ((natural[0] + 4) / r.PT, (natural[1] + 4) / r.PT)
    assert close(r.measure_text_item(Item(text="hello", font="Sans 12")), want)
    assert close(r.measure_text_item(Item(text="hello", font="Sans 12", rotation=270)), want[::-1])
    assert r.measure_text_item(Item(text="", font="Sans 12"))[1] == r.measure_text_item(Item(text=" ", font="Sans 12"))[1]


def check_boundaries():
    L = Label()
    pitch, first = L.row_pitch, L.first_row_offset
    assert r._rows_for(L, first + 2 * pitch + 0.01, 0) == 3 and r._rows_for(L, 0, 0) == 1
    L.standard.front_height = 20.0                       # taller than the page: still one front a sheet
    assert len(r.extra_fronts(L)) == 1
    L.standard.front_height = 1.0
    assert len(r.extra_fronts(L)) == int((r.PAGE[1] - L.standard.y * r.PT) // r.PT)

    assert r._outside(0, 10, [(2, 3)]) == [(0, 2), (3, 10)]
    assert r._outside(0, 10, [(-5, 0)]) == [(0, 10)] and r._outside(0, 10, [(10, 12)]) == [(0, 10)]
    assert r._outside(0, 10, [(0, 4)]) == [(4, 10)] and r._outside(0, 10, [(6, 10)]) == [(0, 6)]
    assert r._outside(5, 10, [(5.005, 10)]) == [] and r._outside(0, 10, [(0.005, 10)]) == [] and r._outside(0, 10, [(0.5, 10)]) == [(0, 0.5)]

    # a mark passing a label is cut 0.6 short of it, including when it runs exactly 0.6 beside it
    def tick(*line):
        cr = Recorder(cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10))
        cr.ops = []
        r._tick(cr, [(10, 20, 30, 40)], *line)
        return cr.ops

    for y in (19.4, 20, 60, 60.6):
        assert tick(0, y, 100, y) == [f"move_to {fmt(0)} {fmt(y)}", f"line_to 9.40 {fmt(y)}",
                                      f"move_to 40.60 {fmt(y)}", f"line_to {fmt(100)} {fmt(y)}"], (y, tick(0, y, 100, y))
    for x in (9.4, 10, 40, 40.6):
        assert tick(x, 0, x, 100) == [f"move_to {fmt(x)} {fmt(0)}", f"line_to {fmt(x)} 19.40",
                                      f"move_to {fmt(x)} 60.60", f"line_to {fmt(x)} {fmt(100)}"], (x, tick(x, 0, x, 100))
    assert len(tick(0, 19.3, 100, 19.3)) == 2 and len(tick(9.3, 0, 9.3, 100)) == 2

    # a disc row too thin to write on is left out; exactly 0.7 pt is still used
    ro = (0.7 * r.PT + 0.04 * r.PT)
    assert r._ring_row(0, 1000, ro, 0, 1000, 1000) is not None
    assert r._ring_row(0, 1000, ro - 0.001, 0, 1000, 1000) is None


def check_images():
    """A picture is drawn without deprecated calls, with its colours and transparency intact."""
    path = os.path.join(tempfile.mkdtemp(), "half.png")
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 2, 2)
    cr = cairo.Context(s)
    cr.set_source_rgba(0, 0.4, 0, 0.5)
    cr.paint()
    s.write_to_png(path)
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, 2, 2)
    def deprecated(*_):
        raise AssertionError("Gdk.cairo_set_source_pixbuf is deprecated in GTK 4")
    real, r.Gdk.cairo_set_source_pixbuf = r.Gdk.cairo_set_source_pixbuf, deprecated
    try:
        r._draw_image(cairo.Context(out), path, 0, 0, 2, 2)
    finally:
        r.Gdk.cairo_set_source_pixbuf = real
    b, g, red, a = bytes(out.get_data()[:4])
    assert (b, red) == (0, 0) and abs(g - 0.4 * a) < 2 and 126 < a < 130, (b, g, red, a)
    assert r.image_size(path) == (2, 2) and r.image_size("/nonexistent.png") is None


def check_items():
    a, b = r.Panel("a", 0, 0, 72, 72), r.Panel("b", 100, 0, 72, 72)
    for point in ((100, 0), (172, 72), (136, 36)):
        assert r.panel_at([a, b], *point) is b, point
    assert r.panel_at([a, b], 500, 500) is a and r.panel_at([], 1, 1) is None
    assert r.panel_at([a, b], 136, 500) is a and r.panel_at([a, b], 500, 36) is a
    assert not r.has_effects(Item(kind="image"))
    for one in (dict(flip_h=True), dict(flip_v=True), dict(turn=90), dict(brightness=0.1), dict(contrast=0.1), dict(blur=1)):
        assert r.has_effects(Item(kind="image", **one)), one

    png = picture()
    r._fx_cache.clear()
    half = Item(kind="image", path=png, brightness=-0.5)
    surface = r.effects_surface(half)
    assert bytes(surface.get_data()[:4]) in (bytes((0, 0, 127, 255)), bytes((0, 0, 128, 255)))
    assert r.effects_surface(half) is surface                               # cached
    faint = os.path.join(tempfile.mkdtemp(), "faint.png")
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 2, 2)
    cr = cairo.Context(s)
    cr.set_source_rgba(0.4, 0, 0, 0.5)
    cr.paint()
    s.write_to_png(faint)
    b, g, red, a = bytes(r.effects_surface(Item(kind="image", path=faint, flip_h=True)).get_data()[:4])
    assert (b, g) == (0, 0) and abs(red - 0.4 * a) < 2 and 126 < a < 130, (b, g, red, a)       # premultiplied by alpha
    for n in range(40):
        r.effects_surface(Item(kind="image", path=png, blur=n + 1))
    assert len(r._fx_cache) == 25, len(r._fx_cache)                          # and the cache is bounded

    cap = r.capacity(small())
    assert r.page_count(small(n=cap)) == 1 and r.page_count(small(n=0)) == 1
    nothing = small()
    nothing.standard.front_rows = nothing.standard.back_rows = 0
    assert r.capacity(nothing) == 0 and r.page_count(nothing) == 1
    assert r.capacity(Label(kind="circular", circular=type(nothing.circular)(outer_diameter=0.1))) == 0


if __name__ == "__main__":
    check_goldens()
    check_macros()
    check_layouts()
    check_boundaries()
    check_items()
    check_images()
    print("render: all checks passed")
