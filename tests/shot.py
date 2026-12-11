"""Dev tool: screenshot the real window's pages. usage: shot.py out_prefix"""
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
        root = os.path.join(tempfile.mkdtemp(), "Backup 2026"); os.makedirs(root + "/photos/trip")
        for n, sz in (("notes.txt", 2000), ("photos/a.jpg", 3_000_000), ("photos/trip/b.jpg", 2_000_000), ("report.pdf", 450_000)):
            open(os.path.join(root, n), "wb").write(b"x" * sz)
        win.do_scan(root); win.label.initials = "BK"; grab(win, sys.argv[1] + "_editor.png")
        self.quit()
T().run([])
