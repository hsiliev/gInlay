"""The app icon ships inside the package and loads as an image. Run: PYTHONPATH=. python3 tests/test_icon.py"""
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
from ginlay import app

assert app.ICON_PATH.endswith("org.ginlay.GInlay.svg"), app.ICON_PATH
pb = GdkPixbuf.Pixbuf.new_from_file_at_size(app.ICON_PATH, 64, 64)
assert (pb.get_width(), pb.get_height()) == (64, 64)
print("icon: all checks passed")
