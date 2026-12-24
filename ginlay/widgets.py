"""Sidebar widgets: format switcher and the chip-based comment editor."""
from __future__ import annotations

import math
import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GObject, Gtk  # noqa: E402

CHIP_CSS = """
label.macro-chip { background: #dcebf9; color: #1f5f9e; border-radius: 11px; padding: 1px 9px; margin-bottom: -5px; }
textview.comment-editor { padding: 2px; }
label.comment-preview { background: #f4f6f8; border-radius: 6px; padding: 6px 8px; color: #555; }
button.macro-add { font-size: 85%; background: #fff; background-image: none; border: 1px solid #c9d9ea; border-radius: 11px;
                   padding: 1px 4px; min-height: 0; box-shadow: none; }
button.macro-add:hover { background: #eaf3fb; }
button.scan-button label { font-weight: bold; }
button.format-btn { padding: 5px 2px; background: #e8e8e8; background-image: none; border: none; box-shadow: none; }
button.format-btn:checked { background: #c9c9c9; }
box.prefs-card { background: #fff; border: 1px solid #e2e2e2; border-radius: 10px; }
box.prefs-card entry { background: #f1f1f1; border: 1px solid transparent; border-radius: 6px; box-shadow: none; min-height: 0; }
box.prefs-card entry:focus { background: #fff; border-color: #3d8fd6; }
box.prefs-card separator { background: #ececec; }
box.prefs-card button.flat, box.prefs-card .flat button { padding: 2px 4px; }
columnview.entries cell { padding-top: 1px; padding-bottom: 1px; }
columnview.entries cell button { min-height: 0; min-width: 0; padding: 2px; }
columnview.entries cell > box:drop(active) { box-shadow: none; }
.drop-above { box-shadow: inset 0 2px #3d8fd6; }
.drop-below { box-shadow: inset 0 -2px #3d8fd6; }
"""

# macro name -> short readable name used on chips
MACROS = {
    "files": "Files", "folders": "Folders", "spaceused": "Used", "spacefree": "Free",
    "pctused": "% used", "pctfree": "% free", "shortdate": "Date", "longdate": "Long date",
}


def add_css(text: str) -> None:
    css = Gtk.CssProvider()
    css.load_from_string(text)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def install_css() -> None:
    add_css(CHIP_CSS)


def margins(n: int) -> dict[str, int]:
    """Constructor arguments for the same margin on all four sides."""
    return dict(margin_top=n, margin_bottom=n, margin_start=n, margin_end=n)


def icon_button(icon: str, **props) -> Gtk.Button:
    return Gtk.Button(icon_name=icon, **props)


class Choice(Gtk.DropDown):
    """A drop-down of (key, text) pairs, read and set by key."""

    def __init__(self, options, active: str, **props):
        super().__init__(model=Gtk.StringList.new([text for _key, text in options]), **props)
        self.keys = [key for key, _text in options]
        self.set_key(active)

    def get_key(self) -> str:
        return self.keys[self.get_selected()]

    def set_key(self, key: str) -> None:
        self.set_selected(self.keys.index(key) if key in self.keys else 0)


class FormatSwitcher(Gtk.Box):
    """Three icon buttons (standard / slimline / circular); one is active. Emits 'changed'."""
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, names: dict[str, str]):
        super().__init__(homogeneous=True)
        self.add_css_class("linked")
        self.buttons: dict[str, Gtk.ToggleButton] = {}
        self._active: str | None = None
        for kind, name in names.items():
            btn = Gtk.ToggleButton(tooltip_text=name, hexpand=True)
            btn.add_css_class("format-btn")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            icon = Gtk.DrawingArea(content_width=26, content_height=16)
            icon.set_draw_func(self._draw_icon, kind)
            col.append(icon)
            col.append(Gtk.Label(label=name.replace(" case", "").replace(" disc", "")))
            btn.set_child(col)
            if self.buttons:
                btn.set_group(next(iter(self.buttons.values())))
            btn.connect("toggled", self._on_toggled, kind)
            self.append(btn)
            self.buttons[kind] = btn

    @staticmethod
    def _draw_icon(area, cr, w, h, kind):
        fg = area.get_color()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, fg.alpha)
        cr.set_line_width(1.6)
        if kind == "circular":
            cr.arc(w / 2, h / 2, 7, 0, 2 * math.pi)
        elif kind == "slimline":
            cr.rectangle(2, h / 2 - 3.5, w - 4, 7)
        else:
            cr.rectangle(2, 2, w - 4, h - 4)
        cr.stroke()

    def _on_toggled(self, btn, kind):
        if btn.get_active() and kind != self._active:
            self._active = kind
            self.emit("changed")

    def set_active_id(self, kind):
        if kind in self.buttons:
            self.buttons[kind].set_active(True)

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
        self._chips: list[tuple[Gtk.TextChildAnchor, Gtk.Label, str]] = []
        self._loading = False
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, top_margin=4, bottom_margin=4,
                                 left_margin=4, right_margin=4)
        self.view.add_css_class("comment-editor")
        self.buffer = self.view.get_buffer()
        self.buffer.connect("changed", self._on_changed)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, keyval, *_: keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter))  # no newlines
        self.view.add_controller(keys)
        self.append(Gtk.Frame(child=self.view))
        pal = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=3, max_children_per_line=3, homogeneous=True,
                          column_spacing=4, row_spacing=4)
        for name, title in MACROS.items():
            b = Gtk.Button(label="+ " + title, tooltip_text=f"Insert {title} at the cursor")
            b.add_css_class("macro-add")
            b.connect("clicked", lambda _b, n=name: self.insert_macro(n))
            pal.append(b)
        self.append(pal)
        self.preview = Gtk.Label(xalign=0, wrap=True, selectable=False)
        self.preview.add_css_class("comment-preview")
        self.append(self.preview)

    # ----- chips
    def _new_chip(self, name, it):
        anchor = self.buffer.create_child_anchor(it)
        lab = Gtk.Label(label=self._chip_text(name))
        lab.add_css_class("macro-chip")
        self.view.add_child_at_anchor(lab, anchor)
        self._chips.append((anchor, lab, name))

    def _chip_text(self, name):
        val = self.values().get(name, "")
        return f"{MACROS.get(name, name)} {val}".strip()

    def refresh_values(self):
        for _anchor, lab, name in self._chips:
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
                name = next((n for a, _lab, n in self._chips if a == anchor), "")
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
        self._chips = [chip for chip in self._chips if not chip[0].get_deleted()]
        self._update_preview()
        self.emit("changed")
