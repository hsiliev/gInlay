"""Editing dialogs. Each one edits the model live and asks the app to redraw."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .model import Entry, Item  # noqa: E402
from .render import measure_text_item  # noqa: E402


def _combo(options, active):
    c = Gtk.ComboBoxText()
    for key, text in options:
        c.append(key, text)
    c.set_active_id(active)
    return c


def _color_button(spec: str, default="#000000"):
    b = Gtk.ColorButton()
    rgba = Gdk.RGBA()
    rgba.parse(spec or default)
    b.set_rgba(rgba)
    return b


# --------------------------------------------------------------------------- entry editor
class EntryDialog(Gtk.Dialog):
    """Change one file or folder entry."""

    def __init__(self, parent, entry: Entry):
        super().__init__(title="Edit entry", transient_for=parent, modal=True)
        self.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "OK", Gtk.ResponseType.OK)
        self.entry = entry
        g = Gtk.Grid(row_spacing=6, column_spacing=8, margin=12)
        self.name = Gtk.Entry(text=entry.name, width_chars=36)
        self.comment = Gtk.Entry(text=entry.comment, max_length=16)
        self.align = _combo([("left", "Left"), ("center", "Center"), ("right", "Right")], entry.align)
        self.is_dir = Gtk.CheckButton(label="This is a folder", active=entry.is_dir)
        for r, (t, w) in enumerate((("Name", self.name), ("Comment (size)", self.comment), ("Align", self.align))):
            g.attach(Gtk.Label(label=t, xalign=1), 0, r, 1, 1)
            g.attach(w, 1, r, 1, 1)
        g.attach(self.is_dir, 1, 3, 1, 1)
        self.get_content_area().add(g)
        self.show_all()

    def apply(self):
        e = self.entry
        e.name, e.comment = self.name.get_text(), self.comment.get_text()
        e.align, e.is_dir = self.align.get_active_id(), self.is_dir.get_active()


class EntriesDialog(Gtk.Dialog):
    """Files and Folders editor: a tree with expanders (open/close folders on the label), drag
    and drop to reorder inside a folder, add, change, and delete from the label only."""
    DND = Gtk.TargetEntry.new("ginlay/entry", Gtk.TargetFlags.SAME_WIDGET, 1)

    def __init__(self, app):
        super().__init__(title="Files and Folders", transient_for=app, modal=False)
        self.app = app
        self.set_default_size(520, 520)
        self.building = False
        self.drag_index = None
        self.store = Gtk.TreeStore(int, str, str)  # entry index, name, comment
        self.tree = Gtk.TreeView(model=self.store, headers_visible=True, enable_tree_lines=False)
        name = Gtk.TreeViewColumn("Name", Gtk.CellRendererText(), text=1)
        name.set_expand(True)
        size = Gtk.TreeViewColumn("Comment", Gtk.CellRendererText(xalign=1.0), text=2)
        self.tree.append_column(name)
        self.tree.append_column(size)
        self.tree.set_expander_column(name)
        self.tree.connect("row-activated", lambda *_: self.on_change())
        self.tree.connect("row-expanded", self.on_expander, True)
        self.tree.connect("row-collapsed", self.on_expander, False)
        self.tree.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, [self.DND], Gdk.DragAction.MOVE)
        self.tree.drag_dest_set(Gtk.DestDefaults.DROP, [self.DND], Gdk.DragAction.MOVE)
        self.tree.connect("drag-begin", lambda *_: setattr(self, "drag_index", self.selected()))
        self.tree.connect("drag-data-get", lambda _w, _c, sel, *_: sel.set(sel.get_target(), 8, b"x"))
        self.tree.connect("drag-motion", self.on_drag_motion)
        self.tree.connect("drag-leave", lambda *_: self.tree.unset_rows_drag_dest())
        self.tree.connect("drag-data-received", self.on_drag_received)
        sc = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        sc.add(self.tree)

        bar = Gtk.Box(spacing=6, margin=8)
        for icon, tip, fn in (("list-add-symbolic", "Add an entry", self.on_add),
                              ("document-edit-symbolic", "Change the selected entry…", lambda *_: self.on_change()),
                              ("list-remove-symbolic", "Delete from the label (never from disk)", self.on_delete)):
            b = Gtk.Button(tooltip_text=tip)
            b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            b.connect("clicked", fn)
            bar.pack_start(b, False, False, 0)
        for text, state in (("Expand all", True), ("Collapse all", False)):
            b = Gtk.Button(label=text)
            b.connect("clicked", lambda _b, st=state: self.on_all(st))
            bar.pack_end(b, False, False, 0)
        hint = Gtk.Label(xalign=0, margin_start=8, margin_end=8)
        hint.set_markup("<small>Drag to reorder inside a folder. Delete only removes an entry from the label, never from disk.</small>")
        area = self.get_content_area()
        area.pack_start(bar, False, False, 0)
        area.pack_start(sc, True, True, 0)
        area.pack_start(hint, False, False, 4)
        self.add_button("Close", Gtk.ResponseType.CLOSE)
        self.connect("response", lambda d, r: d.destroy())
        self.reload()
        self.show_all()

    def reload(self, select=None):
        self.building = True
        self.store.clear()
        target = self._fill_store(select)
        self._expand_open(self.store.get_iter_first())
        if target is not None:
            path = self.store.get_path(target)
            self.tree.expand_to_path(path)
            self.tree.set_cursor(path)
        self.building = False

    def _fill_store(self, select):
        """Put the entries into the tree. Returns the row of entry `select`, if there is one."""
        parents: list[tuple[int, Gtk.TreeIter]] = []  # (depth, iter) of the open ancestors chain
        target = None
        for i, e in enumerate(self.app.label.entries):
            while parents and parents[-1][0] >= e.depth:
                parents.pop()
            it = self.store.append(parents[-1][1] if parents else None, [i, e.name, e.comment])
            if i == select:
                target = it
            if e.is_dir:
                parents.append((e.depth, it))
        return target

    def _expand_open(self, it):
        """Expand the folders that are open, parents first."""
        while it:
            entry = self.app.label.entries[self.store[it][0]]
            if entry.is_dir and entry.open:
                self.tree.expand_row(self.store.get_path(it), False)
            self._expand_open(self.store.iter_children(it))
            it = self.store.iter_next(it)

    def on_expander(self, _tree, it, _path, state):
        if self.building:
            return
        e = self.app.label.entries[self.store[it][0]]
        if e.open != state:
            self.app.snapshot()
            e.open = state
            self.app.refresh()

    # ----- drag and drop (inside one folder only) -----
    def _drop_target(self, x, y):
        """(entry index, after?) under the pointer if the dragged entry may go there."""
        hit = self.tree.get_dest_row_at_pos(x, y)
        if hit is None or self.drag_index is None:
            return None
        path, pos = hit
        t = self.store[path][0]
        if not self.app.label.can_drop(self.drag_index, t):
            return None
        rect = self.tree.get_background_area(path)     # bin window coordinates, below the header
        _x, bin_y = self.tree.convert_widget_to_bin_window_coords(x, y)
        return t, (bin_y - rect.y) > rect.height / 2, path

    def on_drag_motion(self, tree, ctx, x, y, time):
        drop = self._drop_target(x, y)
        if drop is None:
            tree.unset_rows_drag_dest()
            Gdk.drag_status(ctx, 0, time)
            return True
        _t, after, path = drop
        tree.set_drag_dest_row(path, Gtk.TreeViewDropPosition.AFTER if after else Gtk.TreeViewDropPosition.BEFORE)
        Gdk.drag_status(ctx, Gdk.DragAction.MOVE, time)
        return True

    def on_drag_received(self, tree, ctx, x, y, _sel, _info, time):
        drop = self._drop_target(x, y)
        ok = drop is not None
        if ok:
            self.drop_on(self.drag_index, drop[0], drop[1])
        self.drag_index = None
        Gtk.drag_finish(ctx, ok, False, time)

    def drop_on(self, i, t, after):
        if not self.app.label.can_drop(i, t):
            return
        self.app.snapshot()
        self._changed(self.app.label.move_next_to(i, t, after))

    def selected(self):
        model, it = self.tree.get_selection().get_selected()
        return model[it][0] if it else None

    def _changed(self, select=None):
        self.reload(select)
        self.app.refresh()

    def on_delete(self, *_):
        i = self.selected()
        if i is None:
            return
        self.app.snapshot()
        self.app.label.delete_entry(i)
        self._changed()

    def on_add(self, *_):
        L, i = self.app.label, self.selected()
        e = Entry("New file")
        dlg = EntryDialog(self, e)
        if dlg.run() == Gtk.ResponseType.OK:
            dlg.apply()
            self.app.snapshot()
            if i is None:
                L.entries.append(e)
                at = len(L.entries) - 1
            else:
                ref = L.entries[i]
                at = L.block_end(i) if ref.is_dir and ref.open else i + 1
                e.depth = ref.depth + (1 if ref.is_dir and ref.open else 0)
                L.entries.insert(at, e)
            self._changed(at)
        dlg.destroy()

    def on_change(self, *_):
        i = self.selected()
        if i is None:
            return
        dlg = EntryDialog(self, self.app.label.entries[i])
        if dlg.run() == Gtk.ResponseType.OK:
            self.app.snapshot()
            dlg.apply()
            self._changed(i)
        dlg.destroy()

    def on_all(self, state):
        self.app.snapshot()
        for e in self.app.label.entries:
            if e.is_dir:
                e.open = state
        self._changed()


class PreferencesDialog(Gtk.Dialog):
    """Application preferences: the initials on the spine tag and the comment line defaults for new labels."""

    def __init__(self, app):
        super().__init__(title="Preferences", transient_for=app, modal=False)
        from .widgets import CommentEditor, install_css
        install_css()
        self.app = app
        self.set_default_size(420, -1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=18, spacing=0)
        self.get_content_area().pack_start(box, True, True, 0)

        def heading(text):
            lab = Gtk.Label(xalign=0, margin_top=14, margin_bottom=6, margin_start=2)
            lab.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
            box.pack_start(lab, False, False, 0)

        def card(*rows):
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            c.get_style_context().add_class("prefs-card")
            for i, r in enumerate(rows):
                if i:
                    c.pack_start(Gtk.Separator(), False, False, 0)
                c.pack_start(r, False, False, 0)
            box.pack_start(c, False, False, 0)
            return c

        def row(title, control):
            r = Gtk.Box(spacing=10, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
            r.set_size_request(-1, 30)
            r.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
            control.set_valign(Gtk.Align.CENTER)
            r.pack_end(control, False, False, 0)
            return r

        prefs = app.prefs
        self.initials = Gtk.Entry(text=prefs.initials, max_length=6, width_chars=8, xalign=1.0)
        self.show = Gtk.Switch(active=prefs.show_comment)
        values = lambda: __import__("ginlay.render", fromlist=["macro_values"]).macro_values(app.label)
        self.data = CommentEditor(values)
        self.data.set_text(prefs.comment)

        heading("Spine")
        card(row("Initials", self.initials))
        heading("Comment line")
        # separator + editor live in one container so hiding it leaves nothing of them behind
        self.comment_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.comment_body.pack_start(Gtk.Separator(), False, False, 0)
        pad = Gtk.Box(margin_start=12, margin_end=12, margin_top=10, margin_bottom=12)
        pad.pack_start(self.data, True, True, 0)
        self.comment_body.pack_start(pad, False, False, 0)
        # card() would put its own separator between the two rows, which stays visible when the editor is hidden
        card(row("Show comment line", self.show)).pack_start(self.comment_body, False, False, 0)
        hint = Gtk.Label(xalign=0, wrap=True, margin_top=10, margin_start=2)
        hint.set_markup("<small>These settings apply to the label you are editing and to every new label.</small>")
        box.pack_start(hint, False, False, 0)

        self.initials.connect("changed", self.on_changed)
        self.show.connect("notify::active", self.on_show_toggled)
        self.show.connect("notify::active", self.on_changed)
        self.data.connect("changed", self.on_changed)
        self.add_button("Close", Gtk.ResponseType.CLOSE)
        self.connect("response", lambda d, r: d.destroy())
        self.show_all()
        self.apply_visibility()

    def apply_visibility(self):
        """The text editor is only shown while the comment line is on."""
        self.comment_body.set_visible(self.show.get_active())

    def on_show_toggled(self, *_):
        self.apply_visibility()
        self.resize(self.get_allocated_width(), 1)      # shrink to fit when the editor goes away

    def on_changed(self, *_):
        p = self.app.prefs
        p.initials = self.initials.get_text()
        p.show_comment = self.show.get_active()
        p.comment = self.data.get_text()
        p.save()
        L = self.app.label
        comment = p.comment
        if (L.initials, L.show_comment, L.comment) != (p.initials, p.show_comment, comment):
            self.app.snapshot(("preferences",))
            L.initials, L.show_comment, L.comment = p.initials, p.show_comment, comment
            self.app.refresh()


# --------------------------------------------------------------------------- text item editor
class TextDialog(Gtk.Dialog):
    """Create or edit a text block. Apply updates the label immediately."""

    def __init__(self, app, item: Item):
        super().__init__(title="Text", transient_for=app, modal=True)
        self.app, self.item = app, item
        self.set_default_size(460, 420)
        self.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Apply", Gtk.ResponseType.APPLY, "OK", Gtk.ResponseType.OK)
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.view.get_buffer().set_text(item.text)
        sc = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=150)
        sc.add(self.view)

        g = Gtk.Grid(row_spacing=6, column_spacing=8, margin_top=8)
        self.halign = _combo([("left", "Left"), ("center", "Center"), ("right", "Right")], item.halign)
        self.valign = _combo([("top", "Top"), ("middle", "Middle"), ("bottom", "Bottom")], item.valign)
        self.rot = _combo([("0", "0°"), ("90", "90°"), ("180", "180°"), ("270", "270°")], str(item.rotation))
        self.font = Gtk.FontButton(font=item.font)
        self.font.set_use_font(False)
        self.color = _color_button(item.color)
        self.use_bg = Gtk.CheckButton(label="Background", active=bool(item.bg))
        self.bg = _color_button(item.bg, "#ffffff")
        self.auto = Gtk.CheckButton(label="Auto size", active=item.autosize)
        rows = (("Horizontal", self.halign), ("Vertical", self.valign), ("Orientation", self.rot),
                ("Font", self.font), ("Colour", self.color))
        for r, (t, w) in enumerate(rows):
            g.attach(Gtk.Label(label=t, xalign=1), 0, r, 1, 1)
            g.attach(w, 1, r, 1, 1)
        g.attach(self.use_bg, 0, 5, 1, 1)
        g.attach(self.bg, 1, 5, 1, 1)
        g.attach(self.auto, 1, 6, 1, 1)
        area = self.get_content_area()
        area.set_spacing(4)
        area.pack_start(Gtk.Label(label="Text (up to 8192 characters)", xalign=0, margin=6), False, False, 0)
        area.pack_start(sc, True, True, 0)
        area.pack_start(g, False, False, 6)
        self.connect("response", self.on_response)
        self.show_all()

    def apply(self):
        it = self.item
        buf = self.view.get_buffer()
        it.text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)[:8192]
        it.halign, it.valign = self.halign.get_active_id(), self.valign.get_active_id()
        it.rotation = int(self.rot.get_active_id())
        it.font = self.font.get_font()
        it.color = self.color.get_rgba().to_string()
        it.bg = self.bg.get_rgba().to_string() if self.use_bg.get_active() else ""
        it.autosize = self.auto.get_active()
        if it.autosize:
            it.w, it.h = measure_text_item(it)
        self.app.refresh()

    def on_response(self, _d, resp):
        if resp == Gtk.ResponseType.APPLY:
            self.apply()
            return
        if resp == Gtk.ResponseType.OK:
            self.apply()


class EffectsDialog(Gtk.Dialog):
    """Flip, rotate, brightness, contrast and blur for an image item (needs Pillow + numpy)."""

    def __init__(self, app, item: Item):
        super().__init__(title="Image effects", transient_for=app, modal=False)
        self.app, self.item = app, item
        self.add_button("Close", Gtk.ResponseType.CLOSE)
        self.connect("response", lambda d, r: d.destroy())
        g = Gtk.Grid(row_spacing=8, column_spacing=8, margin=12)
        self.fh = Gtk.CheckButton(label="Flip horizontally", active=item.flip_h)
        self.fv = Gtk.CheckButton(label="Flip vertically", active=item.flip_v)
        self.turn = _combo([("0", "None"), ("90", "90° clockwise"), ("180", "180°"), ("270", "270° clockwise")],
                           str(item.turn))
        self.br = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -100, 100, 1)
        self.co = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -100, 100, 1)
        self.bl = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 20, 0.5)
        for sc, v in ((self.br, item.brightness * 100), (self.co, item.contrast * 100), (self.bl, item.blur)):
            sc.set_value(v)
            sc.set_size_request(220, -1)
        rows = (("Rotate", self.turn), ("Brightness", self.br), ("Contrast", self.co), ("Blur", self.bl))
        g.attach(self.fh, 1, 0, 1, 1)
        g.attach(self.fv, 1, 1, 1, 1)
        for r, (t, w) in enumerate(rows, start=2):
            g.attach(Gtk.Label(label=t, xalign=1), 0, r, 1, 1)
            g.attach(w, 1, r, 1, 1)
        reset = Gtk.Button(label="Reset")
        reset.connect("clicked", self.on_reset)
        g.attach(reset, 1, 6, 1, 1)
        self.get_content_area().add(g)
        for w in (self.fh, self.fv):
            w.connect("toggled", self.on_change)
        self.turn.connect("changed", self.on_change)
        for sc in (self.br, self.co, self.bl):
            sc.connect("value-changed", self.on_change)
        self.show_all()

    def on_change(self, *_):
        it = self.item
        self.app.snapshot(("fx", id(it)))
        old = it.turn
        it.flip_h, it.flip_v = self.fh.get_active(), self.fv.get_active()
        it.turn = int(self.turn.get_active_id())
        if (old in (90, 270)) != (it.turn in (90, 270)):  # picture changed orientation: swap the box
            it.w, it.h = it.h, it.w
        it.brightness, it.contrast, it.blur = self.br.get_value() / 100, self.co.get_value() / 100, self.bl.get_value()
        self.app.refresh()

    def on_reset(self, *_):
        for w, v in ((self.fh, False), (self.fv, False)):
            w.set_active(v)
        self.turn.set_active_id("0")
        for sc in (self.br, self.co, self.bl):
            sc.set_value(0)
