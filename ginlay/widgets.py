"""Sidebar widgets: format switcher and the chip-based comment editor."""
from __future__ import annotations

import math
import re

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GObject, Gtk  # noqa: E402

CHIP_CSS = b"""
label.macro-chip { background: #dcebf9; color: #1f5f9e; border-radius: 11px; padding: 1px 9px; }
textview.comment-editor { padding: 2px; }
label.comment-preview { background: #f4f6f8; border-radius: 6px; padding: 6px 8px; color: #555; }
button.macro-add { font-size: 85%; background: #fff; background-image: none; border: 1px solid #c9d9ea; border-radius: 11px;
                   padding: 1px 4px; min-height: 0; box-shadow: none; }
button.macro-add:hover { background: #eaf3fb; }
button.scan-button label { font-weight: bold; }
togglebutton.format-btn { padding: 5px 2px; background: #e8e8e8; background-image: none; border: none; box-shadow: none; }
togglebutton.format-btn:checked { background: #c9c9c9; }
box.prefs-card { background: #fff; border: 1px solid #e2e2e2; border-radius: 10px; }
box.prefs-card entry { background: #f1f1f1; border: 1px solid transparent; border-radius: 6px; box-shadow: none; min-height: 0; }
box.prefs-card entry:focus { background: #fff; border-color: #3d8fd6; }
box.prefs-card separator { background: #ececec; }
box.prefs-card button.flat { padding: 2px 4px; }
"""

# macro name -> short readable name used on chips
MACROS = {
    "files": "Files", "folders": "Folders", "spaceused": "Used", "spacefree": "Free",
    "pctused": "% used", "pctfree": "% free", "shortdate": "Date", "longdate": "Long date",
}


def install_css() -> None:
    from gi.repository import Gdk
    css = Gtk.CssProvider()
    css.load_from_data(CHIP_CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class FormatSwitcher(Gtk.Box):
    """Three icon buttons (standard / slimline / circular); one is active. Emits 'changed'."""
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, names: dict[str, str]):
        super().__init__(homogeneous=True)
        self.get_style_context().add_class("linked")
        self.buttons: dict[str, Gtk.ToggleButton] = {}
        self._active: str | None = None
        for kind, name in names.items():
            btn = Gtk.ToggleButton(tooltip_text=name)
            btn.get_style_context().add_class("format-btn")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            icon = Gtk.DrawingArea()
            icon.set_size_request(26, 16)
            icon.connect("draw", self._draw_icon, kind)
            text = Gtk.Label(label=name.replace(" case", "").replace(" disc", ""))
            col.pack_start(icon, False, False, 0)
            col.pack_start(text, False, False, 0)
            btn.add(col)
            btn.connect("toggled", self._on_toggled, kind)
            self.pack_start(btn, True, True, 0)
            self.buttons[kind] = btn
        self.show_all()

    @staticmethod
    def _draw_icon(area, cr, kind):
        fg = area.get_style_context().get_color(area.get_state_flags())
        cr.set_source_rgba(fg.red, fg.green, fg.blue, fg.alpha)
        cr.set_line_width(1.6)
        w, h = area.get_allocated_width(), area.get_allocated_height()
        if kind == "circular":
            cr.arc(w / 2, h / 2, 7, 0, 2 * math.pi)
        elif kind == "slimline":
            cr.rectangle(2, h / 2 - 3.5, w - 4, 7)
        else:
            cr.rectangle(2, 2, w - 4, h - 4)
        cr.stroke()

    def _on_toggled(self, btn, kind):
        if not btn.get_active():
            if kind == self._active:          # clicking the active one keeps it active
                btn.set_active(True)
            return
        self._set(kind, emit=True)

    def _set(self, kind, emit):
        changed = kind != self._active
        self._active = kind
        for k, b in self.buttons.items():
            if (k == kind) != b.get_active():
                b.handler_block_by_func(self._on_toggled)
                b.set_active(k == kind)
                b.handler_unblock_by_func(self._on_toggled)
        if emit and changed:
            self.emit("changed")

    def set_active_id(self, kind):
        if kind in self.buttons:
            self._set(kind, emit=True)

    def get_active_id(self):
        return self._active


_TOKEN = re.compile(r"%(\w+)%")


class CommentEditor(Gtk.Box):
    """Single-line text box where macros are chips showing their live value.
    get_text()/set_text() use the stored form ('%files% files'); emits 'changed'."""
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, values=lambda: {}):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.values = values      # callable -> {macro name: current value}
        self._chips: list[tuple[Gtk.Label, str]] = []
        self._loading = False
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, top_margin=4, bottom_margin=4,
                                 left_margin=4, right_margin=4)
        self.view.get_style_context().add_class("comment-editor")
        self.buffer = self.view.get_buffer()
        self.buffer.connect("changed", self._on_changed)
        self.view.connect("key-press-event", lambda _w, ev: ev.keyval in (0xff0d, 0xff8d))  # no newlines
        frame = Gtk.Frame()
        frame.add(self.view)
        self.pack_start(frame, False, False, 0)
        pal = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=3, max_children_per_line=3, homogeneous=True,
                          column_spacing=4, row_spacing=4)
        for name, title in MACROS.items():
            b = Gtk.Button(label="+ " + title, tooltip_text=f"Insert {title} at the cursor")
            b.get_style_context().add_class("macro-add")
            b.connect("clicked", lambda _b, n=name: self.insert_macro(n))
            pal.add(b)
        self.pack_start(pal, False, False, 0)
        self.preview = Gtk.Label(xalign=0, wrap=True, selectable=False)
        self.preview.get_style_context().add_class("comment-preview")
        self.pack_start(self.preview, False, False, 0)
        self.show_all()

    # ----- chips
    def _new_chip(self, name, it):
        anchor = self.buffer.create_child_anchor(it)
        lab = Gtk.Label(label=self._chip_text(name))
        lab.get_style_context().add_class("macro-chip")
        lab.show()
        self.view.add_child_at_anchor(lab, anchor)
        self._chips.append((lab, name))

    def _chip_text(self, name):
        val = self.values().get(name, "")
        return f"{MACROS.get(name, name)} {val}".strip()

    def refresh_values(self):
        for lab, name in self._chips:
            lab.set_text(self._chip_text(name))
        self._update_preview()

    def insert_macro(self, name):
        self.buffer.begin_user_action()
        self.buffer.delete_selection(True, True)
        self._new_chip(name, self.buffer.get_iter_at_mark(self.buffer.get_insert()))
        self.buffer.end_user_action()
        self.view.grab_focus()

    # ----- text <-> buffer
    def get_text(self) -> str:
        out, it = [], self.buffer.get_start_iter()
        while not it.is_end():
            anchor = it.get_child_anchor()
            if anchor is not None:
                widgets = anchor.get_widgets()
                name = next((n for lab, n in self._chips if lab in widgets), "")
                out.append(f"%{name}%")
            else:
                out.append(it.get_char())
            it.forward_char()
        return "".join(out)

    def set_text(self, text: str) -> None:
        self._loading = True
        self.buffer.set_text("")
        self._chips = []
        pos = 0
        for m in _TOKEN.finditer(text):
            if m.group(1) not in MACROS:
                continue
            self.buffer.insert(self.buffer.get_end_iter(), text[pos:m.start()])
            self._new_chip(m.group(1), self.buffer.get_end_iter())
            pos = m.end()
        self.buffer.insert(self.buffer.get_end_iter(), text[pos:])
        self._loading = False
        self._update_preview()
        self.emit("changed")

    def _update_preview(self):
        vals = self.values()
        text = _TOKEN.sub(lambda m: vals.get(m.group(1), m.group(0)), self.get_text())
        self.preview.set_text(text or " ")

    def _on_changed(self, _buf):
        if self._loading:
            return
        self._chips = [(lab, n) for lab, n in self._chips if lab.get_parent() is not None]
        self._update_preview()
        self.emit("changed")
