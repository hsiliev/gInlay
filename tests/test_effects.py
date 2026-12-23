"""Image effects (pixel-exact). Run: PYTHONPATH=. python3 tests/test_effects.py"""
import scratch  # noqa: F401 - removes temporary files at exit
import os, tempfile
from PIL import Image
from ginlay.model import Item, Label, Entry
from ginlay.render import effects_surface, has_effects

d = tempfile.mkdtemp(); png = os.path.join(d, "t.png")
im = Image.new("RGBA", (4, 2), (255, 0, 0, 255))            # left 2 columns red, right 2 blue, 4x2
for x in (2, 3):
    for y in (0, 1): im.putpixel((x, y), (0, 0, 255, 255))
im.save(png)

def px(surf, x, y):                                          # returns (r, g, b, a) from premultiplied BGRA
    b, g, r, a = bytes(surf.get_data())[y * surf.get_stride() + x * 4:][:4]
    return r, g, b, a

assert not has_effects(Item(kind="image", path=png))
s = effects_surface(Item(kind="image", path=png, flip_h=True))
assert (s.get_width(), s.get_height()) == (4, 2) and px(s, 0, 0) == (0, 0, 255, 255) and px(s, 3, 0) == (255, 0, 0, 255)
s = effects_surface(Item(kind="image", path=png, turn=90))   # clockwise: 4x2 -> 2x4, left column becomes top rows
assert (s.get_width(), s.get_height()) == (2, 4) and px(s, 0, 0) == (255, 0, 0, 255) and px(s, 0, 3) == (0, 0, 255, 255), (px(s,0,0), px(s,0,3))
s = effects_surface(Item(kind="image", path=png, flip_v=True, turn=180))
assert px(s, 0, 0) == (0, 0, 255, 255) and px(s, 3, 0) == (255, 0, 0, 255)   # flip_v then 180 == flip_h
gp = os.path.join(d, "g.png"); g = Image.new("RGBA", (2, 1), (100, 100, 100, 255)); g.putpixel((1, 0), (200, 200, 200, 255)); g.save(gp)
near = lambda a, b: abs(a - b) <= 2
assert near(px(effects_surface(Item(kind="image", path=gp, brightness=0.5)), 0, 0)[0], 150)     # 100 * 1.5
assert near(px(effects_surface(Item(kind="image", path=gp, brightness=-0.5)), 0, 0)[0], 50)     # 100 * 0.5
s = effects_surface(Item(kind="image", path=gp, contrast=1.0))                                  # factor 2 around mean 150
assert near(px(s, 0, 0)[0], 50) and near(px(s, 1, 0)[0], 250), (px(s, 0, 0), px(s, 1, 0))
s = effects_surface(Item(kind="image", path=gp, contrast=-1.0))                                 # factor 0: flat mean grey
assert near(px(s, 0, 0)[0], 150) and near(px(s, 1, 0)[0], 150)
s = effects_surface(Item(kind="image", path=png, blur=1.0))
assert 0 < px(s, 1, 0)[2] < 255 and px(s, 1, 0)[0] < 255                            # edge between red and blue is mixed
assert effects_surface(Item(kind="image", path="/nonexistent.png", flip_h=True)) is None   # unreadable -> fallback

# transparency stays premultiplied-correct
tp = os.path.join(d, "a.png"); Image.new("RGBA", (1, 1), (255, 255, 255, 128)).save(tp)
r, g, b, a = px(effects_surface(Item(kind="image", path=tp, flip_h=True)), 0, 0)
assert a == 128 and 127 <= r <= 129, (r, g, b, a)

print("effects: all checks passed")
