"""Dev check: the parts of the window that sit behind dialogs, menus and drives. Modal dialogs are
answered by stand-ins. Needs a display."""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile, time, types
os.environ["GINLAY_CONFIG"] = tempfile.mkdtemp()   # never touch the real preferences
import cairo
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, Gio, GLib, GObject
from ginlay import drives
from ginlay.app import App, Window
from ginlay.dialogs import Dialog, Dragged, EffectsDialog, EntriesDialog, EntryDialog, TextDialog
from ginlay.model import Entry, Item
from ginlay.render import build_panels, capacity, page_count
from ginlay.widgets import Choice, CommentEditor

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


def close(*pairs):
    return all(abs(a - b) < 1e-6 for a, b in pairs)


def mouse_checks(win):
    """Moving and resizing with the mouse, with and without Shift."""
    it = Item(text="box", x=2, y=2, w=2, h=1)
    win.label.items, win.selected, win.page = [it], None, 0
    draw = cairo.Context(cairo.ImageSurface(cairo.FORMAT_RGB24, 800, 1000))
    win.on_draw(win.area, draw, 800, 1000)
    px = lambda x, y: (win.offset[0] + x * win.scale * 72, win.offset[1] + y * win.scale * 72)
    check("item_edges", win.item_at(2, 2) is it and win.item_at(4, 3) is it and win.item_at(1.99, 2.5) is None
          and win.item_at(2.5, 3.01) is None and win.item_at(4.01, 2.5) is None and win.item_at(2.5, 1.99) is None)
    hs = 9 / (win.scale * 72)
    check("handle_area", win.in_handle(it, 4, 3) and win.in_handle(it, 4 - hs, 3 - hs)
          and not win.in_handle(it, 4 - hs * 1.1, 3) and not win.in_handle(it, 4, 3 - hs * 1.1)
          and not win.in_handle(it, 4.01, 3) and not win.in_handle(it, 4, 3.01))

    def drag(start, end, state=0):
        it.x, it.y, it.w, it.h = 2, 2, 2, 1
        win.on_press(*px(*start))
        win.on_motion(*px(*end), state)
        win.on_release()
    shift = Gdk.ModifierType.SHIFT_MASK
    n = len(win.undo_stack)
    drag((2.5, 2.5), (2.501, 2.5))
    check("tiny_move_ignored", it.x == 2 and len(win.undo_stack) == n)
    drag((2.5, 2.5), (3.5, 2.7), shift)
    check("shift_move_horizontal", close((it.x, 3), (it.y, 2)), (it.x, it.y))
    drag((2.5, 2.5), (2.7, 3.5), shift)
    check("shift_move_vertical", close((it.x, 2), (it.y, 3)), (it.x, it.y))
    drag((3.99, 2.99), (4.99, 3.19))
    check("resize_free", close((it.w, 3), (it.h, 1.2)), (it.w, it.h))
    drag((3.99, 2.99), (4.99, 3.19), shift)
    check("shift_resize_keeps_shape", close((it.w, 3), (it.h, 1.5)), (it.w, it.h))
    drag((3.99, 2.99), (0, 0))
    check("resize_minimum", close((it.w, 0.1), (it.h, 0.1)), (it.w, it.h))

    # the drag gesture reports offsets from where it started
    it.x, it.y, it.w, it.h = 2, 2, 2, 1
    x, y = px(2.5, 2.5)
    win.on_press(x, y)
    gesture = types.SimpleNamespace(get_start_point=lambda: (True, x, y), get_current_event_state=lambda: 0)
    win._on_drag_update(gesture, win.scale * 72, win.scale * 36)
    win.on_release()
    check("gesture_offsets", close((it.x, 3), (it.y, 2.5)), (it.x, it.y))

    tips = []
    tooltip = types.SimpleNamespace(set_text=tips.append)
    check("text_tooltip", win.on_query_tooltip(win.area, *px(it.x + 0.1, it.y + 0.1), False, tooltip)
          and tips[-1].endswith("double-click edits"), tips)
    it.kind = "image"
    win.on_query_tooltip(win.area, *px(it.x + 0.1, it.y + 0.1), False, tooltip)
    check("image_tooltip", tips[-1].endswith("right-click for more"), tips)


def placement_checks(win):
    """New and centred items sit in the middle of the first panel."""
    p = build_panels(win.label)[0]
    cx, cy = (p.x + p.w / 2) / 72, (p.y + p.h / 2) / 72
    centred = lambda it: close((it.x + it.w / 2, cx), (it.y + it.h / 2, cy))
    png = os.path.join(tempfile.mkdtemp(), "wide.png")
    cairo.ImageSurface(cairo.FORMAT_ARGB32, 960, 480).write_to_png(png)
    win.label.items = []
    win.insert_image(png)
    it = win.label.items[0]
    check("big_image_shrunk_and_centred", close((it.w, 3), (it.h, 1.5)) and centred(it), (it.x, it.y, it.w, it.h))
    errors.clear()
    win.insert_image(png + ".missing")
    check("unreadable_image", errors and errors[0].startswith("Cannot read image") and len(win.label.items) == 1, errors)
    answer(win.on_insert_text(), OK)
    check("text_centred", centred(win.label.items[-1]))
    it.x, it.y = p.x / 72, p.y / 72
    win.center_item(it)
    check("center_item", centred(it), (it.x, it.y))
    front = build_panels(win.label)[1]
    it.w, it.h = 1, 0.5
    it.x, it.y = front.x / 72 + 0.1, front.y / 72 + 0.1
    win.center_item(it)
    check("center_on_its_panel", close((it.y + it.h / 2, (front.y + front.h / 2) / 72)), it.y)
    check("layer_menu_text", "Place below the text" in dict(win.item_commands(it)))
    it.layer = "below"
    check("layer_menu_text_below", "Place above the text" in dict(win.item_commands(it)))


def sheet_checks(win):
    """Sheet navigation and what is enabled where."""
    win.show_editor()
    win.label.items, win.label.entries = [], [Entry(f"f{i}") for i in range(capacity(win.label) * 3)]
    win.page = 0
    win.refresh()
    pages = page_count(win.label)
    on = lambda name: win.actions[name].get_enabled()
    at = lambda: (win.sheet_label.get_text(), on("prev-sheet"), on("next-sheet"))
    check("first_sheet", pages > 1 and at() == (f"Sheet 1 of {pages}", False, True), at())
    win.activate_action("win.next-sheet", None)
    check("second_sheet", at() == (f"Sheet 2 of {pages}", True, pages > 2), at())
    win.activate_action("win.prev-sheet", None)
    win.go_page(-1)
    check("not_before_first", win.page == 0)
    win.go_page(99)
    check("not_after_last", win.page == pages - 1 and at()[2] is False, win.page)
    win.label.entries = []
    win.refresh()
    check("page_follows_content", win.page == 0 and at() == ("", False, False), at())


def focus_and_rescan_checks(win):
    looked = []
    win.reload_drives = lambda: looked.append(1)
    win.is_active = lambda: True
    win.stack.set_visible_child_name("ready")
    win.on_active_changed()
    check("looks_for_drives_on_focus", len(looked) == 1, len(looked))
    win.busy = True; win.on_active_changed(); win.busy = False
    win.stack.set_visible_child_name("editor"); win.on_active_changed()
    win.stack.set_visible_child_name("ready")
    win.is_active = lambda: False; win.on_active_changed()
    check("looks_for_drives_only_when_idle_on_start", len(looked) == 1, len(looked))
    del win.reload_drives, win.is_active

    scanned = []
    win.scan_path_async = scanned.append
    folder = tempfile.mkdtemp()
    win.label.root = ""
    win.c_folders.set_active(True)
    win.label.root = folder + "/gone"
    win.c_folders.set_active(False)
    win.label.root = folder
    win.busy = True; win.c_folders.set_active(True); win.busy = False
    win.c_folders.set_active(False)
    check("options_rescan_the_folder", scanned == [folder], scanned)
    del win.scan_path_async


def open_checks(win):
    path = os.path.join(tempfile.mkdtemp(), "o.ginlay")
    win.path = path
    win.label.spine_text = "Opened"
    win.save_to(path)
    win.on_new(); pump()
    app = win.get_application()
    app.do_open([Gio.File.new_for_path(path)], 1, "")
    check("open_from_command_line", win.label.spine_text == "Opened" and app.get_windows() == [win])
    App.do_activate(app)
    check("activate_reuses_window", app.get_windows() == [win])


def dialog_checks(win):
    answers = []
    d = Dialog(win, "t", True, answers.append)
    d.respond(True); d.close(); pump()
    d = Dialog(win, "t", True, answers.append)
    d.present(); d.close(); pump()
    check("answered_once", answers == [True, False], answers)

    check("unknown_choice_is_first", Choice([("a", "A"), ("b", "B")], "zz").get_key() == "a")

    it = Item(text="x")
    d = TextDialog(win, it)
    d.view.get_buffer().set_text("y" * 9000)
    d.accept()
    check("text_is_limited", len(it.text) == 8192, len(it.text))
    d = EffectsDialog(win, Item(kind="image", brightness=0.3, contrast=-0.4))
    check("effect_sliders", close((d.br.get_value(), 30), (d.co.get_value(), -40)))
    d.co.set_value(20)
    check("contrast_applied", close((d.item.contrast, 0.2), (d.item.brightness, 0.3)))
    d.destroy()

    # rows that did not change are kept, so the list does not jump
    win.label.entries = [Entry("a"), Entry("d", True), Entry("in", depth=1), Entry("z")]
    dlg = EntriesDialog(win)
    before = dlg.rows()
    dlg.toggle(1)
    after = dlg.rows()
    check("unchanged_rows_kept", [r.index for r in after] == [0, 1, 3] and after[0] is before[0] and after[2] is before[3])
    answer(dlg.on_add(), OK)                   # "z" is not selected any more, the closed folder is
    got = [(e.name, e.depth) for e in win.label.entries]
    check("add_after_closed_folder", got == [("a", 0), ("d", 0), ("in", 1), ("New file", 0), ("z", 0)], got)
    dlg.select(None)
    answer(dlg.on_add(), OK)
    check("added_at_end_is_selected", dlg.selected() == len(win.label.entries) - 1, dlg.selected())
    dlg.destroy()

    ce = CommentEditor()
    changes = []
    ce.connect("changed", lambda *_: changes.append(ce.get_text()))
    ce.set_text("abc %files% def")
    check("loading_reports_once", changes == ["abc %files% def"], changes)
    start, end = ce.buffer.get_start_iter(), ce.buffer.get_iter_at_offset(3)
    ce.buffer.select_range(start, end)
    ce.insert_macro("folders")
    check("macro_replaces_selection", ce.get_text() == "%folders% %files% def", ce.get_text())


class T(App):
    def __init__(self):
        super().__init__()
        self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)

    def do_activate(self):
        win = Window(self)
        win.error = errors.append
        try:
            win.present(); win.show_editor(); pump()
            for part in (entries_checks, item_checks, file_checks, source_checks, mouse_checks, placement_checks,
                         sheet_checks, focus_and_rescan_checks, dialog_checks, open_checks):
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
