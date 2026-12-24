"""Dev check: the parts of the window that sit behind dialogs, menus and drives. Modal dialogs are
answered by stand-ins. Needs a display."""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile, time
os.environ["GINLAY_CONFIG"] = tempfile.mkdtemp()   # never touch the real preferences
import cairo
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, Gio, GLib, GObject
from ginlay import drives
from ginlay.app import App, Window
from ginlay.dialogs import Dragged, EntriesDialog, EntryDialog, TextDialog
from ginlay.model import Entry, Item

OK, CANCEL, APPLY = "OK", "Cancel", "Apply"
CONTEXT = GLib.MainContext.default()
fails, errors = [], []


def check(name, cond, info=""):
    if not cond:
        fails.append(f"{name} {info}")


def pump(until=lambda: True, limit=5.0):
    end = time.time() + limit
    while time.time() < end:
        while CONTEXT.iteration(False) and time.time() < end:
            pass
        if until():
            return
        time.sleep(0.01)


def press(dialog, title):
    """Click the button with this title in a dialog."""
    button = dialog.buttons.get_first_child()
    while button.get_label() != title:
        button = button.get_next_sibling()
    button.emit("clicked")


def answer(dialog, *titles, fill=lambda d: None):
    fill(dialog)
    for title in titles:
        press(dialog, title)


class choosing:
    """Inside the block file dialogs answer at once with `path`; None means dismissed."""
    KINDS = ("open", "save", "select_folder")

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.old = {n: getattr(Gtk.FileDialog, n) for k in self.KINDS for n in (k, k + "_finish")}
        path = self.path

        def finish(_dialog, _result):
            if path is None:
                raise GLib.Error("dismissed")
            return Gio.File.new_for_path(path)
        for kind in self.KINDS:
            setattr(Gtk.FileDialog, kind, lambda dlg, _parent, _cancel, done: done(dlg, None))
            setattr(Gtk.FileDialog, kind + "_finish", finish)

    def __exit__(self, *_):
        for name, value in self.old.items():
            setattr(Gtk.FileDialog, name, value)


def entries_checks(win):
    win.label.entries = [Entry("a"), Entry("d", True), Entry("in", depth=1), Entry("z")]
    dlg = EntriesDialog(win)
    named = lambda name: lambda d: d.name.set_text(name)
    answer(dlg.on_add(), OK, fill=named("first"))      # nothing selected: goes to the end
    check("add_at_end", [e.name for e in win.label.entries][-1] == "first")
    dlg.select(0)
    answer(dlg.on_add(), OK, fill=named("after_a"))
    check("add_after_file", win.label.entries[1].name == "after_a" and win.label.entries[1].depth == 0)
    dlg.reload(2)                                      # the open folder "d"
    answer(dlg.on_add(), OK, fill=named("child"))
    last = [e for e in win.label.entries if e.name == "child"][0]
    check("add_inside_open_folder", last.depth == 1 and [e.name for e in win.label.entries][3:5] == ["in", "child"],
          [(e.name, e.depth) for e in win.label.entries])
    n = len(win.label.entries)
    answer(dlg.on_add(), CANCEL)
    check("add_cancel", len(win.label.entries) == n)
    dlg.reload(0)
    undo = len(win.undo_stack)
    answer(dlg.on_change(), OK, fill=named("renamed"))
    check("change", win.label.entries[0].name == "renamed" and len(win.undo_stack) == undo + 1)
    check("change_shown", dlg.rows()[0].entry.name == "renamed")
    answer(dlg.on_change(), CANCEL, fill=named("no"))
    check("change_cancel", win.label.entries[0].name == "renamed")
    closing = dlg.on_change()
    closing.name.set_text("no")
    closing.close(); pump()
    check("close_is_cancel", win.label.entries[0].name == "renamed")
    dlg.select(None)
    check("change_nothing_selected", dlg.on_change() is None and dlg.selected() is None)

    # arrow keys open and close the selected folder
    folder = [e.name for e in win.label.entries].index("d")
    dlg.select(folder)
    check("left_closes", dlg.on_key(Gdk.KEY_Left) and not win.label.entries[folder].open)
    check("left_again_ignored", not dlg.on_key(Gdk.KEY_Left))
    check("right_opens", dlg.on_key(Gdk.KEY_Right) and win.label.entries[folder].open)
    check("other_key_ignored", not dlg.on_key(Gdk.KEY_a))

    # drag and drop: the pointer is over a cell of row `target`
    pump(limit=0.3)
    cells = []
    def find(w):
        if isinstance(w, Gtk.Box) and w.get_parent() is not None and w.get_parent().get_css_name() == "cell":
            cells.append(w)
        c = w.get_first_child()
        while c:
            find(c); c = c.get_next_sibling()
    find(dlg.view)
    check("cells_realized", len(cells) >= 4, len(cells))
    cell = cells[0]
    row = cell.get_parent().get_parent()
    low, high, held = cell.get_height() * 3 // 4, cell.get_height() // 4, Dragged(0)
    after, before = dlg.drop_place(cell, held, 1, low), dlg.drop_place(cell, held, 1, high)
    check("drop_target", after == (0, True) and before == (0, False), (after, before))
    check("no_drop_on_itself", dlg.drop_place(cell, held, 0, low) is None)
    check("no_drop_of_nothing", dlg.drop_place(cell, None, 1, low) is None)
    move = Gdk.DragAction.MOVE
    check("drag_motion_below", dlg.on_drag_motion(cell, held, 1, low) == move and row.has_css_class("drop-below"))
    check("drag_motion_above", dlg.on_drag_motion(cell, held, 1, high) == move and row.has_css_class("drop-above")
          and not row.has_css_class("drop-below"))
    check("drag_motion_refused", dlg.on_drag_motion(cell, held, 0, low) == 0 and not row.has_css_class("drop-above"))
    names = [e.name for e in win.label.entries]
    check("drop_refused", not dlg.on_drop(cell, held, 0, low) and [e.name for e in win.label.entries] == names)
    check("drop", dlg.on_drop(cell, held, 1, low) and [e.name for e in win.label.entries][:2] == [names[1], names[0]],
          [e.name for e in win.label.entries])
    dlg.destroy()


def item_checks(win):
    png = os.path.join(tempfile.mkdtemp(), "p.png")
    cairo.ImageSurface(cairo.FORMAT_ARGB32, 20, 10).write_to_png(png)
    win.label.items = []
    with choosing(png):
        win.on_insert_image()
    check("image_chosen", len(win.label.items) == 1 and win.label.items[0].path == png)
    with choosing(None):
        win.on_insert_image()
    check("image_cancelled", len(win.label.items) == 1)

    typed = lambda d: d.view.get_buffer().set_text("typed")
    answer(win.on_insert_text(), APPLY, OK, fill=typed)
    check("text_inserted", [i.text for i in win.label.items][-1] == "typed" and len(win.label.items) == 2)
    answer(win.on_insert_text(), CANCEL)
    check("text_cancelled", len(win.label.items) == 2, len(win.label.items))

    # the context menu of each kind of item
    def choose(item, title):
        win.selected = item
        rows = dict(win.item_commands(item))
        result = rows[title]()
        return list(rows), result
    image, text = win.label.items
    titles, _ = choose(image, "Make background")
    check("image_menu", "Effects…" in titles and "Edit text…" not in titles and image.background, titles)
    choose(win.label.items[0], "Remove background")
    check("remove_background", not win.label.items[0].background)
    titles, _ = choose(win.label.items[1], "Place below the text")
    check("text_menu", "Edit text…" in titles and "Effects…" not in titles and win.label.items[1].layer == "below", titles)
    choose(win.label.items[1], "Place above the text")
    choose(win.label.items[0], "Bring to front")
    check("to_front", win.label.items[-1].kind == "image")
    choose(win.label.items[-1], "Center on label")
    _, dialog = choose(win.label.items[0], "Edit text…")
    answer(dialog, OK, fill=lambda d: d.view.get_buffer().set_text("edited"))
    check("edit_text", win.label.items[0].text == "edited")
    choose(win.label.items[-1], "Delete")
    check("menu_delete", len(win.label.items) == 1)

    # the menu opens on the preview and its rows are wired to the commands
    win.selected = win.label.items[0]
    menu = win.popup_menu(10, 10); pump()
    check("menu_opens", menu.get_parent() is win.area and menu.get_menu_model().get_n_items() == 5)
    layer = win.label.items[0].layer
    win.area.activate_action("item.2" if win.label.items[0].kind == "text" else "item.1", None)
    check("menu_row_runs", win.label.items[0].layer != layer)
    menu.popdown(); pump(limit=0.3)
    check("menu_goes_away", menu.get_parent() is None)

    # keys on the selected item
    it = win.label.items[0]
    win.selected = it
    for key, dx, dy in ((Gdk.KEY_Left, -1, 0), (Gdk.KEY_Up, 0, -1), (Gdk.KEY_Down, 0, 1), (Gdk.KEY_Right, 1, 0)):
        x0, y0 = it.x, it.y
        check("key", win.on_key(key) and abs(it.x - x0 - dx / 96) < 1e-9 and abs(it.y - y0 - dy / 96) < 1e-9, key)
    check("other_key", not win.on_key(Gdk.KEY_a))
    check("escape", win.on_key(Gdk.KEY_Escape) and win.selected is None)
    check("key_without_selection", not win.on_key(Gdk.KEY_Left))
    win.selected = it
    check("backspace", win.on_key(Gdk.KEY_BackSpace) and not win.label.items)


def file_checks(win):
    path = os.path.join(tempfile.mkdtemp(), "x.ginlay")
    win.path = None
    with choosing(None):
        win.on_save()
    check("save_cancelled", win.path is None and not os.path.exists(path))
    with choosing(path):
        win.on_save()
    check("save_new", win.path == path and os.path.getsize(path) > 0)
    win.path = os.path.join(path, "not", "a", "folder")
    errors.clear()
    win.on_save()
    check("save_fails", errors and errors[0].startswith("Cannot save"), errors)
    other = os.path.join(tempfile.mkdtemp(), "y.ginlay")
    win.on_new(); pump()
    with choosing(path):
        win.on_open()
    check("open_chosen", win.path == path)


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
        chosen = lambda: win.actions["source"].get_state().get_string()
        # opening the menu takes the focus and gives it back, which looks for drives again: the menu must survive
        menu = win.source_button.get_menu_model()
        win.reload_drives()
        check("menu_survives_reload", win.source_button.get_menu_model() == menu)
        pick = lambda sid: win.activate_action("win.source", GLib.Variant("s", sid))
        with choosing(None):
            pick("choose")
        check("choose_cancelled", chosen() == "dev:/dev/sr9" and win.folder is None, chosen())
        with choosing(folder):
            pick("choose")
        check("folder_chosen", chosen() == "folder" and win.folder == folder)
        pick("dev:/dev/sr9")
        check("drive_picked", win._source_id == "dev:/dev/sr9" and win.source_button.get_label().startswith("Fake"))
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
        with choosing(None):
            win.on_scan()
        check("scan_nothing_chosen", done() and not win.label.entries)
        with choosing(folder):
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
            win.present(); win.show_editor(); pump()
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
