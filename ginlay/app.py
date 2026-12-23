"""GTK3 front end, laid out like a document scanner: a header bar with Scan and settings,
a "Ready to Scan" page with a drive selector, then a preview/editor page."""
from __future__ import annotations

import math
import os
import sys
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import drives, jobs  # noqa: E402
from .jobs import Cancelled  # noqa: E402
from .prefs import Prefs  # noqa: E402
from .widgets import FormatSwitcher, install_css  # noqa: E402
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
CHOOSE = "choose"    # source-list id of the "Choose folder…" row
FOLDER = "folder"    # source-list id of the folder that was chosen


START_CSS = b"""
combobox.start-selector button, button.start-refresh {
    background: #e6e6e6; background-image: none; border: none; box-shadow: none;
    border-radius: 6px; padding: 7px 14px; font-weight: bold;
}
combobox.start-selector button:hover, button.start-refresh:hover { background: #dadada; }
combobox.start-selector button:disabled, button.start-refresh:disabled { background: #eeeeee; }
button.start-refresh { padding: 7px 10px; }
"""


class StartIcon(Gtk.DrawingArea):
    """Big start-screen glyph: a grey rounded square holding a white frame and a disc."""
    SIZE = 112

    def __init__(self):
        super().__init__()
        self.set_size_request(self.SIZE, self.SIZE)
        self.set_halign(Gtk.Align.CENTER)
        self.connect("draw", self.on_draw)

    def on_draw(self, _w, cr):
        a = self.get_allocation()
        u = min(a.width, a.height) / 112.0
        cr.translate((a.width - 112 * u) / 2, (a.height - 112 * u) / 2)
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
    box = Gtk.Box(spacing=ICON_GAP)
    if spinner:
        btn.spinner = Gtk.Spinner()
        box.pack_start(btn.spinner, False, False, 0)
    else:
        box.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON), False, False, 0)
    label = Gtk.Label(label=text)
    box.pack_start(label, False, False, 0)
    btn.add(box)
    box.show_all()  # needed for buttons that start hidden with no_show_all, or their content never appears
    btn.text_label = label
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
        self.sources = Gtk.ListStore(str, str)      # id, text: shared by both drive selectors
        self.source_combos: list[Gtk.ComboBox] = []
        self._source_id = None

        sidebar = self._build_sidebar()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._build_ready_page(), "ready")
        self.stack.add_named(self._build_editor_page(sidebar), "editor")
        self.add(self.stack)
        self.set_titlebar(self._build_header())
        self._add_actions()
        self.reload_drives()
        self.connect("notify::is-active", self.on_active_changed)
        self.show_all()
        self.stack.set_visible_child_name("ready")
        self.refresh()

    # ------------------------------------------------------------------ actions and header
    def _add_actions(self):
        app = self.get_application()
        table = (
            ("scan", self.on_scan, None), ("stop", self.on_stop, None), ("new", self.on_new, "<Primary>n"), ("blank", self.on_blank, None),
            ("open", self.on_open, "<Primary>o"), ("save", self.on_save, "<Primary>s"),
            ("print", self.on_print, "<Primary>p"),
            ("undo", self.undo, "<Primary>z"),
            ("redo", self.redo, "<Primary>y"), ("insert-text", self.on_insert_text, "<Primary>t"),
            ("insert-image", self.on_insert_image, "<Primary>i"), ("entries", self.on_entries, None),
            ("prev-sheet", lambda *_: self.go_page(-1), "Page_Up"), ("next-sheet", lambda *_: self.go_page(1), "Page_Down"),
            ("refresh-drives", lambda *_: self.reload_drives(), "F5"), ("preferences", self.on_preferences, "<Primary>comma"), ("quit", lambda *_: self.close(), "<Primary>q"),
        )
        for name, fn, accel in table:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda _a, _p, fn=fn: fn())
            self.add_action(act)
            self.actions[name] = act
            if accel:
                app.set_accels_for_action(f"win.{name}", [accel])

    def _build_menu(self):
        menu = Gio.Menu()      # one flat list: sections would draw separator lines
        for text, action in (("Open…", "win.open"), ("Preferences", "win.preferences"), ("Quit", "win.quit")):
            menu.append(text, action)
        return menu

    def _build_header(self):
        hb = Gtk.HeaderBar(show_close_button=True, title="gInlay")
        self.header = hb
        self.scan_btn = labeled_button("drive-optical-symbolic", "Scan", action_name="win.scan",
                                       tooltip_text="Scan the selected drive or folder")
        self.scan_btn.get_style_context().add_class("scan-button")
        self.empty_btn = labeled_button("document-new-symbolic", "Empty label", action_name="win.blank",
                                        tooltip_text="Design a label without scanning anything")
        self.new_btn = labeled_button("document-new-symbolic", "New label", action_name="win.new",
                                      tooltip_text="Start a new label (Ctrl+N)")
        self.stop_btn = labeled_button(None, "Stop", spinner=True, action_name="win.stop",
                                       tooltip_text="Stop scanning")
        self.stop_btn.get_style_context().add_class("destructive-action")
        self.gear = Gtk.MenuButton(popover=self._build_settings_popover(), tooltip_text="Scan settings")
        self.gear.set_image(Gtk.Image.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.BUTTON))
        for w in (self.scan_btn, self.empty_btn, self.new_btn, self.stop_btn, self.gear):
            hb.pack_start(w)
        self.stop_btn.set_no_show_all(True)
        self.ready_only = [self.scan_btn, self.empty_btn, self.gear]
        menu = Gtk.MenuButton(menu_model=self._build_menu(), tooltip_text="Menu")
        menu.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        hb.pack_end(menu)
        self.editor_only = [self.new_btn]
        for icon, action, tip in (("document-print-symbolic", "win.print", "Print… (Ctrl+P)"),
                                  ("document-save-symbolic", "win.save", "Save (Ctrl+S)")):
            b = Gtk.Button(action_name=action, tooltip_text=tip)
            b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            hb.pack_end(b)
            self.editor_only.append(b)
        return hb

    def _source_combo(self):
        combo = Gtk.ComboBox(model=self.sources, id_column=0)
        cell = Gtk.CellRendererText()
        combo.pack_start(cell, True)
        combo.add_attribute(cell, "text", 1)
        combo.connect("changed", self.on_source_changed)
        self.source_combos.append(combo)
        return combo

    def _build_settings_popover(self):
        pop = Gtk.Popover()
        g = Gtk.Grid(row_spacing=8, column_spacing=10, margin=14)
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
        g.show_all()
        pop.add(g)
        return pop

    # ------------------------------------------------------------------ pages
    def _build_ready_page(self):
        """Start screen: big icon, 'Ready to Scan', and the drive/folder selector with a refresh button.
        Scan and Empty label are in the header bar."""
        css = Gtk.CssProvider()
        css.load_from_data(START_CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, halign=Gtk.Align.CENTER,
                      valign=Gtk.Align.CENTER)
        self.start_icon = StartIcon()
        self.start_title = Gtk.Label()
        self.start_title.set_markup('<span size="xx-large" weight="bold">Ready to Scan</span>')
        combo = self._source_combo()
        combo.get_style_context().add_class("start-selector")
        combo.set_size_request(260, -1)
        refresh = Gtk.Button(action_name="win.refresh-drives", tooltip_text="Look for drives again (F5)")
        refresh.get_style_context().add_class("start-refresh")
        refresh.set_image(Gtk.Image.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON))
        self.start_row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        self.start_row.pack_start(combo, False, False, 0)
        self.start_row.pack_start(refresh, False, False, 0)
        # Only shown while a scan is running.
        self.ready_hint = Gtk.Label(no_show_all=True)
        self.ready_hint.get_style_context().add_class("dim-label")
        for w in (self.start_icon, self.start_title, self.start_row, self.ready_hint):
            box.pack_start(w, False, False, 0)
        self.ready_box = box
        return box

    def _build_editor_page(self, sidebar):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body = Gtk.Box()
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_width=True,
                                hexpand=False)
        sc.add(sidebar)
        body.pack_start(sc, False, False, 0)
        body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        self.area = Gtk.DrawingArea(can_focus=True)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                             Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.area.connect("draw", self.on_draw)
        self.area.connect("button-press-event", self.on_press)
        self.area.connect("button-release-event", self.on_release)
        self.area.connect("motion-notify-event", self.on_motion)
        self.area.connect("key-press-event", self.on_key)
        self.area.set_has_tooltip(True)
        self.area.connect("query-tooltip", self.on_query_tooltip)
        self.area.set_size_request(240, 320)
        self.area.set_hexpand(True)
        self.area.set_vexpand(True)
        body.pack_start(self.area, True, True, 0)
        page.pack_start(body, True, True, 0)

        bar = Gtk.ActionBar()

        # status on the left, undo/redo centred, sheet navigation on the right
        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("dim-label")
        bar.pack_start(self.status)
        centre = Gtk.Box(spacing=6)
        for icon, action, tip in (("edit-undo-symbolic", "win.undo", "Undo (Ctrl+Z)"),
                                  ("edit-redo-symbolic", "win.redo", "Redo (Ctrl+Y)")):
            b = Gtk.Button(action_name=action, tooltip_text=tip, relief=Gtk.ReliefStyle.NONE)
            b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            centre.pack_start(b, False, False, 0)
        bar.set_center_widget(centre)
        self.sheet_label = Gtk.Label()
        nxt = Gtk.Button(action_name="win.next-sheet", tooltip_text="Next sheet (Page Down)")
        nxt.set_image(Gtk.Image.new_from_icon_name("go-next-symbolic", Gtk.IconSize.BUTTON))
        prv = Gtk.Button(action_name="win.prev-sheet", tooltip_text="Previous sheet (Page Up)")
        prv.set_image(Gtk.Image.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON))
        bar.pack_end(nxt)
        bar.pack_end(self.sheet_label)
        bar.pack_end(prv)
        page.pack_start(bar, False, False, 0)
        return page

    def _build_sidebar(self):
        """Preferences-style sidebar: bold section headings over rounded cards of label-left, control-right rows."""
        install_css()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=14, spacing=0)
        box.set_size_request(290, -1)

        def heading(text):
            lab = Gtk.Label(xalign=0, margin_top=12, margin_bottom=5, margin_start=2)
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

        def row(title, control, expand=False):
            r = Gtk.Box(spacing=10, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
            r.set_size_request(-1, 30)
            lab = Gtk.Label(label=title, xalign=0)
            r.pack_start(lab, not expand, not expand, 0)
            if isinstance(control, Gtk.Entry):  # clicking the row name puts the cursor in the field
                ev = Gtk.EventBox()
                ev.add(r)
                ev.connect("button-press-event", lambda *_: (control.grab_focus(), False)[1])
                r.show_all()
                row_widget = ev
            else:
                row_widget = r
            control.set_valign(Gtk.Align.CENTER)
            r.pack_end(control, expand, expand, 0)
            return row_widget

        self.c_kind = FormatSwitcher(FORMAT_NAMES)
        self.c_kind.set_active_id(self.label.kind)
        self.e_spine = Gtk.Entry(max_length=256, width_chars=12, xalign=1.0)
        self.e_font = Gtk.FontButton(font=self.label.font)
        self.e_font.set_use_font(False)
        self.e_font.get_style_context().add_class("flat")
        self.c_rules = Gtk.Switch(active=True)
        self.c_crop = Gtk.Switch(active=True)
        self.c_back = Gtk.ComboBoxText()
        self.c_back.append("same", "Same as bottom")
        self.c_back.append("continue", "Second page")
        self.c_back.set_active_id("same")
        self.c_back.set_tooltip_text("Repeat the front list on the back side, or continue the list there as a second page")

        box.pack_start(self.c_kind, False, False, 0)
        heading("Content")

        def tool_row(icon, text, action, tip):
            btn = labeled_button(icon, text, action_name=action, tooltip_text=tip, relief=Gtk.ReliefStyle.NONE,
                                 halign=Gtk.Align.FILL)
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
        self.back_row = text_card.get_children()[-1]
        heading("Print")
        card(row("Ruled lines", self.c_rules), row("Crop marks", self.c_crop))

        self.c_kind.connect("changed", self.on_kind)
        self.c_back.connect("changed", self.on_edit, self.c_back)
        for w in (self.e_spine,):
            w.connect("changed", self.on_edit, w)
        self.e_font.connect("font-set", self.on_edit, self.e_font)
        for w in (self.c_rules, self.c_crop):
            w.connect("notify::active", self.on_edit, w)
        return box

    def on_active_changed(self, *_):
        """Re-check the drives whenever the window regains focus (a disc may have been inserted)."""
        if self.is_active() and not self.busy and self.stack.get_visible_child_name() == "ready":
            self.reload_drives()

    # ------------------------------------------------------------------ drive selector
    def reload_drives(self):
        keep = self._source_id
        self.sources.clear()
        for d in drives.list_drives():
            media = drives.inspect(d.device)
            what = {"none": "no disc", "audio": "audio CD (not supported)", "data": media.label or "data disc"}[media.kind]
            self.sources.append([f"dev:{d.device}", f"{d.name} — {what}"])
        if self.folder:
            self.sources.append([FOLDER, f"Folder: {os.path.basename(self.folder.rstrip('/')) or self.folder}"])
        self.sources.append([CHOOSE, "Choose folder…"])
        self.set_source(keep if keep and self._has_source(keep) else self.sources[0][0] if len(self.sources) > 1 else CHOOSE)

    def _has_source(self, sid):
        return any(r[0] == sid for r in self.sources)

    def set_source(self, sid):
        self._source_id = sid if sid != CHOOSE else self._source_id
        for c in self.source_combos:
            c.handler_block_by_func(self.on_source_changed)
            c.set_active_id(self._source_id)
            c.handler_unblock_by_func(self.on_source_changed)

    def on_source_changed(self, combo):
        sid = combo.get_active_id()
        if sid is None:
            return
        if sid != CHOOSE:
            self.set_source(sid)
            return
        previous = self._source_id
        path = self.choose_folder()
        if path:
            self.folder = path
            self.reload_drives()
            self.set_source(FOLDER)
        else:
            self.set_source(previous)

    def choose_folder(self):
        dlg = Gtk.FileChooserDialog(title="Choose a folder to catalogue", transient_for=self,
                                    action=Gtk.FileChooserAction.SELECT_FOLDER)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Choose", Gtk.ResponseType.OK)
        path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
        dlg.destroy()
        return path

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
        L.back_mode = self.c_back.get_active_id() or "same"
        font = self.e_font.get_font()
        if font:
            L.font = font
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
        widgets = (self.e_spine, self.c_rules,
                   self.c_crop, self.e_font, self.c_kind, self.c_back)
        for w in widgets:
            w.handler_block_by_func(self.on_edit if w is not self.c_kind else self.on_kind)
        self.c_back.set_active_id(L.back_mode)
        self.e_spine.set_text(L.spine_text)
        self.c_rules.set_active(L.show_rules)
        self.c_crop.set_active(L.crop_marks)
        self.e_font.set_font(L.font)
        self.c_kind.set_active_id(L.kind)
        for w in widgets:
            w.handler_unblock_by_func(self.on_edit if w is not self.c_kind else self.on_kind)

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
        self.header.set_subtitle(name if editor else "")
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

    def on_draw(self, widget, cr):
        a = widget.get_allocation()
        pw, ph = self.sheet_size()
        # Fit the sheet to the window and centre it; the mouse mapping uses the same offset.
        self.scale = max(min((a.width - 2 * MARGIN) / pw, (a.height - 2 * MARGIN) / ph), 0.05)
        self.offset = ((a.width - pw * self.scale) / 2, (a.height - ph * self.scale) / 2)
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

    def on_press(self, widget, ev):
        widget.grab_focus()
        ix, iy = self.to_inches(ev.x, ev.y)
        it = self.selected if (self.selected in self.label.items and self.in_handle(self.selected, ix, iy)) \
            else self.item_at(ix, iy)
        self.selected = it
        self.area.queue_draw()
        if it is None:
            return
        if ev.button == 3:
            self.popup_menu(ev)
        elif ev.button == 1:
            self._press_item(it, ev.type, ix, iy)

    def _press_item(self, it, event_type, ix, iy):
        """Left button on an item: double click edits text, a single click starts a drag."""
        if event_type == Gdk.EventType._2BUTTON_PRESS and it.kind == "text":
            self.edit_item(it)
        elif event_type == Gdk.EventType.BUTTON_PRESS:
            mode = "resize" if self.in_handle(it, ix, iy) else "move"
            self.drag = {"mode": mode, "start": (ix, iy), "orig": (it.x, it.y, it.w, it.h), "moved": False}

    def on_motion(self, widget, ev):
        if not self.drag or not self.selected:
            return
        d = self.drag
        ix, iy = self.to_inches(ev.x, ev.y)
        dx, dy = ix - d["start"][0], iy - d["start"][1]
        if not d["moved"]:
            if abs(dx) + abs(dy) < PX * 2:
                return
            self.snapshot()
            d["moved"] = True
        drag = self._move_item if d["mode"] == "move" else self._resize_item
        drag(self.selected, d["orig"], dx, dy, bool(ev.state & Gdk.ModifierType.SHIFT_MASK))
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

    def on_release(self, widget, ev):
        self.drag = None

    def on_key(self, widget, ev):
        it = self.selected if self.selected in self.label.items else None
        if it is None:
            return False
        step = {Gdk.KEY_Left: (-PX, 0), Gdk.KEY_Right: (PX, 0), Gdk.KEY_Up: (0, -PX), Gdk.KEY_Down: (0, PX)}
        if ev.keyval in step:
            self.snapshot("nudge")
            it.x, it.y = it.x + step[ev.keyval][0], it.y + step[ev.keyval][1]
            self.refresh()
            return True
        if ev.keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.delete_item(it)
            return True
        if ev.keyval == Gdk.KEY_Escape:
            self.selected = None
            self.area.queue_draw()
            return True
        return False

    def popup_menu(self, ev):
        it = self.selected
        menu = Gtk.Menu()

        def add(text, fn):
            mi = Gtk.MenuItem(label=text)
            mi.connect("activate", lambda *_: fn())
            menu.append(mi)

        if it.kind == "text":
            add("Edit text…", lambda: self.edit_item(it))
        add("Center on label", lambda: self.center_item(it))
        add("Place below the text" if it.layer == "above" else "Place above the text", lambda: self.toggle_layer(it))
        if it.kind == "image":
            add("Remove background" if it.background else "Make background", lambda: self.toggle_background(it))
            add("Effects…", lambda: EffectsDialog(self, it))
        add("Bring to front", lambda: self.to_front(it))
        add("Delete", lambda: self.delete_item(it))
        menu.show_all()
        menu.popup_at_pointer(ev)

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
        if not self.run_text_dialog(it):
            return
        self.refresh()

    def edit_item(self, it):
        self.snapshot()
        self.run_text_dialog(it)

    def run_text_dialog(self, it) -> bool:
        dlg = TextDialog(self, it)
        while True:
            resp = dlg.run()
            if resp != Gtk.ResponseType.APPLY:
                break
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            self.revert_last()
            return False
        return True

    def on_insert_image(self, *_):
        dlg = Gtk.FileChooserDialog(title="Insert image", transient_for=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Insert", Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name(IMAGE_FILTER_NAME)
        flt.add_pixbuf_formats()
        dlg.add_filter(flt)
        path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
        dlg.destroy()
        if path:
            self.insert_image(path)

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
        win = self.get_window()
        if win:
            win.set_cursor(Gdk.Cursor.new_from_name(Gdk.Display.get_default(), "wait") if busy else None)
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
            self.scan_drive(sid[4:], next((r[1] for r in self.sources if r[0] == sid), sid))
        elif sid == FOLDER and self.folder:
            self.scan_path_async(self.folder)
        else:
            path = self.choose_folder()
            if path:
                self.folder = path
                self.reload_drives()
                self.set_source(FOLDER)
                self.scan_path_async(path)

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
        self.label.spine_text = self.label.spine_text if self.label.root == path else self.label.spine_text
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
        dlg = Gtk.FileChooserDialog(title="Open label", transient_for=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
        dlg.destroy()
        if path:
            self.open_path(path)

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
        if not self.path:
            dlg = Gtk.FileChooserDialog(title="Save label", transient_for=self, action=Gtk.FileChooserAction.SAVE)
            dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
            dlg.set_current_name("label.ginlay")
            dlg.set_do_overwrite_confirmation(True)
            path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
            dlg.destroy()
            if not path:
                return
            self.path = path
        try:
            with open(self.path, "w", encoding="utf-8") as fh:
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
        d = Gtk.MessageDialog(transient_for=self, message_type=Gtk.MessageType.ERROR,
                              buttons=Gtk.ButtonsType.CLOSE, text=msg)
        d.run()
        d.destroy()


ICON_PATH = os.path.join(os.path.dirname(__file__), "icons", "org.ginlay.GInlay.svg")


class App(Gtk.Application):
    def __init__(self):
        # NON_UNIQUE: every start opens its own window instead of handing over to a running one.
        super().__init__(application_id="org.ginlay.GInlay",
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.NON_UNIQUE)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        try:                                   # windows get the icon even when it is not installed in a theme
            Gtk.Window.set_default_icon_from_file(ICON_PATH)
        except GLib.Error:
            pass

    def do_activate(self):
        (self.props.active_window or Window(self)).present()

    def do_open(self, files, n, hint):
        win = self.props.active_window or Window(self)
        win.open_path(files[0].get_path())
        win.present()


def main() -> int:
    return App().run(sys.argv)
