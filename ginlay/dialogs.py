"""Editing dialogs. Each one edits the model live and asks the app to redraw.
None of them blocks: what should happen after a dialog is given to it as a callback."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from .model import Entry, Item  # noqa: E402
from .render import macro_values, measure_text_item  # noqa: E402
from .widgets import Choice, CommentEditor, icon_button, install_css, margins  # noqa: E402

ALIGNMENTS = [("left", "Left"), ("center", "Center"), ("right", "Right")]


def _color_button(spec: str, default="#000000"):
    rgba = Gdk.RGBA()
    rgba.parse(spec or default)
    return Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(), rgba=rgba)


def _form(rows, **props) -> Gtk.Grid:
    """A grid of label-left, control-right rows. A row without a title has only the control."""
    g = Gtk.Grid(column_spacing=8, **{"row_spacing": 6, **props})
    for r, (title, widget) in enumerate(rows):
        if title:
            g.attach(Gtk.Label(label=title, xalign=1), 0, r, 1, 1)
        g.attach(widget, 1, r, 1, 1)
    return g


class Dialog(Gtk.Window):
    """A window over its parent with a content box above a row of buttons. It is answered once:
    by a button, or with False by Escape or the title bar."""

    def __init__(self, parent, title: str, modal: bool, done=lambda ok: None):
        super().__init__(title=title, transient_for=parent, modal=modal, destroy_with_parent=True)
        self.done = done
        self.answered = False
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.buttons = Gtk.Box(spacing=6, halign=Gtk.Align.END, **margins(8))
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(self.body)
        outer.append(self.buttons)
        self.set_child(outer)
        escape = Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string("Escape"),
                              action=Gtk.NamedAction.new("window.close"))
        keys = Gtk.ShortcutController()
        keys.add_shortcut(escape)
        self.add_controller(keys)
        self.connect("close-request", self._on_close_request)

    def add_button(self, text: str, fn) -> None:
        b = Gtk.Button(label=text)
        b.connect("clicked", lambda *_: fn())
        self.buttons.append(b)

    def _answer(self, ok: bool) -> None:
        if not self.answered:
            self.answered = True
            self.done(ok)

    def respond(self, ok: bool) -> None:
        self._answer(ok)
        self.destroy()

    def _on_close_request(self, *_):
        self._answer(False)
        return False


# --------------------------------------------------------------------------- entry editor
class EntryDialog(Dialog):
    """Change one file or folder entry. OK writes the fields to the entry, then calls done(True)."""

    def __init__(self, parent, entry: Entry, done=lambda ok: None):
        super().__init__(parent, "Edit entry", True, done)
        self.entry = entry
        self.name = Gtk.Entry(text=entry.name, width_chars=36, activates_default=True)
        self.comment = Gtk.Entry(text=entry.comment, max_length=16, activates_default=True)
        self.align = Choice(ALIGNMENTS, entry.align)
        self.is_dir = Gtk.CheckButton(label="This is a folder", active=entry.is_dir)
        self.body.append(_form((("Name", self.name), ("Comment (size)", self.comment), ("Align", self.align),
                                ("", self.is_dir)), **margins(12)))
        self.add_button("Cancel", lambda: self.respond(False))
        self.add_button("OK", self.accept)
        self.present()

    def accept(self):
        self.apply()
        self.respond(True)

    def apply(self):
        e = self.entry
        e.name, e.comment = self.name.get_text(), self.comment.get_text()
        e.align, e.is_dir = self.align.get_key(), self.is_dir.get_active()


class Row(GObject.Object):
    """One line of the Files and Folders list: the entry's index and what is shown for it."""

    def __init__(self, index: int, entry: Entry):
        super().__init__()
        self.index, self.entry = index, entry
        self.key = (index, entry.name, entry.comment, entry.depth, entry.is_dir, entry.open)


class Dragged(GObject.Object):
    """What is dragged inside the list: the entry's index."""

    def __init__(self, index: int):
        super().__init__()
        self.index = index


def _visible_rows(entries) -> list[Row]:
    """A row for every entry that is not inside a closed folder."""
    rows, closed = [], None                  # depth of the closed folder being skipped
    for i, e in enumerate(entries):
        if closed is not None and e.depth > closed:
            continue
        closed = e.depth if e.is_dir and not e.open else None
        rows.append(Row(i, e))
    return rows


def _replace_changed(store: Gio.ListStore, rows: list[Row]) -> None:
    """Make the store hold `rows`, touching only the part that differs so the list keeps its scroll position."""
    old = [store.get_item(i).key for i in range(store.get_n_items())]
    new = [r.key for r in rows]
    head = 0
    while head < min(len(old), len(new)) and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < min(len(old), len(new)) - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    store.splice(head, len(old) - head - tail, rows[head:len(new) - tail])


class EntriesDialog(Dialog):
    """Files and Folders editor: a list with expanders (open/close folders on the label), drag
    and drop to reorder inside a folder, add, change, and delete from the label only."""

    def __init__(self, app):
        super().__init__(app, "Files and Folders", False)
        self.app = app
        self.set_default_size(520, 520)
        self.store = Gio.ListStore(item_type=Row)
        self.selection = Gtk.SingleSelection(model=self.store, autoselect=False, can_unselect=True)
        self.view = Gtk.ColumnView(model=self.selection)
        self.view.add_css_class("entries")
        install_css()
        self.view.append_column(self._column("Name", self._setup_name, self._bind_name, expand=True))
        self.view.append_column(self._column("Comment", self._setup_comment, self._bind_comment))
        self.view.connect("activate", lambda *_: self.on_change())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, keyval, *_: self.on_key(keyval))
        self.view.add_controller(keys)
        self._build(Gtk.ScrolledWindow(child=self.view, hexpand=True, vexpand=True))
        self.reload()
        self.present()

    def _build(self, scroller):
        bar = Gtk.Box(spacing=6, **margins(8))
        for icon, tip, fn in (("list-add-symbolic", "Add an entry", self.on_add),
                              ("document-edit-symbolic", "Change the selected entry…", self.on_change),
                              ("list-remove-symbolic", "Delete from the label (never from disk)", self.on_delete)):
            b = icon_button(icon, tooltip_text=tip)
            b.connect("clicked", lambda _b, fn=fn: fn())
            bar.append(b)
        bar.append(Gtk.Box(hexpand=True))
        for text, state in (("Collapse all", False), ("Expand all", True)):
            b = Gtk.Button(label=text)
            b.connect("clicked", lambda _b, st=state: self.on_all(st))
            bar.append(b)
        hint = Gtk.Label(xalign=0, wrap=True, margin_start=8, margin_end=8, margin_top=4)
        hint.set_markup("<small>Drag to reorder inside a folder. Delete only removes an entry from the label, never from disk.</small>")
        for w in (bar, scroller, hint):
            self.body.append(w)
        self.add_button("Close", lambda: self.respond(False))

    # ----- cells
    def _column(self, title, setup, bind, expand=False):
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, item: self._setup_cell(item, setup))
        factory.connect("bind", lambda _f, item: bind(item.get_child(), item.get_item()))
        return Gtk.ColumnViewColumn(title=title, factory=factory, expand=expand)

    def _setup_cell(self, item, setup):
        cell = Gtk.Box(spacing=4, hexpand=True)
        setup(cell, item)
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(Dragged(item.get_item().index)))
        cell.add_controller(drag)
        drop = Gtk.DropTarget.new(Dragged, Gdk.DragAction.MOVE)
        drop.set_preload(True)
        drop.connect("motion", lambda target, _x, y: self.on_drag_motion(cell, target.get_value(), item.get_item().index, y))
        drop.connect("leave", lambda *_: self._mark(cell, None))
        drop.connect("drop", lambda _t, value, _x, y: self.on_drop(cell, value, item.get_item().index, y))
        cell.add_controller(drop)
        item.set_child(cell)

    def _setup_name(self, cell, item):
        arrow = Gtk.Button(has_frame=False)
        arrow.connect("clicked", lambda *_: self.toggle(item.get_item().index))
        cell.append(arrow)
        cell.append(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True))

    @staticmethod
    def _bind_name(cell, row):
        arrow, name = cell.get_first_child(), cell.get_last_child()
        entry = row.entry
        arrow.set_icon_name("pan-down-symbolic" if entry.open else "pan-end-symbolic")
        arrow.set_opacity(1 if entry.is_dir else 0)       # files keep the space, so names line up
        arrow.set_sensitive(entry.is_dir)
        arrow.set_margin_start(entry.depth * 18)
        name.set_text(entry.name)

    @staticmethod
    def _setup_comment(cell, _item):
        cell.append(Gtk.Label(xalign=1, hexpand=True))

    @staticmethod
    def _bind_comment(cell, row):
        cell.get_first_child().set_text(row.entry.comment)

    # ----- the list
    def rows(self) -> list[Row]:
        return [self.store.get_item(i) for i in range(self.store.get_n_items())]

    def reload(self, select=None):
        _replace_changed(self.store, _visible_rows(self.app.label.entries))
        self.select(select)

    def select(self, index):
        """Select the row of entry `index`; None, or an entry that is not shown, selects nothing."""
        at = next((n for n, r in enumerate(self.rows()) if r.index == index), Gtk.INVALID_LIST_POSITION)
        self.selection.set_selected(at)
        if at != Gtk.INVALID_LIST_POSITION:
            self.view.scroll_to(at, None, Gtk.ListScrollFlags.FOCUS, None)

    def selected(self):
        row = self.selection.get_selected_item()
        return row.index if row else None

    def toggle(self, index):
        """Open or close a folder."""
        e = self.app.label.entries[index]
        if not e.is_dir:
            return
        self.app.snapshot()
        e.open = not e.open
        self._changed(index)

    def on_key(self, keyval) -> bool:
        """Left closes the selected folder, Right opens it."""
        i = self.selected()
        wanted = {Gdk.KEY_Left: False, Gdk.KEY_Right: True}.get(keyval)
        if i is None or wanted is None:
            return False
        e = self.app.label.entries[i]
        if not e.is_dir or e.open == wanted:
            return False
        self.toggle(i)
        return True

    # ----- drag and drop (inside one folder only) -----
    @staticmethod
    def _mark(cell, after):
        """Show where the dragged entry would land: the line above or below the row, or none."""
        row = cell.get_parent().get_parent()
        row.remove_css_class("drop-above")
        row.remove_css_class("drop-below")
        if after is not None:
            row.add_css_class("drop-below" if after else "drop-above")

    def drop_place(self, cell, dragged, target, y):
        """(dragged entry, after the target?) if the dragged entry may go there."""
        if dragged is None or not self.app.label.can_drop(dragged.index, target):
            return None
        return dragged.index, y > cell.get_height() / 2

    def on_drag_motion(self, cell, dragged, target, y):
        place = self.drop_place(cell, dragged, target, y)
        self._mark(cell, place[1] if place else None)
        return Gdk.DragAction.MOVE if place else 0

    def on_drop(self, cell, dragged, target, y) -> bool:
        place = self.drop_place(cell, dragged, target, y)
        self._mark(cell, None)
        if place:
            self.drop_on(place[0], target, place[1])
        return place is not None

    def drop_on(self, i, t, after):
        if not self.app.label.can_drop(i, t):
            return
        self.app.snapshot()
        self._changed(self.app.label.move_next_to(i, t, after))

    # ----- editing
    def _changed(self, select=None):
        self.reload(select)
        self.app.refresh()

    def on_delete(self):
        i = self.selected()
        if i is None:
            return
        self.app.snapshot()
        self.app.label.delete_entry(i)
        self._changed()

    def on_add(self):
        """Ask for a new entry and put it after the selected one (inside it, if it is an open folder)."""
        i, e = self.selected(), Entry("New file")

        def done(ok):
            if not ok:
                return
            L = self.app.label
            self.app.snapshot()
            if i is None:
                L.entries.append(e)
                at = len(L.entries) - 1
            else:
                ref = L.entries[i]
                at = L.block_end(i)         # never between a closed folder and what it holds
                e.depth = ref.depth + (1 if ref.is_dir and ref.open else 0)
                L.entries.insert(at, e)
            self._changed(at)
        return EntryDialog(self, e, done)

    def on_change(self):
        i = self.selected()
        if i is None:
            return None
        original = self.app.label.entries[i]
        edited = Entry(**vars(original))

        def done(ok):
            if ok:
                self.app.snapshot()
                vars(original).update(vars(edited))
                self._changed(i)
        return EntryDialog(self, edited, done)

    def on_all(self, state):
        self.app.snapshot()
        for e in self.app.label.entries:
            if e.is_dir:
                e.open = state
        self._changed()


class PreferencesDialog(Dialog):
    """Application preferences: the initials on the spine tag and the comment line defaults for new labels."""

    def __init__(self, app):
        super().__init__(app, "Preferences", False)
        install_css()
        self.app = app
        self.set_default_size(420, -1)
        prefs = app.prefs
        self.initials = Gtk.Entry(text=prefs.initials, max_length=6, width_chars=8, xalign=1.0)
        self.show_line = Gtk.Switch(active=prefs.show_comment)
        self.data = CommentEditor(lambda: macro_values(app.label))
        self.data.set_text(prefs.comment)
        self._build()
        self.initials.connect("changed", self.on_changed)
        self.show_line.connect("notify::active", self.on_show_toggled)
        self.show_line.connect("notify::active", self.on_changed)
        self.data.connect("changed", self.on_changed)
        self.add_button("Close", lambda: self.respond(False))
        self.apply_visibility()
        self.present()

    def _build(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, **margins(18))
        self.body.append(box)

        def heading(text):
            lab = Gtk.Label(xalign=0, margin_top=14, margin_bottom=6, margin_start=2)
            lab.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
            box.append(lab)

        def card(row):
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            c.add_css_class("prefs-card")
            c.append(row)
            box.append(c)
            return c

        def row(title, control):
            r = Gtk.Box(spacing=10, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
            r.set_size_request(-1, 30)
            r.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            control.set_valign(Gtk.Align.CENTER)
            r.append(control)
            return r

        heading("Spine")
        card(row("Initials", self.initials))
        heading("Comment line")
        # separator + editor live in one container so hiding it leaves nothing of them behind
        self.comment_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.comment_body.append(Gtk.Separator())
        pad = Gtk.Box(margin_start=12, margin_end=12, margin_top=10, margin_bottom=12)
        self.data.set_hexpand(True)
        pad.append(self.data)
        self.comment_body.append(pad)
        card(row("Show comment line", self.show_line)).append(self.comment_body)
        hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, margin_top=10, margin_start=2)
        hint.set_markup("<small>These settings apply to the label you are editing and to every new label.</small>")
        box.append(hint)

    def apply_visibility(self):
        """The text editor is only shown while the comment line is on."""
        self.comment_body.set_visible(self.show_line.get_active())

    def on_show_toggled(self, *_):
        self.apply_visibility()
        self.set_default_size(420, -1)      # shrink to fit when the editor goes away

    def on_changed(self, *_):
        p = self.app.prefs
        p.initials = self.initials.get_text()
        p.show_comment = self.show_line.get_active()
        p.comment = self.data.get_text()
        p.save()
        L = self.app.label
        comment = p.comment
        if (L.initials, L.show_comment, L.comment) != (p.initials, p.show_comment, comment):
            self.app.snapshot(("preferences",))
            L.initials, L.show_comment, L.comment = p.initials, p.show_comment, comment
            self.app.refresh()


# --------------------------------------------------------------------------- text item editor
class TextDialog(Dialog):
    """Create or edit a text block. Apply updates the label immediately; done(False) means cancelled."""

    def __init__(self, app, item: Item, done=lambda ok: None):
        super().__init__(app, "Text", True, done)
        self.app, self.item = app, item
        self.set_default_size(460, 420)
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.view.get_buffer().set_text(item.text)
        self.body.append(Gtk.Label(label="Text (up to 8192 characters)", xalign=0, **margins(6)))
        self.body.append(Gtk.ScrolledWindow(child=self.view, hexpand=True, vexpand=True, min_content_height=150))
        self.body.append(self._controls(item))
        self.add_button("Cancel", lambda: self.respond(False))
        self.add_button("Apply", self.apply)
        self.add_button("OK", self.accept)
        self.present()

    def _controls(self, item):
        self.halign = Choice(ALIGNMENTS, item.halign)
        self.valign = Choice([("top", "Top"), ("middle", "Middle"), ("bottom", "Bottom")], item.valign)
        self.rot = Choice([("0", "0°"), ("90", "90°"), ("180", "180°"), ("270", "270°")], str(item.rotation))
        self.font = Gtk.FontDialogButton(dialog=Gtk.FontDialog(), font_desc=Pango.FontDescription(item.font))
        self.color = _color_button(item.color)
        self.use_bg = Gtk.CheckButton(label="Background", active=bool(item.bg))
        self.bg = _color_button(item.bg, "#ffffff")
        self.auto = Gtk.CheckButton(label="Auto size", active=item.autosize)
        g = _form((("Horizontal", self.halign), ("Vertical", self.valign), ("Orientation", self.rot),
                   ("Font", self.font), ("Colour", self.color), ("", self.bg), ("", self.auto)), margin_top=8)
        g.attach(self.use_bg, 0, 5, 1, 1)
        return g

    def accept(self):
        self.apply()
        self.respond(True)

    def apply(self):
        it = self.item
        buf = self.view.get_buffer()
        it.text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)[:8192]
        it.halign, it.valign = self.halign.get_key(), self.valign.get_key()
        it.rotation = int(self.rot.get_key())
        it.font = self.font.get_font_desc().to_string()
        it.color = self.color.get_rgba().to_string()
        it.bg = self.bg.get_rgba().to_string() if self.use_bg.get_active() else ""
        it.autosize = self.auto.get_active()
        if it.autosize:
            it.w, it.h = measure_text_item(it)
        self.app.refresh()


class EffectsDialog(Dialog):
    """Flip, rotate, brightness, contrast and blur for an image item (needs Pillow + numpy)."""

    def __init__(self, app, item: Item):
        super().__init__(app, "Image effects", False)
        self.app, self.item = app, item
        self.fh = Gtk.CheckButton(label="Flip horizontally", active=item.flip_h)
        self.fv = Gtk.CheckButton(label="Flip vertically", active=item.flip_v)
        self.turn = Choice([("0", "None"), ("90", "90° clockwise"), ("180", "180°"), ("270", "270° clockwise")],
                           str(item.turn))
        self.br = self._scale(-100, 100, 1, item.brightness * 100)
        self.co = self._scale(-100, 100, 1, item.contrast * 100)
        self.bl = self._scale(0, 20, 0.5, item.blur)
        reset = Gtk.Button(label="Reset")
        reset.connect("clicked", self.on_reset)
        self.body.append(_form((("", self.fh), ("", self.fv), ("Rotate", self.turn), ("Brightness", self.br),
                                ("Contrast", self.co), ("Blur", self.bl), ("", reset)), row_spacing=8, **margins(12)))
        for w in (self.fh, self.fv):
            w.connect("toggled", self.on_change)
        self.turn.connect("notify::selected", self.on_change)
        for sc in (self.br, self.co, self.bl):
            sc.connect("value-changed", self.on_change)
        self.add_button("Close", lambda: self.respond(False))
        self.present()

    @staticmethod
    def _scale(low, high, step, value):
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
        sc.set_draw_value(True)
        sc.set_value(value)
        sc.set_size_request(220, -1)
        return sc

    def on_change(self, *_):
        it = self.item
        self.app.snapshot(("fx", id(it)))
        old = it.turn
        it.flip_h, it.flip_v = self.fh.get_active(), self.fv.get_active()
        it.turn = int(self.turn.get_key())
        if (old in (90, 270)) != (it.turn in (90, 270)):  # picture changed orientation: swap the box
            it.w, it.h = it.h, it.w
        it.brightness, it.contrast, it.blur = self.br.get_value() / 100, self.co.get_value() / 100, self.bl.get_value()
        self.app.refresh()

    def on_reset(self, *_):
        for w in (self.fh, self.fv):
            w.set_active(False)
        self.turn.set_key("0")
        for sc in (self.br, self.co, self.bl):
            sc.set_value(0)
