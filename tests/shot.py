"""Dev tool: screenshot the real window's pages. usage: shot.py out_prefix"""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile
import gi; gi.require_version("Gtk", "3.0"); gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio
from ginlay.app import App, Window
sys.path.insert(0, os.path.dirname(__file__))

def pump(ms=400):
    end = GLib.get_monotonic_time() + ms * 1000
    while GLib.get_monotonic_time() < end:
        Gtk.main_iteration_do(False)

def grab(win, path):
    pump(500); w = win.get_window()
    pb = Gdk.pixbuf_get_from_window(w, 0, 0, w.get_width(), w.get_height()); pb.savev(path, "png", [], [])

class T(App):
    def __init__(self):
        super().__init__(); self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        win = Window(self); win.resize(int(os.environ.get("W", 1100)), int(os.environ.get("H", 740))); win.present(); grab(win, sys.argv[1] + "_ready.png")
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
