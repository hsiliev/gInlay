"""Dev check: render a label to PNG (not an app feature).
usage: render_png.py out.png [scan_dir] [standard|slimline|circular]"""
import sys, cairo
from ginlay.model import Label, Item
from ginlay.render import draw_label, PAGE
from ginlay.scan import scan_into

out = sys.argv[1]
scan = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] != "-" else None
kind = sys.argv[3] if len(sys.argv) > 3 else "standard"
L = Label(kind=kind, spine_text="Backup", initials="AB", crop_marks=len(sys.argv) > 4)
if scan:
    scan_into(L, scan)
    L.spine_text = "Backup"
L.items.append(Item(kind="text", x=0.3, y=0.2, w=2, h=0.3, text="My Backup Disc", font="Sans Bold 14", color="#aa0000"))
dpi = 100
s = cairo.ImageSurface(cairo.FORMAT_RGB24, round(PAGE[0]/72*dpi), round(PAGE[1]/72*dpi))
cr = cairo.Context(s); cr.set_source_rgb(1,1,1); cr.paint(); cr.scale(dpi/72, dpi/72)
draw_label(cr, L); s.write_to_png(out)
print("ok", kind, len(L.entries), "entries")
