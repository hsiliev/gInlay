"""Dev tool: screenshot the real window's pages. usage: shot.py out_prefix"""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile
import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, GLib, Gio
from ginlay.app import App, Window
sys.path.insert(0, os.path.dirname(__file__))

def pump(ms=1500):
    end = GLib.get_monotonic_time() + ms * 1000
    while GLib.get_monotonic_time() < end:
        GLib.MainContext.default().iteration(False)

def grab(win, path):
    pump()
    w, h = win.get_width(), win.get_height()
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(win).snapshot(snapshot, w, h)
    win.get_native().get_renderer().render_texture(snapshot.to_node(), None).save_to_png(path)

class T(App):
    def __init__(self):
        super().__init__(); self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        Gtk.Settings.get_default().set_property("gtk-enable-animations", False)
        win = Window(self); win.set_default_size(int(os.environ.get("W", 1100)), int(os.environ.get("H", 740))); win.present(); grab(win, sys.argv[1] + "_ready.png")
        root = os.path.join(tempfile.mkdtemp(), "Holiday Backup 2026")
        files = (("Photos/Italy/IMG_0001.jpg", 3_200_000), ("Photos/Italy/IMG_0002.jpg", 2_900_000),
                 ("Photos/Italy/IMG_0003.jpg", 3_100_000), ("Photos/Norway/fjord.jpg", 4_000_000),
                 ("Photos/Norway/aurora.jpg", 3_600_000), ("Videos/boat_trip.mp4", 220_000_000),
                 ("Videos/sunset.mp4", 90_000_000), ("Documents/itinerary.pdf", 450_000),
                 ("Documents/tickets.pdf", 380_000), ("Documents/budget.ods", 52_000),
                 ("Music/playlist.m3u", 2_000), ("notes.txt", 2_000), ("README.md", 1_200))
        for n, sz in files:
            os.makedirs(os.path.dirname(os.path.join(root, n)), exist_ok=True)
            open(os.path.join(root, n), "wb").truncate(sz)   # sparse: real size, no disk use
        win.do_scan(root); win.label.initials = "BK"; grab(win, sys.argv[1] + "_editor.png")
        self.quit()
T().run([])
