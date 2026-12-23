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
        self.ops.append(f"surface {surface.get_width()}x{surface.get_height()}")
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
    text = [Item(text="up", x=1, y=1, w=1, h=0.5, rotation=rot, halign=h, valign=v, color="#ff0000", bg=bg, layer=layer)
            for rot, h, v, bg, layer in ((0, "left", "top", "", "above"), (90, "center", "middle", "#00ff00", "above"),
                                         (180, "right", "bottom", "junk", "below"), (270, "left", "top", "", "above"))]
    image = lambda **kw: Item(kind="image", x=2, y=1, w=1, h=0.5, path=kw.pop("path", png), **kw)
    return text + [image(), image(path="/nonexistent.png"), image(flip_h=True, turn=90, layer="below"),
                   image(background=True)]


def scenarios():
    spine = dict(spine_text="Title", initials="AB")
    plain = dict(show_rules=False, crop_marks=False, show_comment=False)
    yield "standard", small(n=14, **spine)
    yield "standard_second_page", small(n=14, back_mode="continue", **spine)
    yield "standard_plain", small(n=2, **plain)
    yield "standard_initials_only", small(initials="AB")
    yield "standard_title_only", small(spine_text="Title")
    yield "slimline", small("slimline", n=12, **spine)
    narrow = small("slimline", n=2, **plain)
    narrow.slimline.slim_foldover = 0.0
    yield "slimline_plain", narrow
    yield "circular", small("circular", n=4, **spine)
    yield "circular_plain", small("circular", **plain)
    for kind in ("standard", "circular"):
        L = small(kind, n=2)
        L.items = items()
        L.items[-1].x, L.items[-1].y = (2.0, 1.0) if kind == "standard" else (4.0, 2.0)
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


if __name__ == "__main__":
    check_goldens()
    print("render: all checks passed")
