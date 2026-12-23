"""Dev check: the parts of the window that sit behind dialogs, menus and drives. Modal dialogs are
answered by stand-ins. Needs a display."""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile, time
os.environ["GINLAY_CONFIG"] = tempfile.mkdtemp()   # never touch the real preferences
import cairo
import gi
gi.require_version("Gtk", "3.0"); gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, Gio
from ginlay import drives
from ginlay.app import App, Window
from ginlay.dialogs import EntriesDialog, EntryDialog, TextDialog
from ginlay.model import Entry, Item

OK, CANCEL, APPLY = Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL, Gtk.ResponseType.APPLY
fails, errors = [], []


def check(name, cond, info=""):
    if not cond:
        fails.append(f"{name} {info}")


def pump(until=lambda: True, limit=5.0):
    end = time.time() + limit
    while time.time() < end:
        while Gtk.events_pending() and time.time() < end:
            Gtk.main_iteration_do(False)
        if until():
            return
        time.sleep(0.01)


class answering:
    """Inside the block, dialogs of `cls` answer with the given responses; `fill` edits them first."""
    def __init__(self, cls, *responses, fill=lambda d: None, filename=None):
        self.cls, self.responses, self.fill, self.filename = cls, list(responses), fill, filename

    def __enter__(self):
        self.old = {n: self.cls.__dict__.get(n) for n in ("run", "get_filename")}
        def run(dialog):
            self.fill(dialog)
            response = self.responses.pop(0)
            dialog.response(response)
            return response
        self.cls.run = run
        if self.filename:
            self.cls.get_filename = lambda d: self.filename

    def __exit__(self, *_):
        for name, value in self.old.items():
            if value is not None:
                setattr(self.cls, name, value)
            elif name in self.cls.__dict__:
                delattr(self.cls, name)


class Ev:
    def __init__(s, x=0, y=0, button=1, type=Gdk.EventType.BUTTON_PRESS, state=0, keyval=0):
        s.x, s.y, s.button, s.type, s.state, s.keyval = x, y, button, type, state, keyval


def entries_checks(win):
    win.label.entries = [Entry("a"), Entry("d", True), Entry("in", depth=1), Entry("z")]
    dlg = EntriesDialog(win)
    named = lambda name: lambda d: d.name.set_text(name)
    with answering(EntryDialog, OK, fill=named("first")):
        dlg.on_add()                                   # nothing selected: goes to the end
    check("add_at_end", [e.name for e in win.label.entries][-1] == "first")
    dlg.tree.set_cursor(dlg.store[0].path)
    with answering(EntryDialog, OK, fill=named("after_a")):
        dlg.on_add()
    check("add_after_file", win.label.entries[1].name == "after_a" and win.label.entries[1].depth == 0)
    dlg.reload(2)                                      # the open folder "d"
    with answering(EntryDialog, OK, fill=named("child")):
        dlg.on_add()
    last = [e for e in win.label.entries if e.name == "child"][0]
    check("add_inside_open_folder", last.depth == 1 and [e.name for e in win.label.entries][3:5] == ["in", "child"],
          [(e.name, e.depth) for e in win.label.entries])
    n = len(win.label.entries)
    with answering(EntryDialog, CANCEL):
        dlg.on_add()
    check("add_cancel", len(win.label.entries) == n)
    dlg.reload(0)
    with answering(EntryDialog, OK, fill=named("renamed")):
        dlg.on_change()
    check("change", win.label.entries[0].name == "renamed")
    with answering(EntryDialog, CANCEL, fill=named("no")):
        dlg.on_change()
    check("change_cancel", win.label.entries[0].name == "renamed")
    dlg.tree.get_selection().unselect_all()
    dlg.on_change()
    check("change_nothing_selected", win.label.entries[0].name == "renamed")

    # drag and drop: the pointer is over row `path`
    dlg.show_all(); pump()
    rect = lambda row: dlg.tree.get_background_area(dlg.store[row].path)
    def over(row, lower):
        x, y = dlg.tree.convert_bin_window_to_widget_coords(20, rect(row).y + rect(row).height * (3 if lower else 1) // 4)
        return x, y
    dlg.drag_index = 0
    after = dlg._drop_target(*over(1, True))
    before = dlg._drop_target(*over(1, False))
    check("drop_target", after and before and after[:2] == (1, True) and before[:2] == (1, False), (after, before))
    check("no_drop_on_itself", dlg._drop_target(*over(0, True)) is None)
    check("no_drop_off_the_list", dlg._drop_target(5, 5000) is None)
    status = []
    real = Gdk.drag_status
    Gdk.drag_status = lambda _ctx, action, _t: status.append(action)
    try:
        dlg.on_drag_motion(dlg.tree, None, *over(1, True), 0)
        dlg.on_drag_motion(dlg.tree, None, *over(1, False), 0)
        dlg.on_drag_motion(dlg.tree, None, *over(0, True), 0)
    finally:
        Gdk.drag_status = real
    check("drag_motion", status == [Gdk.DragAction.MOVE, Gdk.DragAction.MOVE, 0], status)
    dlg.destroy()


def item_checks(win):
    png = os.path.join(tempfile.mkdtemp(), "p.png")
    cairo.ImageSurface(cairo.FORMAT_ARGB32, 20, 10).write_to_png(png)
    win.label.items = []
    with answering(Gtk.FileChooserDialog, OK, filename=png):
        win.on_insert_image()
    check("image_chosen", len(win.label.items) == 1 and win.label.items[0].path == png)
    with answering(Gtk.FileChooserDialog, CANCEL, filename=png):
        win.on_insert_image()
    check("image_cancelled", len(win.label.items) == 1)

    typed = lambda d: d.view.get_buffer().set_text("typed")
    with answering(TextDialog, APPLY, OK, fill=typed):
        win.on_insert_text()
    check("text_inserted", [i.text for i in win.label.items][-1] == "typed" and len(win.label.items) == 2)
    with answering(TextDialog, CANCEL):
        win.on_insert_text()
    check("text_cancelled", len(win.label.items) == 2, len(win.label.items))

    # the context menu of each kind of item
    seen = []
    real = Gtk.Menu.popup_at_pointer
    Gtk.Menu.popup_at_pointer = lambda menu, _ev: seen.append(menu)
    try:
        image, text = win.label.items
        def choose(item, title):
            win.selected = item
            win.popup_menu(Ev())
            entry = {m.get_label(): m for m in seen[-1].get_children()}
            entry[title].activate()
            return list(entry)
        titles = choose(image, "Make background")
        check("image_menu", "Effects…" in titles and "Edit text…" not in titles and image.background, titles)
        choose(win.label.items[0], "Remove background")
        check("remove_background", not win.label.items[0].background)
        titles = choose(win.label.items[1], "Place below the text")
        check("text_menu", "Edit text…" in titles and "Effects…" not in titles and win.label.items[1].layer == "below", titles)
        choose(win.label.items[1], "Place above the text")
        choose(win.label.items[0], "Bring to front")
        check("to_front", win.label.items[-1].kind == "image")
        choose(win.label.items[-1], "Center on label")
        with answering(TextDialog, OK, fill=lambda d: d.view.get_buffer().set_text("edited")):
            choose(win.label.items[0], "Edit text…")
        check("edit_text", win.label.items[0].text == "edited")
        choose(win.label.items[-1], "Delete")
        check("menu_delete", len(win.label.items) == 1)
    finally:
        Gtk.Menu.popup_at_pointer = real

    # keys on the selected item
    it = win.label.items[0]
    win.selected = it
    x, y = it.x, it.y
    for key, dx, dy in ((Gdk.KEY_Left, -1, 0), (Gdk.KEY_Up, 0, -1), (Gdk.KEY_Down, 0, 1), (Gdk.KEY_Right, 1, 0)):
        x0, y0 = it.x, it.y
        check("key", win.on_key(win.area, Ev(keyval=key)) and abs(it.x - x0 - dx / 96) < 1e-9 and abs(it.y - y0 - dy / 96) < 1e-9, key)
    check("other_key", not win.on_key(win.area, Ev(keyval=Gdk.KEY_a)))
    check("escape", win.on_key(win.area, Ev(keyval=Gdk.KEY_Escape)) and win.selected is None)
    check("key_without_selection", not win.on_key(win.area, Ev(keyval=Gdk.KEY_Left)))
    win.selected = it
    check("backspace", win.on_key(win.area, Ev(keyval=Gdk.KEY_BackSpace)) and not win.label.items)


def file_checks(win):
    path = os.path.join(tempfile.mkdtemp(), "x.ginlay")
    win.path = None
    with answering(Gtk.FileChooserDialog, CANCEL, filename=path):
        win.on_save()
    check("save_cancelled", win.path is None and not os.path.exists(path))
    with answering(Gtk.FileChooserDialog, OK, filename=path):
        win.on_save()
    check("save_new", win.path == path and os.path.getsize(path) > 0)
    win.path = os.path.join(path, "not", "a", "folder")
    errors.clear()
    win.on_save()
    check("save_fails", errors and errors[0].startswith("Cannot save"), errors)


def source_checks(win):
    folder = tempfile.mkdtemp()
    open(os.path.join(folder, "f.txt"), "w").close()
    done = lambda: not win.busy
    win.folder = None
    real = drives.list_drives, drives.inspect, drives.mount
    drives.list_drives = lambda: [drives.Drive("/dev/sr9", "Fake")]
    media = [drives.Media("data", "DISC", folder)]
    drives.inspect = lambda _d: media[0]
    drives.mount = lambda _d, _c=None: folder
    try:
        win.on_new(); pump()
        combo = win.source_combos[0]
        with answering(Gtk.FileChooserDialog, CANCEL, filename=folder):
            combo.set_active_id("choose")
        check("choose_cancelled", combo.get_active_id() == "dev:/dev/sr9" and win.folder is None, combo.get_active_id())
        with answering(Gtk.FileChooserDialog, OK, filename=folder):
            combo.set_active_id("choose")
        check("folder_chosen", combo.get_active_id() == "folder" and win.folder == folder)
        win.on_scan(); pump(done)
        check("scan_folder", [e.name for e in win.label.entries] == ["f.txt"])
        win.busy = True; win.on_scan(); win.busy = False
        check("scan_ignored_while_busy", done())

        win.on_new(); pump(); win.set_source("dev:/dev/sr9")
        win.on_scan(); pump(done)
        check("scan_drive", [e.name for e in win.label.entries] == ["f.txt"] and win.label.spine_text == "DISC",
              (win.label.spine_text, errors))
        for kind, mount, message in (("none", "", "no disc"), ("audio", "", "Audio CDs")):
            media[0] = drives.Media(kind, "", mount)
            win.on_new(); pump(); errors.clear()
            win.set_source("dev:/dev/sr9"); win.on_scan(); pump(done)
            check("drive_" + kind, errors and message in errors[0] and not win.label.entries, errors)
        media[0] = drives.Media("data")                # not mounted yet: it gets mounted
        win.on_new(); pump(); win.set_source("dev:/dev/sr9"); win.on_scan(); pump(done)
        check("scan_mounts", [e.name for e in win.label.entries] == ["f.txt"])

        win.on_new(); pump(); win.folder, win._source_id = None, None
        with answering(Gtk.FileChooserDialog, CANCEL, filename=folder):
            win.on_scan()
        check("scan_nothing_chosen", done() and not win.label.entries)
        with answering(Gtk.FileChooserDialog, OK, filename=folder):
            win.on_scan()
        pump(done)
        check("scan_asks_for_folder", [e.name for e in win.label.entries] == ["f.txt"] and win.folder == folder)
    finally:
        drives.list_drives, drives.inspect, drives.mount = real


class T(App):
    def __init__(self):
        super().__init__()
        self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)

    def do_activate(self):
        win = Window(self)
        win.error = errors.append
        try:
            win.show_editor(); pump()
            for part in (entries_checks, item_checks, file_checks, source_checks):
                part(win)
        except Exception:
            import traceback
            traceback.print_exc(); fails.append("EXCEPTION")
        fails.append(None)        # marks that the checks ran
        self.quit()


T().run([])
ran = None in fails
problems = [f for f in fails if f]
print("ui: all checks passed" if ran and not problems else f"FAILS: {problems} ran={ran}")
sys.exit(0 if ran and not problems else 1)
