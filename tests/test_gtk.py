"""The app runs on GTK 4 and the package asks for it. Run: PYTHONPATH=. python3 tests/test_gtk.py"""
import os
from ginlay import app

assert app.Gtk.get_major_version() == 4, app.Gtk.get_major_version()
control = open(os.path.join(os.path.dirname(__file__), "..", "packaging", "control")).read()
depends = next(line for line in control.splitlines() if line.startswith("Depends:"))
assert "gir1.2-gtk-4.0 (>= 4.22)" in depends and "gtk-3" not in depends, depends
print("gtk: all checks passed")
