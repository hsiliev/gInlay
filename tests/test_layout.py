"""Rows reclaim the comment line's space. Run: PYTHONPATH=. python3 tests/test_layout.py"""
from ginlay.model import Label
from ginlay import render as r

def stats(kind, comment):
    L = Label(kind=kind, show_comment=comment)
    panels = r.build_panels(L)
    return L, panels, r.capacity(L)

for kind in ("standard", "slimline", "circular"):
    _, p_on, cap_on = stats(kind, True)
    L, p_off, cap_off = stats(kind, False)
    assert cap_off > cap_on, (kind, cap_on, cap_off)                    # more rows once the comment is gone
    assert all(p.comment is None for p in p_off) and any(p.comment for p in p_on), kind   # the standard front never had one
    # no row may run past its label
    for p in p_off:
        if p.circle:
            cx, cy, ro, ri = p.circle
            assert all(y <= cy + ro for _x, y, _w in p.slots)
        else:
            assert all(y <= p.y + p.h - 0.05 * r.PT for _x, y, _w in p.slots), (kind, max(y for _x, y, _w in p.slots), p.y + p.h)
    print(kind, "capacity", cap_on, "->", cap_off)

# the standard back gains rows, the front (no comment area) stays as measured
on = r.build_panels(Label(kind="standard")); off = r.build_panels(Label(kind="standard", show_comment=False))
assert len(off[0].slots) // 2 == len(on[0].slots) // 2 + 1 and len(off[1].slots) == len(on[1].slots)
# an empty comment text counts as no comment
assert r.capacity(Label(kind="standard", comment="")) == r.capacity(Label(kind="standard", show_comment=False))
# the measured reference layout is untouched when the comment is shown
assert len(on[0].slots) // 2 == 28 and len(on[1].slots) // 2 == 30
# more entries now fit on the first sheet
from ginlay.model import Entry
L = Label(kind="standard"); L.entries = [Entry(f"f{i}") for i in range(57)]
assert r.page_count(L) == 2; L.show_comment = False; assert r.page_count(L) == 1
print("layout: all checks passed")

# --- back as a second page: the list fills the back first, then carries on at the top of the front
from ginlay.model import Entry as _E, Label as _Lb
import ginlay.render as _r
Ls = _Lb(kind="standard"); Ls.entries = [_E(f"f{i}") for i in range(100)]
same = _r.capacity(Ls); Ls.back_mode = "continue"
panels = _r.build_panels(Ls)
assert _r.capacity(Ls) == sum(len(p.slots) for p in panels) and _r.capacity(Ls) > same
assert _r.page_count(Ls) < (-(-100 // same))                       # fewer sheets than repeating
Ls.entries = Ls.entries[:20]; Ls.back_mode = "same"; assert _r.page_count(Ls) == 1
print("back mode: all checks passed")

# --- the bottom (front) panel is the first page; the top (back) panel carries on
Lc = _Lb(kind="standard"); Lc.entries = [_E(f"f{i}") for i in range(100)]; Lc.back_mode = "continue"
pn = _r.build_panels(Lc); ch = _r.panel_chunks(Lc, pn)
by = {p.name: part for p, part in ch}
assert by["front"][0].name == "f0" and len(by["front"]) == len(pn[1].slots)
assert by["back"][0].name == f"f{len(pn[1].slots)}"
Lc.back_mode = "same"; assert all(part[0].name == "f0" for _p, part in _r.panel_chunks(Lc, pn))
print("top side second page: all checks passed")

# --- standard case, back repeats front: a second sheet is the front only, never a second back
Lf = _Lb(kind="standard"); Lf.entries = [_E(f"f{i}") for i in range(100)]
pn = _r.build_panels(Lf)
cap = _r.capacity(Lf); assert len(_r.extra_fronts(Lf)) == 2          # two fronts fit under each other
assert _r.page_count(Lf) == 2                                       # 100 entries = 2 chunks of 56 -> back+front, then one front
assert [p.name for p, _ in _r.panel_chunks(Lf, pn, 0)] == ["back", "front"]
assert [p.name for p, _ in _r.panel_chunks(Lf, pn, 1)] == ["front"]
Lf.entries = [_E(f"f{i}") for i in range(cap * 3 + 1)]              # 4 chunks: sheet 1 = chunk 0, sheet 2 = chunks 1+2, sheet 3 = chunk 3
assert _r.page_count(Lf) == 3
assert [len(c) for _, c in _r.panel_chunks(Lf, pn, 1)] == [cap, cap]
assert [len(c) for _, c in _r.panel_chunks(Lf, pn, 2)] == [1]
print("front-only second sheet: all checks passed")

# --- drawing every sheet must work, also when a later sheet holds a single front (regression)
import cairo as _cairo
for n in (100, 150, 200):
    Ld = _Lb(kind="standard"); Ld.entries = [_E(f"f{i}") for i in range(n)]
    for pg in range(_r.page_count(Ld)):
        _r.draw_label(_cairo.Context(_cairo.ImageSurface(_cairo.FORMAT_RGB24, 850, 1100)), Ld, pg)
print("draw every sheet: all checks passed")
