"""Labels are laid out and printed on A4. Run: PYTHONPATH=. python3 tests/test_page.py"""
import scratch  # noqa: F401 - removes temporary files at exit
import os, re, tempfile, types, zlib
os.environ["LC_ALL"] = os.environ["LC_PAPER"] = "en_US.UTF-8"    # a US Letter locale must not change the paper
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from ginlay.app import Window
from ginlay.model import Label
from ginlay.render import build_panels, PAGE

A4 = (595.28, 841.89)   # points


def close(a, b):
    return all(abs(x - y) < 1 for x, y in zip(a, b))


def press_print(dialog, settings=None):
    """Press Print with `dialog(op, run)` standing in for the print dialog. Returns the window afterwards."""
    win = types.SimpleNamespace(label=Label(), print_settings=settings, errors=[])
    win.error = win.errors.append
    real_run = Gtk.PrintOperation.run
    Gtk.PrintOperation.run = lambda op, _action, _parent: dialog(op, real_run)
    try:
        Window.on_print(win)
    finally:
        Gtk.PrintOperation.run = real_run
    return win


def printed():
    """Print to a PDF: (paper size of the file, where the drawing origin sits on the paper)."""
    out = os.path.join(tempfile.mkdtemp(), "out.pdf")
    origin = []

    def export(op, run):
        op.set_export_filename(out)
        op.connect("draw-page", lambda _o, ctx, _n: origin.append(tuple(ctx.get_cairo_context().get_matrix())[4:]))
        return run(op, Gtk.PrintOperationAction.EXPORT, None)

    press_print(export)
    pdf = open(out, "rb").read()
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            pdf += zlib.decompressobj().decompress(stream)
        except zlib.error:
            pass
    box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", pdf)
    return (float(box[1]), float(box[2])), origin[0]


assert close(PAGE, A4), PAGE
for kind in ("standard", "circular"):
    p = build_panels(Label(kind=kind))[0]
    assert abs(p.x + p.w / 2 - A4[0] / 2) < 1, (kind, "not centred", p.x + p.w / 2)
for kind in ("standard", "slimline", "circular"):
    for p in build_panels(Label(kind=kind)):
        assert p.x >= 0 and p.y >= 0 and p.x + p.w <= A4[0] and p.y + p.h <= A4[1], (kind, p.name, "off the page")
size, origin = printed()
assert close(size, A4), ("printed on", size)
assert close(origin, (0, 0)), ("label offsets are not measured from the paper corner", origin)

# the chosen printer settings are kept for next time; a cancelled dialog keeps the old ones
kept = press_print(lambda op, _run: (op.set_print_settings(Gtk.PrintSettings()), Gtk.PrintOperationResult.APPLY)[1])
assert kept.print_settings is not None and not kept.errors
old = Gtk.PrintSettings()
cancelled = press_print(lambda _op, _run: Gtk.PrintOperationResult.CANCEL, old)
assert cancelled.print_settings is old and not cancelled.errors
failed = press_print(lambda _op, _run: Gtk.PrintOperationResult.ERROR)
assert failed.errors == ["Printing failed."], failed.errors
print("page: all checks passed")
