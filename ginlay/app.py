"""GTK4 front end, laid out like a document scanner: a header bar with Scan and settings,
a "Ready to Scan" page with a drive selector, then a preview/editor page."""
from __future__ import annotations

import math
import os
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import __version__, drives, jobs  # noqa: E402
from .jobs import Cancelled  # noqa: E402
from .prefs import Prefs  # noqa: E402
from .widgets import Choice, FormatSwitcher, add_css, icon_button, install_css, margins  # noqa: E402
from .dialogs import EffectsDialog, EntriesDialog, PreferencesDialog, TextDialog  # noqa: E402
from .model import FORMAT_NAMES, PAPER_NAME, Item, Label  # noqa: E402
from .render import (PAGE, PT, build_panels, capacity, draw_label, image_size, item_rect,  # noqa: E402
                     measure_text_item, page_count)
from .scan import apply_scan, collect  # noqa: E402

MARGIN = 10          # px around the page in the preview
HANDLE = 9           # px size of the resize handle
PX = 1 / 96          # one screen pixel in inches (arrow-key nudge)
UNDO_LIMIT = 100
ICON_GAP = 8         # px between a button's icon and its text
IMAGE_FILTER_NAME = "Images (BMP, PNG, JPG, GIF, TIFF, PCX…)"
CHOOSE = "choose"    # source id of the "Choose folder…" menu row
FOLDER = "folder"    # source-list id of the folder that was chosen


START_CSS = """
menubutton.start-selector > button, button.start-refresh {
    background: #e6e6e6; background-image: none; border: none; box-shadow: none;
    border-radius: 6px; padding: 7px 14px; font-weight: bold;
}
menubutton.start-selector > button:hover, button.start-refresh:hover { background: #dadada; }
menubutton.start-selector > button:disabled, button.start-refresh:disabled { background: #eeeeee; }
button.start-refresh { padding: 7px 10px; }
"""


class StartIcon(Gtk.DrawingArea):
    """Big start-screen glyph: a grey rounded square holding a white frame and a disc."""
    SIZE = 112

    def __init__(self):
        super().__init__(content_width=self.SIZE, content_height=self.SIZE, halign=Gtk.Align.CENTER)
        self.set_draw_func(self.on_draw)

    def on_draw(self, _w, cr, width, height):
        u = min(width, height) / 112.0
        cr.translate((width - 112 * u) / 2, (height - 112 * u) / 2)
        cr.scale(u, u)
        grey = (0.54, 0.54, 0.54)

        def rounded(x, y, w, h, r):
            cr.new_sub_path()
            for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
                cr.arc(cx, cy, r, math.radians(a0), math.radians(a0 + 90))
            cr.close_path()

        rounded(0, 0, 112, 112, 26)
        cr.set_source_rgb(*grey)
        cr.fill()
        # white frame, opened left and right at mid height like a scanner glass
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(9)
        cr.new_path()
        cr.move_to(20, 52); cr.line_to(20, 28); cr.curve_to(20, 23, 23, 20, 28, 20); cr.line_to(84, 20)
        cr.curve_to(89, 20, 92, 23, 92, 28); cr.line_to(92, 52)
        cr.move_to(20, 60); cr.line_to(20, 84); cr.curve_to(20, 89, 23, 92, 28, 92); cr.line_to(84, 92)
        cr.curve_to(89, 92, 92, 89, 92, 84); cr.line_to(92, 60)
        cr.stroke()
        # the disc: a white ring with a white hub
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(5)
        cr.arc(56, 56, 22, 0, 2 * math.pi)
        cr.stroke()
        cr.arc(56, 56, 6, 0, 2 * math.pi)
        cr.fill()


def labeled_button(icon: str | None, text: str, spinner: bool = False, **props) -> Gtk.Button:
    """Button with an icon (or a spinner) and text and a clear gap between them (GTK packs them tightly)."""
    btn = Gtk.Button(**props)
    box = Gtk.Box(spacing=ICON_GAP, halign=Gtk.Align.CENTER)
    if spinner:
        btn.spinner = Gtk.Spinner()
        box.append(btn.spinner)
    else:
        box.append(Gtk.Image.new_from_icon_name(icon))
    btn.text_label = Gtk.Label(label=text)
    box.append(btn.text_label)
    btn.set_child(box)
    return btn


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="gInlay")
        self.set_default_size(1100, 780)
        self.prefs = Prefs.load()
        self.label = self.new_label()
        self.path: str | None = None
        self.print_settings = None
        self.undo_stack: list[str] = []
        self.redo_stack: list[str] = []
        self._last_key = None
        self.selected: Item | None = None
        self.page = 0
        self.drag = None
        self.scale = 1.0
        self.offset = (MARGIN, MARGIN)
        self.entries_dlg = None
        self.prefs_dlg = None
        self.busy = False
        self.job_token = 0
        self.cancel: threading.Event | None = None
        self.folder: str | None = None
        self.actions: dict[str, Gio.SimpleAction] = {}
        self.sources: list[tuple[str, str]] = []    # (id, text) rows of the drive selector
        self._source_id = None

        sidebar = self._build_sidebar()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._build_ready_page(), "ready")
        self.stack.add_named(self._build_editor_page(sidebar), "editor")
        self.set_child(self.stack)
        self.set_titlebar(self._build_header())
        self._add_actions()
        self.reload_drives()
        self.connect("notify::is-active", self.on_active_changed)
        self.stack.set_visible_child_name("ready")
        self.refresh()

    # ------------------------------------------------------------------ actions and header
    def _add_actions(self):
        app = self.get_application()
        table = (
            ("scan", self.on_scan, None), ("stop", self.on_stop, None), ("new", self.on_new, "<Control>n"), ("blank", self.on_blank, None),
            ("open", self.on_open, "<Control>o"), ("save", self.on_save, "<Control>s"),
            ("print", self.on_print, "<Control>p"),
            ("undo", self.undo, "<Control>z"),
            ("redo", self.redo, "<Control>y"), ("insert-text", self.on_insert_text, "<Control>t"),
            ("insert-image", self.on_insert_image, "<Control>i"), ("entries", self.on_entries, None),
            ("prev-sheet", lambda *_: self.go_page(-1), "Page_Up"), ("next-sheet", lambda *_: self.go_page(1), "Page_Down"),
            ("refresh-drives", lambda *_: self.reload_drives(), "F5"), ("preferences", self.on_preferences, "<Control>comma"), ("about", self.on_about, None), ("quit", lambda *_: self.close(), "<Control>q"),
        )
        for name, fn, accel in table:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda _a, _p, fn=fn: fn())
            self.add_action(act)
            self.actions[name] = act
            if accel:
                app.set_accels_for_action(f"win.{name}", [accel])
        source = Gio.SimpleAction.new_stateful("source", GLib.VariantType("s"), GLib.Variant("s", ""))
        source.connect("activate", lambda _a, target: self.on_source_chosen(target.get_string()))
        self.add_action(source)
        self.actions["source"] = source

    def _build_menu(self):
        menu = Gio.Menu()      # each section is set apart by a separator line
        for rows in ((("Open…", "win.open"), ("Preferences", "win.preferences")),
                     (("About gInlay", "win.about"),), (("Quit", "win.quit"),)):
            section = Gio.Menu()
            for text, action in rows:
                section.append(text, action)
            menu.append_section(None, section)
        return menu

    def _build_header(self):
        hb = Gtk.HeaderBar()
        self.header = hb
        hb.set_title_widget(self._build_title())
        self.scan_btn = labeled_button("drive-optical-symbolic", "Scan", action_name="win.scan",
                                       tooltip_text="Scan the selected drive or folder")
        self.scan_btn.add_css_class("scan-button")
        self.empty_btn = labeled_button("document-new-symbolic", "Empty label", action_name="win.blank",
                                        tooltip_text="Design a label without scanning anything")
        self.back_btn = icon_button("go-previous-symbolic", action_name="win.new",
                                    tooltip_text="Back to the start screen")
        self.stop_btn = labeled_button(None, "Stop", spinner=True, action_name="win.stop",
                                       tooltip_text="Stop scanning", visible=False)
        self.stop_btn.add_css_class("destructive-action")
        self.gear = Gtk.MenuButton(icon_name="view-more-symbolic", popover=self._build_settings_popover(),
                                   tooltip_text="Scan settings")
        for w in (self.scan_btn, self.stop_btn, self.gear, self.empty_btn, self.back_btn):
            hb.pack_start(w)
        self.ready_only = [self.scan_btn, self.empty_btn, self.gear]
        hb.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=self._build_menu(), tooltip_text="Menu"))
        self.editor_only = [self.back_btn]
        for icon, action, tip in (("document-print-symbolic", "win.print", "Print… (Ctrl+P)"),
                                  ("document-save-symbolic", "win.save", "Save (Ctrl+S)")):
            b = icon_button(icon, action_name=action, tooltip_text=tip)
            hb.pack_end(b)
            self.editor_only.append(b)
        return hb

    def _build_title(self):
        """The app name with the file name under it."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        title = Gtk.Label(label="gInlay")
        title.add_css_class("title")
        self.subtitle = Gtk.Label(visible=False)
        self.subtitle.add_css_class("subtitle")
        box.append(title)
        box.append(self.subtitle)
        return box

    def _build_settings_popover(self):
        g = Gtk.Grid(row_spacing=8, column_spacing=10, **margins(14))
        self.c_folders = Gtk.CheckButton(label="Folders only")
        self.c_archives = Gtk.CheckButton(label="Look inside zip and tar archives")
        self.s_levels = Gtk.SpinButton.new_with_range(1, 12, 1)
        self.s_levels.set_value(2)
        self.s_levels.connect("value-changed", self.on_rescan)
        g.attach(Gtk.Label(label="Folder levels", xalign=1), 0, 0, 1, 1)
        g.attach(self.s_levels, 1, 0, 1, 1)
        for r, w in enumerate((self.c_folders, self.c_archives), start=1):
            g.attach(w, 0, r, 2, 1)
        for w in (self.c_folders, self.c_archives):
            w.connect("toggled", self.on_rescan)
        return Gtk.Popover(child=g)

    # ------------------------------------------------------------------ pages
    def _build_ready_page(self):
        """Start screen: big icon, 'Ready to Scan', and the drive/folder selector with a refresh button.
        Scan and Empty label are in the header bar."""
        add_css(START_CSS)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, halign=Gtk.Align.CENTER,
                      valign=Gtk.Align.CENTER, hexpand=True, vexpand=True)
        self.start_icon = StartIcon()
        self.start_title = Gtk.Label()
        self.start_title.set_markup('<span size="xx-large" weight="bold">Ready to Scan</span>')
        self.source_button = Gtk.MenuButton(always_show_arrow=True)
        self.source_button.add_css_class("start-selector")
        self.source_button.set_size_request(260, -1)
        refresh = icon_button("view-refresh-symbolic", action_name="win.refresh-drives",
                              tooltip_text="Refresh")
        refresh.add_css_class("start-refresh")
        self.start_row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        self.start_row.append(self.source_button)
        self.start_row.append(refresh)
        # Only shown while a scan is running.
        self.ready_hint = Gtk.Label(visible=False)
        self.ready_hint.add_css_class("dim-label")
        for w in (self.start_icon, self.start_title, self.start_row, self.ready_hint):
            box.append(w)
        self.ready_box = box
        return box

    def _build_editor_page(self, sidebar):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body = Gtk.Box()
        body.append(Gtk.ScrolledWindow(child=sidebar, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                       propagate_natural_width=True, hexpand=False))
        body.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        body.append(self._build_preview())
        page.append(body)
        page.append(self._build_bottom_bar())
        return page

    def _build_preview(self):
        self.area = Gtk.DrawingArea(focusable=True, hexpand=True, vexpand=True)
        self.area.set_draw_func(self.on_draw)
        self.area.set_size_request(240, 320)
        self.area.set_has_tooltip(True)
        self.area.connect("query-tooltip", self.on_query_tooltip)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", lambda g, n, x, y: self.on_press(x, y, g.get_current_button(), n))
        drag = Gtk.GestureDrag()
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", lambda *_: self.on_release())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, keyval, *_: self.on_key(keyval))
        for controller in (click, drag, keys):
            self.area.add_controller(controller)
        drag.group(click)     # one button press feeds both
        return self.area

    def _on_drag_update(self, gesture, dx, dy):
        _ok, x, y = gesture.get_start_point()
        self.on_motion(x + dx, y + dy, gesture.get_current_event_state())

    def _build_bottom_bar(self):
        bar = Gtk.ActionBar()
        # status on the left, undo/redo centred, sheet navigation on the right
        self.status = Gtk.Label(xalign=0)
        self.status.add_css_class("dim-label")
        bar.pack_start(self.status)
        centre = Gtk.Box(spacing=6)
        for icon, action, tip in (("edit-undo-symbolic", "win.undo", "Undo (Ctrl+Z)"),
                                  ("edit-redo-symbolic", "win.redo", "Redo (Ctrl+Y)")):
            centre.append(icon_button(icon, action_name=action, tooltip_text=tip, has_frame=False))
        bar.set_center_widget(centre)
        self.centre = centre
        self.sheet_label = Gtk.Label()
        nxt = icon_button("go-next-symbolic", action_name="win.next-sheet", tooltip_text="Next sheet (Page Down)")
        prv = icon_button("go-previous-symbolic", action_name="win.prev-sheet", tooltip_text="Previous sheet (Page Up)")
        bar.pack_end(nxt)
        bar.pack_end(self.sheet_label)
        bar.pack_end(prv)
        return bar

    def _build_sidebar(self):
        """Preferences-style sidebar: bold section headings over rounded cards of label-left, control-right rows."""
        install_css()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, **margins(14))
        box.set_size_request(290, -1)

        def heading(text):
            lab = Gtk.Label(xalign=0, margin_top=12, margin_bottom=5, margin_start=2)
            lab.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
            box.append(lab)

        def card(*rows):
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            c.add_css_class("prefs-card")
            for i, r in enumerate(rows):
                if i:
                    c.append(Gtk.Separator())
                c.append(r)
            box.append(c)
            return c

        def row(title, control, expand=False):
            r = Gtk.Box(spacing=10, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
            r.set_size_request(-1, 30)
            r.append(Gtk.Label(label=title, xalign=0, hexpand=not expand))
            if isinstance(control, Gtk.Entry):  # clicking the row name puts the cursor in the field
                click = Gtk.GestureClick()
                click.connect("released", lambda *_: control.grab_focus())
                r.add_controller(click)
            control.set_valign(Gtk.Align.CENTER)
            control.set_hexpand(expand)
            r.append(control)
            return r

        self.c_kind = FormatSwitcher(FORMAT_NAMES)
        self.c_kind.set_active_id(self.label.kind)
        self.e_spine = Gtk.Entry(max_length=256, width_chars=12, xalign=1.0)
        self.e_font = Gtk.FontDialogButton(dialog=Gtk.FontDialog(),
                                           font_desc=Pango.FontDescription(self.label.font))
        self.e_font.add_css_class("flat")
        self.c_rules = Gtk.Switch(active=True)
        self.c_crop = Gtk.Switch(active=True)
        self.c_back = Choice([("same", "Same as bottom"), ("continue", "Second page")], "same",
                             tooltip_text="Repeat the front list on the back side, or continue the list there as a second page")

        box.append(self.c_kind)
        heading("Content")

        def tool_row(icon, text, action, tip):
            btn = labeled_button(icon, text, action_name=action, tooltip_text=tip, has_frame=False)
            btn.get_child().set_halign(Gtk.Align.START)
            btn.set_size_request(-1, 30)
            return btn
        self.tool_buttons = [
            tool_row("view-list-symbolic", "Files and folders", "win.entries", "Edit the file list"),
            tool_row("insert-text-symbolic", "Add text", "win.insert-text", "Add text (Ctrl+T)"),
            tool_row("insert-image-symbolic", "Add image", "win.insert-image", "Add image (Ctrl+I)")]
        card(*self.tool_buttons)
        heading("Text")
        text_card = card(row("Spine text", self.e_spine, expand=True), row("Font", self.e_font),
                         row("Back side", self.c_back))
        self.back_row = text_card.get_last_child()
        heading("Print")
        card(row("Ruled lines", self.c_rules), row("Crop marks", self.c_crop))
        self._connect_sidebar()
        return box

    def _connect_sidebar(self):
        """The controls that change the label, each with its signal and handler."""
        self.edit_signals = [(self.c_kind, self.c_kind.connect("changed", self.on_kind))]
        for w, signal in ((self.c_back, "notify::selected"), (self.e_spine, "changed"),
                          (self.e_font, "notify::font-desc"), (self.c_rules, "notify::active"),
                          (self.c_crop, "notify::active")):
            self.edit_signals.append((w, w.connect(signal, self.on_edit, w)))

    def on_active_changed(self, *_):
        """Re-check the drives whenever the window regains focus (a disc may have been inserted)."""
        if self.is_active() and not self.busy and self.stack.get_visible_child_name() == "ready":
            self.reload_drives()

    # ------------------------------------------------------------------ drive selector
    def reload_drives(self):
        keep, listed = self._source_id, self.sources
        self.sources = []
        for d in drives.list_drives():
            media = drives.inspect(d.device)
            what = {"none": "no disc", "audio": "audio CD (not supported)", "data": media.label or "data disc"}[media.kind]
            self.sources.append((f"dev:{d.device}", f"{d.name} — {what}"))
        if self.folder:
            self.sources.append((FOLDER, f"Folder: {os.path.basename(self.folder.rstrip('/')) or self.folder}"))
        first = self.sources[0][0] if self.sources else None
        self.sources.append((CHOOSE, "Choose folder…"))
        if self.sources != listed:      # replacing the menu closes it, so only do that when the drives changed
            self.source_button.set_menu_model(self._source_menu())
        self.set_source(keep if self._has_source(keep) else first)

    def _source_menu(self):
        menu = Gio.Menu()
        for sid, text in self.sources:
            item = Gio.MenuItem.new(text.replace("_", "__"), None)
            item.set_action_and_target_value("win.source", GLib.Variant("s", sid))
            menu.append_item(item)
        return menu

    def _has_source(self, sid):
        return any(s == sid for s, _text in self.sources)

    def set_source(self, sid):
        self._source_id = sid
        self.actions["source"].set_state(GLib.Variant("s", sid or ""))
        self.source_button.set_label(next((t for s, t in self.sources if s == sid), "Choose folder…"))

    def on_source_chosen(self, sid):
        if sid != CHOOSE:
            self.set_source(sid)
            return
        self.choose_folder(self.use_folder)

    def use_folder(self, path):
        self.folder = path
        self.reload_drives()
        self.set_source(FOLDER)

    def choose_folder(self, then):
        dlg = Gtk.FileDialog(title="Choose a folder to catalogue", accept_label="Choose")
        self._ask_path(dlg.select_folder, dlg.select_folder_finish, then)

    def _ask_path(self, ask, finish, then):
        """Show a file dialog; then(path) runs unless it is dismissed."""
        def answered(_dialog, result):
            try:
                chosen = finish(result)
            except GLib.Error:       # dismissed
                return
            then(chosen.get_path())
        ask(self, None, answered)

    # ------------------------------------------------------------------ undo / redo
    def snapshot(self, key=None):
        """Remember the current label before a change. Same key twice in a row = one undo step."""
        if key is not None and key == self._last_key:
            return
        self._last_key = key
        self.undo_stack.append(self.label.to_json())
        del self.undo_stack[:-UNDO_LIMIT]
        self.redo_stack.clear()

    def _restore(self, text):
        self.label = Label.from_json(text)
        self.selected = None
        self._last_key = None
        self.load_into_ui()
        if self.entries_dlg:
            self.entries_dlg.reload()
        self.refresh()

    def _step(self, source, other):
        """Restore the newest label on source, keeping the current one on other."""
        if source:
            other.append(self.label.to_json())
            self._restore(source.pop())

    def undo(self, *_):
        self._step(self.undo_stack, self.redo_stack)

    def redo(self, *_):
        self._step(self.redo_stack, self.undo_stack)

    def revert_last(self):
        """Drop the last snapshot's change without offering redo (used when a dialog is cancelled)."""
        if self.undo_stack:
            self._restore(self.undo_stack.pop())

    # ------------------------------------------------------------------ model <-> UI
    def on_edit(self, *args):
        src = args[-1]
        self.snapshot(("edit", id(src)))
        L = self.label
        L.spine_text = self.e_spine.get_text()
        L.show_rules = self.c_rules.get_active()
        L.crop_marks = self.c_crop.get_active()
        L.back_mode = self.c_back.get_key()
        font = self.e_font.get_font_desc()
        if font and src is self.e_font:
            L.font = font.to_string()
        self.refresh()

    def on_kind(self, combo):
        kind = combo.get_active_id()
        if kind and kind != self.label.kind:
            self.snapshot()
            self.label.kind = kind
            self.selected = None
            self.refresh()

    def scan_options(self):
        return dict(levels=int(self.s_levels.get_value()), folders_only=self.c_folders.get_active(),
                    scan_archives=self.c_archives.get_active())

    def on_rescan(self, *_):
        if self.label.root and os.path.isdir(self.label.root) and not self.busy:
            self.scan_path_async(self.label.root)

    def load_into_ui(self):
        L = self.label
        for w, handler in self.edit_signals:
            w.handler_block(handler)
        self.c_back.set_key(L.back_mode)
        self.e_spine.set_text(L.spine_text)
        self.c_rules.set_active(L.show_rules)
        self.c_crop.set_active(L.crop_marks)
        self.e_font.set_font_desc(Pango.FontDescription(L.font))
        self.c_kind.set_active_id(L.kind)
        for w, handler in self.edit_signals:
            w.handler_unblock(handler)

    def go_page(self, delta):
        self.page = min(max(self.page + delta, 0), page_count(self.label) - 1)
        self.selected = None
        self.refresh()

    def refresh(self):
        self.back_row.set_visible(self.label.kind == "standard")
        self.page = min(self.page, page_count(self.label) - 1)
        self.area.queue_draw()
        n, pages = len(self.label.visible_entries()), page_count(self.label)
        editor = self.stack.get_visible_child_name() == "editor"
        self._update_header(editor)
        self.status.set_text(f"{n} entries · {FORMAT_NAMES[self.label.kind]}")
        self.sheet_label.set_text(f"Sheet {self.page + 1} of {pages}" if pages > 1 else "")
        self._update_actions(editor, pages)

    def _update_header(self, editor):
        name = os.path.basename(self.path) if self.path else "Untitled"
        self.subtitle.set_text(name if editor else "")
        self.subtitle.set_visible(editor)
        for w in self.editor_only:
            w.set_visible(editor)
        for w in self.ready_only:
            w.set_visible(not editor and not (self.busy and w is not self.gear))
        self.stop_btn.set_visible(self.busy)

    def _update_actions(self, editor, pages):
        enabled = {"undo": bool(self.undo_stack), "redo": bool(self.redo_stack), "save": editor, "print": editor,
                   "scan": not self.busy, "stop": self.busy, "prev-sheet": editor and self.page > 0,
                   "next-sheet": editor and self.page < pages - 1,
                   "insert-text": True, "insert-image": True, "entries": editor}
        for name, on in enabled.items():
            if name in self.actions:
                self.actions[name].set_enabled(on)

    def show_editor(self):
        self.stack.set_visible_child_name("editor")
        self.refresh()

    # ------------------------------------------------------------------ drawing and mouse
    def sheet_size(self):
        return PAGE

    def on_draw(self, _area, cr, width, height):
        pw, ph = self.sheet_size()
        # Fit the sheet to the window and centre it; the mouse mapping uses the same offset.
        self.scale = max(min((width - 2 * MARGIN) / pw, (height - 2 * MARGIN) / ph), 0.05)
        self.offset = ((width - pw * self.scale) / 2, (height - ph * self.scale) / 2)
        cr.set_source_rgb(0.85, 0.85, 0.85)
        cr.paint()
        cr.translate(*self.offset)
        cr.scale(self.scale, self.scale)
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(0, 0, pw, ph)
        cr.fill()
        draw_label(cr, self.label, self.page)
        if self.selected in self.label.items and self.page == 0:
            x, y, w, h = item_rect(self.selected)
            cr.set_source_rgb(0.1, 0.4, 0.9)
            cr.set_line_width(1 / self.scale)
            cr.set_dash([4 / self.scale, 3 / self.scale])
            cr.rectangle(x, y, w, h)
            cr.stroke()
            cr.set_dash([])
            hs = HANDLE / self.scale
            cr.rectangle(x + w - hs, y + h - hs, hs, hs)
            cr.fill()

    def to_inches(self, ex, ey):
        s = self.scale * PT
        return (ex - self.offset[0]) / s, (ey - self.offset[1]) / s

    def item_at(self, ix, iy):
        if self.page:
            return None
        for it in reversed(self.label.items):
            if it.x <= ix <= it.x + it.w and it.y <= iy <= it.y + it.h:
                return it
        return None

    def in_handle(self, it, ix, iy):
        hs = HANDLE / (self.scale * PT)
        return it.x + it.w - hs <= ix <= it.x + it.w and it.y + it.h - hs <= iy <= it.y + it.h

    def on_press(self, x, y, button=1, n_press=1):
        self.area.grab_focus()
        ix, iy = self.to_inches(x, y)
        it = self.selected if (self.selected in self.label.items and self.in_handle(self.selected, ix, iy)) \
            else self.item_at(ix, iy)
        self.selected = it
        self.area.queue_draw()
        if it is None:
            return
        if button == 3:
            self.popup_menu(x, y)
        elif button == 1:
            self._press_item(it, n_press, ix, iy)

    def _press_item(self, it, n_press, ix, iy):
        """Left button on an item: double click edits text, otherwise a drag starts."""
        if n_press == 2 and it.kind == "text":
            self.drag = None
            self.edit_item(it)
        else:
            mode = "resize" if self.in_handle(it, ix, iy) else "move"
            self.drag = {"mode": mode, "start": (ix, iy), "orig": (it.x, it.y, it.w, it.h), "moved": False}

    def on_motion(self, x, y, state=0):
        if not self.drag or not self.selected:
            return
        d = self.drag
        ix, iy = self.to_inches(x, y)
        dx, dy = ix - d["start"][0], iy - d["start"][1]
        if not d["moved"]:
            if abs(dx) + abs(dy) < PX * 2:
                return
            self.snapshot()
            d["moved"] = True
        drag = self._move_item if d["mode"] == "move" else self._resize_item
        drag(self.selected, d["orig"], dx, dy, bool(state & Gdk.ModifierType.SHIFT_MASK))
        self.refresh()

    @staticmethod
    def _move_item(it, orig, dx, dy, shift):
        if shift:  # snap to horizontal or vertical motion
            dx, dy = (dx, 0) if abs(dx) >= abs(dy) else (0, dy)
        it.x, it.y = orig[0] + dx, orig[1] + dy

    @staticmethod
    def _resize_item(it, orig, dx, dy, shift):
        _x, _y, ow, oh = orig
        w, h = max(ow + dx, 0.1), max(oh + dy, 0.1)
        if shift and ow > 0:
            h = w * (oh / ow)
        it.w, it.h = w, h
        if it.kind == "text":
            it.autosize = False

    def on_query_tooltip(self, widget, x, y, _kb, tooltip):
        """Only items (text, images) can be dragged, so only they get a hint."""
        it = self.item_at(*self.to_inches(x, y))
        if it is None:
            return False
        tooltip.set_text("Drag to move, drag the bottom-right corner to resize (Shift keeps the shape), "
                         "arrow keys nudge, Delete removes, right-click for more"
                         + (", double-click edits" if it.kind == "text" else ""))
        return True

    def on_release(self):
        self.drag = None

    def on_key(self, keyval):
        it = self.selected if self.selected in self.label.items else None
        if it is None:
            return False
        step = {Gdk.KEY_Left: (-PX, 0), Gdk.KEY_Right: (PX, 0), Gdk.KEY_Up: (0, -PX), Gdk.KEY_Down: (0, PX)}
        if keyval in step:
            self.snapshot("nudge")
            it.x, it.y = it.x + step[keyval][0], it.y + step[keyval][1]
            self.refresh()
            return True
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.delete_item(it)
            return True
        if keyval == Gdk.KEY_Escape:
            self.selected = None
            self.area.queue_draw()
            return True
        return False

    def item_commands(self, it):
        """(text, function) rows of the context menu of an item."""
        rows = [("Edit text…", lambda: self.edit_item(it))] if it.kind == "text" else []
        rows += [("Center on label", lambda: self.center_item(it)),
                 ("Place below the text" if it.layer == "above" else "Place above the text", lambda: self.toggle_layer(it))]
        if it.kind == "image":
            rows += [("Remove background" if it.background else "Make background", lambda: self.toggle_background(it)),
                     ("Effects…", lambda: EffectsDialog(self, it))]
        return rows + [("Bring to front", lambda: self.to_front(it)), ("Delete", lambda: self.delete_item(it))]

    def popup_menu(self, x, y):
        menu, group = Gio.Menu(), Gio.SimpleActionGroup()
        for n, (text, fn) in enumerate(self.item_commands(self.selected)):
            act = Gio.SimpleAction.new(str(n), None)
            act.connect("activate", lambda _a, _p, fn=fn: fn())
            group.add_action(act)
            menu.append(text, f"item.{n}")
        self.area.insert_action_group("item", group)
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_parent(self.area)
        pop.set_has_arrow(False)
        pop.set_halign(Gtk.Align.START)
        at = Gdk.Rectangle()
        at.x, at.y, at.width, at.height = int(x), int(y), 1, 1
        pop.set_pointing_to(at)
        # unparent after the chosen action has run
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() or False))
        pop.popup()
        return pop

    # ------------------------------------------------------------------ item operations
    def delete_item(self, it):
        self.snapshot()
        self.label.items.remove(it)
        self.selected = None
        self.refresh()

    def center_item(self, it):
        self.snapshot()
        panels = build_panels(self.label)
        cx, cy = it.x + it.w / 2, it.y + it.h / 2
        p = next((p for p in panels if p.x / PT <= cx <= (p.x + p.w) / PT and p.y / PT <= cy <= (p.y + p.h) / PT),
                 panels[0])
        it.x, it.y = (p.x + p.w / 2) / PT - it.w / 2, (p.y + p.h / 2) / PT - it.h / 2
        self.refresh()

    def toggle_layer(self, it):
        self.snapshot()
        it.layer = "below" if it.layer == "above" else "above"
        self.refresh()

    def toggle_background(self, it):
        self.snapshot()
        it.background = not it.background
        self.refresh()

    def to_front(self, it):
        self.snapshot()
        self.label.items.remove(it)
        self.label.items.append(it)
        self.refresh()

    def first_panel_center(self):
        p = build_panels(self.label)[0]
        return (p.x + p.w / 2) / PT, (p.y + p.h / 2) / PT

    def on_insert_text(self, *_):
        self.show_editor()
        cx, cy = self.first_panel_center()
        it = Item(kind="text", text="Text", font="Sans 12")
        it.w, it.h = measure_text_item(it)
        it.x, it.y = cx - it.w / 2, cy - it.h / 2
        self.snapshot()
        self.label.items.append(it)
        self.selected = it
        self.refresh()
        return self.run_text_dialog(it)

    def edit_item(self, it):
        self.snapshot()
        return self.run_text_dialog(it)

    def run_text_dialog(self, it):
        """Edit a text item; cancelling takes back the change made since the last snapshot."""
        return TextDialog(self, it, lambda ok: None if ok else self.revert_last())

    def on_insert_image(self, *_):
        flt = Gtk.FileFilter(name=IMAGE_FILTER_NAME)
        flt.add_pixbuf_formats()
        dlg = Gtk.FileDialog(title="Insert image", accept_label="Insert", default_filter=flt)
        self._ask_path(dlg.open, dlg.open_finish, self.insert_image)

    def insert_image(self, path):
        self.show_editor()
        size = image_size(path)
        if size is None:
            self.error(f"Cannot read image: {path}")
            return
        w, h = size[0] / 96, size[1] / 96  # treat as 96 dpi
        shrink = min(1.0, 3.0 / w, 3.0 / h)
        w, h = w * shrink, h * shrink
        cx, cy = self.first_panel_center()
        self.snapshot()
        it = Item(kind="image", path=path, x=cx - w / 2, y=cy - h / 2, w=w, h=h)
        self.label.items.append(it)
        self.selected = it
        self.refresh()

    # ------------------------------------------------------------------ file actions
    def new_label(self, kind="standard") -> Label:
        """A fresh label with the comment defaults from Preferences."""
        return Label(kind=kind, comment=self.prefs.comment, show_comment=self.prefs.show_comment,
                     initials=self.prefs.initials)

    def on_new(self, *_):
        self.snapshot()
        self.label = self.new_label(self.label.kind)
        self.path = None
        self.selected = None
        self.load_into_ui()
        self.stack.set_visible_child_name("ready")
        self.reload_drives()
        self.refresh()

    def on_blank(self, *_):
        self.show_editor()

    # ------------------------------------------------------------------ scanning
    def set_busy(self, busy, message=""):
        self.busy = busy
        self.ready_box.set_sensitive(not busy)
        if busy:
            self.stop_btn.spinner.start()
        else:
            self.stop_btn.spinner.stop()
        self.ready_hint.set_text(message)
        self.ready_hint.set_visible(busy)
        self.set_cursor_from_name("wait" if busy else None)
        self.refresh()

    def run_async(self, work, done):
        """Run work(cancel) in a thread, then done(result, exception) on the main loop.
        Stop sets `cancel`; whatever a stopped job still produces is thrown away."""
        self.job_token += 1
        token, cancel = self.job_token, threading.Event()
        self.cancel = cancel

        def target():
            try:
                res, exc = work(cancel), None
            except Cancelled:
                return
            except Exception as e:  # noqa: BLE001 - reported to the user in done()
                res, exc = None, e
            if token == self.job_token:
                GLib.idle_add(lambda: (done(res, exc), False)[1] if token == self.job_token else False)
        threading.Thread(target=target, daemon=True).start()

    def on_stop(self, *_):
        if not self.busy:
            return
        self.job_token += 1          # invalidates the running job
        if self.cancel:
            self.cancel.set()
        self.set_busy(False)

    def on_scan(self, *_):
        sid = self._source_id
        if self.busy:
            return
        if sid and sid.startswith("dev:"):
            self.scan_drive(sid[4:], next((t for s, t in self.sources if s == sid), sid))
        elif sid == FOLDER and self.folder:
            self.scan_path_async(self.folder)
        else:
            self.choose_folder(lambda path: (self.use_folder(path), self.scan_path_async(path)))

    def scan_path_async(self, path, name=""):
        opts = self.scan_options()
        self.set_busy(True, "Scanning…")

        def done(res, exc):
            self.set_busy(False)
            if exc:
                self.error(f"Cannot scan {path}: {exc}")
                return
            self.apply_scan_result(path, *res, name=name)
        self.run_async(lambda cancel: collect(path, cancel=cancel, **opts), done)

    def apply_scan_result(self, path, entries, free, name=""):
        self.snapshot()
        apply_scan(self.label, path, entries, free, name)
        self.load_into_ui()
        if self.entries_dlg:
            self.entries_dlg.reload()
        self.show_editor()

    def do_scan(self, path):
        """Synchronous scan (used by tests and scripts)."""
        self.apply_scan_result(path, *collect(path, **self.scan_options()))

    def scan_drive(self, device, title):
        """Scan the disc in the drive (data discs only)."""
        opts = self.scan_options()
        self.set_busy(True, f"Reading {title.split(' — ')[0]}…")

        def work(cancel):
            media = drives.inspect(device)
            if media.kind == "none":
                raise drives.DriveError(f"There is no disc in {title.split(' — ')[0]}.")
            if media.kind == "audio":
                raise drives.DriveError("Audio CDs are not supported.")
            where = media.mount or drives.mount(device, cancel)
            return where, collect(where, cancel=cancel, **opts), media.label

        def done(res, exc):
            self.set_busy(False)
            if exc:
                self.error(str(exc))
                self.reload_drives()
                return
            where, (entries, free), disc = res
            self.apply_scan_result(where, entries, free, name=disc)
            self.reload_drives()
        self.run_async(work, done)

    def on_entries(self, *_):
        if self.entries_dlg:
            self.entries_dlg.present()
            return
        self.entries_dlg = EntriesDialog(self)
        self.entries_dlg.connect("destroy", lambda *_: setattr(self, "entries_dlg", None))

    def on_open(self, *_):
        dlg = Gtk.FileDialog(title="Open label", accept_label="Open")
        self._ask_path(dlg.open, dlg.open_finish, self.open_path)

    def open_path(self, path):
        try:
            with open(path, encoding="utf-8") as fh:
                new = Label.from_json(fh.read())
        except (OSError, ValueError, TypeError) as exc:
            self.error(f"Cannot open {path}: {exc}")
            return
        self.snapshot()
        self.label, self.path, self.selected = new, path, None
        self.show_editor()
        self.load_into_ui()
        if self.entries_dlg:
            self.entries_dlg.reload()
        self.refresh()

    def on_save(self, *_):
        if self.path:
            self.save_to(self.path)
            return
        dlg = Gtk.FileDialog(title="Save label", accept_label="Save", initial_name="label.ginlay")

        def chosen(path):
            self.path = path
            self.save_to(path)
        self._ask_path(dlg.save, dlg.save_finish, chosen)

    def save_to(self, path):
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.label.to_json())
        except OSError as exc:
            self.error(f"Cannot save: {exc}")
        self.refresh()

    def on_preferences(self, *_):
        if self.prefs_dlg:
            self.prefs_dlg.present()
            return
        self.prefs_dlg = PreferencesDialog(self)
        self.prefs_dlg.connect("destroy", lambda *_: setattr(self, "prefs_dlg", None))

    def on_about(self, *_):
        about = Gtk.AboutDialog(transient_for=self, modal=True, program_name="gInlay", version=__version__,
                                logo_icon_name="org.ginlay.GInlay", comments="CD/DVD label designer and printer",
                                copyright="Copyright 2026 Hristo Iliev", license_type=Gtk.License.APACHE_2_0,
                                website="https://github.com/hsiliev/gInlay")
        about.present()
        name = about.get_focus()
        if isinstance(name, Gtk.Label):     # GTK focuses the program name, which selects all of it
            name.select_region(0, 0)
            about.set_focus(None)
        return about

    def on_print(self, *_):
        op = Gtk.PrintOperation()
        op.set_job_name("gInlay label")
        op.set_n_pages(page_count(self.label))
        op.set_use_full_page(True)  # label offsets are measured from the paper corner
        op.set_unit(Gtk.Unit.POINTS)
        setup = Gtk.PageSetup()
        setup.set_paper_size(Gtk.PaperSize.new(PAPER_NAME))
        op.set_default_page_setup(setup)
        if self.print_settings:
            op.set_print_settings(self.print_settings)
        op.connect("draw-page", lambda o, ctx, n: draw_label(ctx.get_cairo_context(), self.label, n))
        result = op.run(Gtk.PrintOperationAction.PRINT_DIALOG, self)
        if result == Gtk.PrintOperationResult.APPLY:
            self.print_settings = op.get_print_settings()
        elif result == Gtk.PrintOperationResult.ERROR:
            self.error("Printing failed.")

    def error(self, msg):
        Gtk.AlertDialog(message=msg).show(self)


ICON_PATH = os.path.join(os.path.dirname(__file__), "icons", "org.ginlay.GInlay.svg")


class App(Gtk.Application):
    def __init__(self):
        # NON_UNIQUE: every start opens its own window instead of handing over to a running one.
        super().__init__(application_id="org.ginlay.GInlay",
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.NON_UNIQUE)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        # windows get the icon even when it is not installed in a theme
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.dirname(ICON_PATH))
        Gtk.Window.set_default_icon_name("org.ginlay.GInlay")

    def do_activate(self):
        (self.props.active_window or Window(self)).present()

    def do_open(self, files, n, hint):
        win = self.props.active_window or Window(self)
        win.open_path(files[0].get_path())
        win.present()


def main() -> int:
    return App().run(sys.argv)
