"""Crop marks must never touch or enter a label. Run: PYTHONPATH=. python3 tests/test_cropmarks.py"""
from ginlay.model import Label
from ginlay import render as r

class Rec:
    """Stand-in for a Cairo context that records the line segments that get drawn."""
    def __init__(self): self.segs, self._p = [], None
    def move_to(self, x, y): self._p = (x, y)
    def line_to(self, x, y): self.segs.append((self._p, (x, y))); self._p = (x, y)
    def stroke(self): pass

def marks(label):
    rec = Rec(); panels = r.build_panels(label)
    if label.kind == "standard":
        shapes = [(p.x, p.y, p.w, p.h) for p in panels]
        for s in shapes: r._crop_rect(rec, *s, shapes)
    else:
        f = label.fmt; x0, y0 = f.x * r.PT, f.y * r.PT
        box = (x0, y0, (f.body_width + f.slim_foldover + f.spine_width + f.slim_foldunder + f.fat_foldunder) * r.PT, f.body_height * r.PT)
        r._crop_rect(rec, *box, [box]); shapes = [box]
    return rec.segs, shapes

def touches(seg, shape, margin=0.0):
    (x0, y0), (x1, y1) = seg; x, y, w, h = shape
    lo_x, hi_x, lo_y, hi_y = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    return hi_x >= x - margin and lo_x <= x + w + margin and hi_y >= y - margin and lo_y <= y + h + margin

for kind in ("standard", "slimline"):
    L = Label(kind=kind, crop_marks=True)
    segs, shapes = marks(L)
    assert segs, kind
    bad = [s for s in segs if any(touches(s, sh) for sh in shapes)]
    assert not bad, (kind, bad)                                   # nothing on or inside any label
    print(kind, len(segs), "marks, none inside a label")

# standard case: exactly the 12 outer marks remain (4 inner marks at the back/front seam are gone)
segs, _ = marks(Label(kind="standard", crop_marks=True)); assert len(segs) == 12, len(segs)
# slimline keeps all 8
segs, _ = marks(Label(kind="slimline", crop_marks=True)); assert len(segs) == 8, len(segs)
# at the seam between back and front, no mark may lie within the width of either label
L = Label(kind="standard", crop_marks=True); back, front = r.build_panels(L); seam = back.y + back.h
segs, _ = marks(L)
for (x0, y0), (x1, y1) in segs:
    if y0 == y1 == seam:                                   # horizontal mark on the seam line
        for lab in (back, front):
            assert max(x0, x1) <= lab.x or min(x0, x1) >= lab.x + lab.w, ("seam mark over a label", x0, x1)
# the front's own top corners keep no marks (they would point into the back label)
assert not [s for s in segs if s[0][0] == s[1][0] and front.x - 3 <= s[0][0] <= front.x + 3 and min(s[0][1], s[1][1]) < seam]
# the clipping helper itself
assert r._outside(0, 10, [(2, 4), (6, 8)]) == [(0, 2), (4, 6), (8, 10)]
assert r._outside(0, 10, [(-5, 15)]) == [] and r._outside(0, 10, []) == [(0, 10)]
print("crop marks: all checks passed")
