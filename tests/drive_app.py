"""Dev check: drive the real GTK window with synthetic input. Needs a display."""
import scratch  # noqa: F401 - removes temporary files at exit
import os, sys, tempfile, time, traceback
os.environ["GINLAY_CONFIG"] = tempfile.mkdtemp()   # never touch the real preferences
import cairo
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, GLib
from ginlay.app import App, Window
from ginlay.dialogs import TextDialog, EntriesDialog
from ginlay.model import DATA_COMMENT as DATA_COMMENT_
from ginlay.model import Item, Entry
from ginlay.render import PT, capacity

def make_tree():
    """A small disc-like tree: an extras folder with 9 files plus 6 loose files = 16 entries."""
    root = os.path.join(tempfile.mkdtemp(), "disc"); os.makedirs(os.path.join(root, "extras"))
    for n in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india"):
        open(os.path.join(root, "extras", n + ".dat"), "wb").write(b"x" * 6000)
    for n, size in (("links.url", 79), ("manual.pdf", 165998), ("setup.bin", 688128), ("tool.bin", 128086), ("notes.txt", 15720), ("web.url", 81)):
        open(os.path.join(root, n), "wb").write(b"x" * size)
    return root

CONTEXT = GLib.MainContext.default()

def pump(sec=0.2):
    """Let the main loop run long enough to lay out and draw."""
    end = time.time() + sec
    while time.time() < end:
        if not CONTEXT.iteration(False): time.sleep(0.005)

def children(w):
    out, c = [], w.get_first_child()
    while c: out.append(c); c = c.get_next_sibling()
    return out

def bounds(w, of):
    ok, r = w.compute_bounds(of); return r

def draw(win, w=800, h=1000):
    srf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h); win.on_draw(win.area, cairo.Context(srf), w, h)

TREE = make_tree()
res, fails = {}, []
def check(name, cond, info=""):
    res[name] = bool(cond)
    if not cond: fails.append(f"{name} {info}")

def drive(win):
    try:
        # --- new layout: starts on the Ready page with a drive selector, no redundant controls
        check("starts_ready", win.stack.get_visible_child_name() == "ready")
        ids = [r[0] for r in win.sources]
        chosen = lambda: win.actions["source"].get_state().get_string()
        check("sources", ids[-1] == "choose" and win.source_button.get_menu_model().get_n_items() == len(ids), ids)
        check("selector_has_a_selection", chosen() == (win._source_id or "") and len(ids) > 1 and win._source_id is not None)
        from ginlay.app import ICON_GAP
        def gap(btn):  # distance between the icon's right edge and the text's left edge
            pump(1.5); img, lab = children(btn.get_child()); a, b = bounds(img, btn), bounds(lab, btn)
            return round(b.get_x() - (a.get_x() + a.get_width()), 2)
        check("scan_icon_text_gap", win.scan_btn.get_visible() and gap(win.scan_btn) >= ICON_GAP, gap(win.scan_btn))
        kids = children(win.ready_box)
        names = [type(w).__name__ for w in kids]
        check("start_screen_layout", names == ["StartIcon", "Label", "Box", "Label"] and not kids[3].get_visible(), names)
        check("start_title", "Ready to Scan" in kids[1].get_label() and kids[1].get_use_markup())
        row = children(kids[2])
        check("selector_and_refresh_row", isinstance(row[0], Gtk.MenuButton) and isinstance(row[1], Gtk.Button)
              and row[1].get_action_name() == "win.refresh-drives" and row[0].has_css_class("start-selector")
              and row[1].has_css_class("start-refresh"))
        check("refresh_tooltip", row[1].get_tooltip_text() == "Refresh", row[1].get_tooltip_text())
        pump()
        icon = kids[0]; srf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 112, 112); icon.on_draw(icon, cairo.Context(srf), 112, 112); srf.flush()
        px = lambda x, y: tuple(bytes(srf.get_data())[y * srf.get_stride() + x * 4:][:4])
        check("icon_drawn", px(56, 5)[:3] != (0, 0, 0) and px(56, 5)[3] == 255 and px(14, 56)[3] == 255 and px(2, 2)[3] == 0
              and px(56, 56)[0] == 255 and px(56, 34)[0] == 255 and px(56, 45)[0] < 160,   # hub, ring, grey between
              (px(56, 5), px(2, 2), px(56, 56), px(56, 34), px(56, 45)))
        hdr = win.header
        in_header = lambda w: w.is_ancestor(hdr)
        check("scan_and_empty_in_header", in_header(win.scan_btn) and in_header(win.empty_btn)
              and win.scan_btn.get_action_name() == "win.scan" and win.empty_btn.get_action_name() == "win.blank"
              and win.scan_btn.text_label.get_text() == "Scan" and win.empty_btn.text_label.get_text() == "Empty label")
        check("ready_header_buttons", all(b.get_visible() for b in win.ready_only) and not any(b.get_visible() for b in win.editor_only),
              ([b.get_visible() for b in win.ready_only], [b.get_visible() for b in win.editor_only]))
        at = [bounds(b, hdr).get_x() for b in (win.scan_btn, win.gear, win.empty_btn)]
        check("scan_settings_next_to_scan", at == sorted(at) and win.gear.get_icon_name() == "view-more-symbolic",
              (at, win.gear.get_icon_name()))
        # a refresh (what happens when the window regains focus) must keep the user's choice
        win.folder = TREE; win.reload_drives(); win.set_source("folder"); win.on_active_changed(); win.reload_drives()
        check("refresh_keeps_selection", win._source_id == "folder" and chosen() == "folder"
              and win.source_button.get_label().startswith("Folder: "), (win._source_id, chosen()))
        win.folder = None; win.reload_drives()
        check("ready_chrome", not win.back_btn.get_visible() and win.gear.get_visible())
        # --- initials: edits reach the label; clicking the row name focuses the field; tooltip only over items
        check("export_gone_from_menu", "export" not in set(win.actions))
        check("no_tooltip_on_empty", not win.on_query_tooltip(win.area, 5, 5, False, type("T", (), {"set_text": lambda *_: None})()))
        check("undo_redo_centred", [b.get_action_name() for b in children(win.centre)] == ["win.undo", "win.redo"]
              and not win.status.is_ancestor(win.centre))
        m = win._build_menu()
        sections = [m.get_item_link(i, "section") for i in range(m.get_n_items())]
        rows = [[s.get_item_attribute_value(j, "action", None).get_string() for j in range(s.get_n_items())]
                for s in sections]
        check("menu_sections", rows == [["win.open", "win.preferences"], ["win.about"], ["win.quit"]], rows)
        about = win.on_about(); pump()
        check("about", about.get_program_name() == "gInlay" and about.get_transient_for() is win, about.get_version())
        picked = [w for w in [about.get_focus()] if isinstance(w, Gtk.Label) and w.get_selection_bounds()[0]]
        check("about_nothing_selected", not picked, [w.get_label() for w in picked])
        about.destroy(); pump()
        # --- Files and folders, Text and Image live in the sidebar, not the bottom bar
        names = [b.text_label.get_text() for b in win.tool_buttons]
        check("tools_in_sidebar", names == ["Files and folders", "Add text", "Add image"]
              and all(b.is_ancestor(win.c_kind.get_parent()) for b in win.tool_buttons)
              and [b.get_action_name() for b in win.tool_buttons] == ["win.entries", "win.insert-text", "win.insert-image"], names)
        check("tools_gap", all(b.get_child().get_spacing() >= ICON_GAP for b in win.tool_buttons))
        # --- preferences: initials and comment defaults, persisted; initials also reach the current label
        from ginlay.dialogs import PreferencesDialog
        from ginlay.prefs import Prefs, config_path
        check("prefs_action_in_menu", "preferences" in win.actions and not hasattr(win, "e_initials"))
        pd = PreferencesDialog(win); pump()
        pd.initials.set_text("QZ")
        check("prefs_dialog_starts_with_editor_if_on", pd.comment_body.get_visible() == pd.show_line.get_active())
        check("prefs_initials_apply", win.label.initials == "QZ" and win.prefs.initials == "QZ", (win.label.initials, win.prefs.initials))
        pd.show_line.set_active(False); pd.data.set_text("%files% items")
        saved = Prefs.load()
        check("prefs_saved", saved.initials == "QZ" and not saved.show_comment and saved.comment == "%files% items"
              and os.path.exists(config_path()), saved)
        nl = win.new_label("slimline")
        check("new_label_uses_prefs", nl.initials == "QZ" and not nl.show_comment and nl.comment == "%files% items" and nl.kind == "slimline")
        win.on_preferences(); check("prefs_single_window", win.prefs_dlg is not None)
        pd.destroy(); pump()
        pd2 = PreferencesDialog(win); pd2.initials.set_text("BK"); pd2.show_line.set_active(True)
        pd2.data.set_text(DATA_COMMENT_); pd2.destroy(); pump()
        check("prefs_restored", win.prefs.show_comment and win.label.initials == "BK" and win.prefs.comment == DATA_COMMENT_)
        # --- back side: same as front vs second page
        from ginlay.render import capacity as cap_fn, page_count as pc_fn
        win.c_kind.set_active_id("standard"); L2 = win.label; L2.entries = [Entry(f"f{i}") for i in range(80)]; win.load_into_ui(); win.refresh()
        same_cap, same_pages = cap_fn(L2), pc_fn(L2)
        check("back_row_visible_standard", win.back_row.get_visible())
        win.c_back.set_key("continue")
        check("back_mode_set", win.label.back_mode == "continue", win.label.back_mode)
        check("second_page_capacity", cap_fn(win.label) > same_cap and pc_fn(win.label) <= same_pages, (same_cap, cap_fn(win.label)))
        win.c_kind.set_active_id("slimline"); check("back_row_hidden_otherwise", not win.back_row.get_visible())
        win.c_kind.set_active_id("standard"); win.c_back.set_key("same"); win.label.entries = L2.entries[:7]; win.refresh()
        # --- chip comment editor (Preferences) and format switcher
        pdz = PreferencesDialog(win); pump(); ce = pdz.data; orig_comment = win.label.comment
        ce.set_text("%files% files, %spaceused% used on %shortdate% %bogus%")
        check("chip_roundtrip", ce.get_text() == "%files% files, %spaceused% used on %shortdate% %bogus%" and len(ce._chips) == 3,
              (ce.get_text(), len(ce._chips)))
        check("chip_shows_value", ce._chips[0][1].get_text().startswith("Files "), ce._chips[0][1].get_text())
        ce.set_text(""); ce.insert_macro("files"); ce.buffer.insert_at_cursor(" files")
        check("chip_insert_button", ce.get_text() == "%files% files" and win.label.comment == "%files% files", (ce.get_text(), win.label.comment))
        check("comment_not_in_sidebar", not hasattr(win, "e_comment") and not hasattr(win, "c_comment"))
        it = ce.buffer.get_start_iter(); end = it.copy(); end.forward_char(); ce.buffer.delete(it, end)
        check("chip_delete_whole", ce.get_text() == " files" and len(ce._chips) == 0, (ce.get_text(), len(ce._chips)))
        check("chip_preview", ce.preview.get_text() == " files", ce.preview.get_text())
        ce.set_text("%files% files"); pump()
        check("editor_visible_when_on", pdz.comment_body.get_visible())
        pdz.show_line.set_active(False); check("editor_hidden_when_off", not pdz.comment_body.get_visible())
        pdz.show_line.set_active(True)
        pdz.show_line.set_active(False); check("prefs_comment_off_reaches_label", not win.label.show_comment)
        pdz.show_line.set_active(True); check("prefs_comment_on_reaches_label", win.label.show_comment)
        sw = win.c_kind
        check("format_switcher_three", list(sw.buttons) == ["standard", "slimline", "circular"] and sw.get_active_id() == win.label.kind)
        sw.buttons["circular"].set_active(True)
        check("format_click", win.label.kind == "circular" and not sw.buttons["standard"].get_active(), win.label.kind)
        sw.buttons["circular"].emit("clicked")
        check("format_active_stays_on", sw.buttons["circular"].get_active() and win.label.kind == "circular")
        sw.set_active_id("standard")
        ce.set_text(orig_comment); pdz.destroy(); pump()
        check("crop_marks_default_on", win.label.crop_marks and win.c_crop.get_active())
        check("no_label_size_ui", not hasattr(win, "on_format_dialog") and "page-setup" not in win.actions)
        check("actions", {"scan", "save", "print", "undo", "redo", "new", "open"} <= set(win.actions) and "export" not in win.actions)
        check("save_disabled_on_ready", not win.actions["save"].get_enabled() and win.actions["scan"].get_enabled())
        L = win.label
        win.do_scan(TREE)
        pump()
        check("scan_opens_editor", win.stack.get_visible_child_name() == "editor" and win.actions["save"].get_enabled())
        check("editor_chrome", win.back_btn.get_visible() and win.back_btn.get_icon_name() == "go-previous-symbolic"
              and not any(b.get_visible() for b in win.ready_only) and all(b.get_visible() for b in win.editor_only))
        check("sheet_label_hidden_for_one_sheet", win.sheet_label.get_text() == "")
        check("scan", len(L.visible_entries()) == 16)
        # --- formats
        for kind in ("slimline", "circular", "standard"):
            win.c_kind.set_active_id(kind); check("kind_" + kind, win.label.kind == kind)
        check("undo_kind", True)
        win.undo(); check("undo_restores_prev_kind", win.label.kind == "circular", win.label.kind)
        win.redo(); check("redo", win.label.kind == "standard")
        # --- text item through dialog API
        it = Item(kind="text", text="Hello", font="Sans 12", x=2, y=1)
        win.snapshot(); win.label.items.append(it)
        d = TextDialog(win, it); d.view.get_buffer().set_text("A long single line of text"); d.rot.set_key("90"); d.apply(); d.destroy()
        check("text_apply", it.text == "A long single line of text" and it.rotation == 90 and it.h > it.w, (it.w, it.h))
        # --- mouse: select, move, resize, nudge, delete
        win.set_default_size(1100, 780); pump(0.5)
        al_w, al_h = win.area.get_width(), win.area.get_height()
        draw(win, al_w, al_h)
        s = win.scale * PT
        pw_, ph_ = win.sheet_size()
        check("centred", al_w > 0 and abs(win.offset[0] - (al_w - pw_ * win.scale - win.offset[0])) < 0.01 and abs(win.offset[1] - (al_h - ph_ * win.scale - win.offset[1])) < 0.01 and win.offset[0] >= 0 and win.offset[1] >= 0, (win.offset, al_w, al_h, win.scale))
        def px(ix, iy): return win.offset[0] + ix * s, win.offset[1] + iy * s
        x0, y0 = it.x, it.y
        win.on_press(*px(it.x + it.w/2, it.y + it.h/2))
        check("select", win.selected is it)
        win.on_motion(*px(it.x + it.w/2 + 0.5, it.y + it.h/2 + 0.25)); win.on_release()
        check("move", abs(it.x - (x0 + 0.5)) < 0.02 and abs(it.y - (y0 + 0.25)) < 0.02, (it.x - x0, it.y - y0))
        ow = it.w
        win.on_press(*px(it.x + it.w - 0.02, it.y + it.h - 0.02))
        win.on_motion(*px(it.x + it.w + 0.5, it.y + it.h + 0.5)); win.on_release()
        check("resize", it.w > ow + 0.3 and not it.autosize, it.w)
        x1 = it.x; win.on_key(Gdk.KEY_Right); check("nudge", it.x > x1)
        win.undo(); win.undo()  # nudge, resize
        win.on_key(Gdk.KEY_Delete) if win.selected else None
        # --- entries editing
        L = win.label
        names = [e.name for e in L.entries]
        i = names.index("extras"); end = L.block_end(i)
        check("block_end", end - i == 10, end - i)
        win.snapshot(); j = L.move_entry(i, 1)
        check("move_entry_down", L.entries[j].name == "extras" and j > i, (i, j))
        L.move_entry(j, -1)
        win.snapshot(); L.entries[L.entries.index(next(e for e in L.entries if e.name == "extras"))].open = False
        check("collapse", len(L.visible_entries()) == 16 - 9, len(L.visible_entries()))
        dlg = EntriesDialog(win); dlg.reload(); pump()
        shown = lambda: [r.index for r in dlg.rows()]
        check("entries_dialog_tree", [L.entries[i] for i in shown()] == L.visible_entries(), (len(shown()), len(L.entries)))
        check("tree_has_expanders", any(e.is_dir for e in L.entries))
        pl = L.entries.index(next(e for e in L.entries if e.name == "extras"))
        check("closed_folder_collapsed", pl in shown() and pl + 1 not in shown() or L.entries[pl + 1].depth == 0)
        dlg.toggle(pl)
        check("expander_opens_folder", L.entries[pl].open and pl + 1 in shown() and dlg.selected() == pl)
        dlg.toggle(pl)
        check("expander_closes_folder", not L.entries[pl].open and len(shown()) == len(L.entries) - 9)
        # drag and drop reorder: siblings only
        top = [i for i, e in enumerate(L.entries) if e.depth == 0]
        a_, b_ = top[0], top[-1]
        before = [e.name for e in L.entries]
        check("cannot_drop_into_other_level", not L.can_drop(a_, a_ + 1 if L.entries[a_ + 1].depth != 0 else a_), None)
        n0 = L.entries[a_].name
        n_undo = len(win.undo_stack); dlg.drop_on(a_, b_, True)
        check('drop_is_one_undo_step', len(win.undo_stack) == n_undo + 1, (n_undo, len(win.undo_stack)))
        names2 = [e.name for e in L.entries if e.depth == 0]
        check("drop_after_last", names2[-1] == n0 and len(L.entries) == len(before) and sorted(before) == sorted(e.name for e in L.entries), names2)
        win.undo(); L = win.label; dlg.reload()
        check("drop_undo", [e.name for e in L.entries] == before, (before, [e.name for e in L.entries]))
        kids = [i for i, e in enumerate(L.entries) if e.depth == 1]
        if kids and L.parent_of(kids[0]) != -1:
            check("no_drop_across_folders", not any(L.can_drop(kids[0], t) for t in top))
        dlg.select(0); dlg.on_all(True); check("open_all", len(L.visible_entries()) == 16 and len(shown()) == 16)
        dlg.select(0); dlg.on_delete(); check("delete_block", len(L.entries) == 6, len(L.entries))
        dlg.destroy(); win.undo(); win.undo(); win.undo()
        # --- image insert (generated PNG) + background
        png = os.path.join(tempfile.mkdtemp(), "t.png"); sf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 100)
        c = cairo.Context(sf); c.set_source_rgb(0.2, 0.5, 0.9); c.paint(); sf.write_to_png(png)
        win.insert_image(png); im = win.selected
        check("image_insert", im and im.kind == "image" and abs(im.w / im.h - 2) < 0.01)
        win.toggle_background(im); check("image_background", im.background)
        from ginlay.dialogs import EffectsDialog
        ed = EffectsDialog(win, im); w0, h0 = im.w, im.h
        ed.turn.set_key("90"); check("fx_turn_swaps_box", abs(im.w - h0) < 1e-9 and abs(im.h - w0) < 1e-9 and im.turn == 90)
        ed.fh.set_active(True); ed.br.set_value(40); ed.bl.set_value(2)
        check("fx_fields", im.flip_h and abs(im.brightness - 0.4) < 1e-9 and im.blur == 2)
        draw(win); check("fx_draws", True)
        ed.on_reset(); check("fx_reset", not (im.flip_h or im.turn or im.brightness or im.blur)); ed.destroy()
        win.undo(); win.undo()  # coalesced fx edits are undoable
        # --- persistence incl. items
        win.path = os.path.join(tempfile.mkdtemp(), "t.ginlay"); win.on_save(); win.open_path(win.path)
        check("roundtrip", len(win.label.items) >= 1 and win.label.items[-1].kind == "image" and len(win.label.entries) == 16)
        # --- every format draws without error and overflow is reported
        for kind in ("standard", "slimline", "circular"):
            win.label.kind = kind; draw(win)
            check("draw_" + kind, capacity(win.label) > 0)
        # --- turning the comment line off frees its space for more rows (through the real checkbox)
        from ginlay.render import capacity as cap_
        pdc = PreferencesDialog(win); pump()
        before = cap_(win.label); pdc.show_line.set_active(False)
        check("comment_off_adds_rows", cap_(win.label) > before and not win.label.show_comment, (before, cap_(win.label)))
        pdc.show_line.set_active(True); check("comment_on_restores_rows", cap_(win.label) == before); pdc.destroy(); pump()
        win.on_new(); check("new", not win.label.entries and win.stack.get_visible_child_name() == "ready")
        check("crop_marks_on_after_new", win.label.crop_marks and win.c_crop.get_active())
        win.on_blank(); check("blank_opens_editor", win.stack.get_visible_child_name() == "editor")
        # --- settings are scan settings only
        check("no_dates_option", not hasattr(win, "c_dates") and set(win.scan_options()) == {"levels", "folders_only", "scan_archives"},
              sorted(win.scan_options()))
        # --- Stop: Scan becomes a red Stop button with a spinner; the scan really stops; late results are dropped
        import ginlay.app as appmod
        from ginlay.jobs import Cancelled
        pump_for = pump
        orig_collect = appmod.collect
        seen = {}
        def slow(path, cancel=None, **kw):
            seen["cancel"] = cancel
            if cancel.wait(10): raise Cancelled()
            return orig_collect(path, cancel=cancel, **kw)
        appmod.collect = slow
        win.on_new(); pump(); win.folder = TREE; win.reload_drives(); win.set_source("folder")
        check("idle_buttons", win.scan_btn.get_visible() and win.empty_btn.get_visible() and not win.stop_btn.get_visible())
        win.on_scan(); pump_for(1.5)
        check("stop_shown_while_scanning", win.busy and win.stop_btn.get_visible() and win.stop_btn.text_label.get_text() == "Stop"
              and win.stop_btn.has_css_class("destructive-action") and win.stop_btn.get_action_name() == "win.stop")
        check("stop_spinner_runs", win.stop_btn.spinner.get_spinning())
        check("stop_content_visible", win.stop_btn.text_label.get_visible() and win.stop_btn.spinner.get_visible()
              and win.stop_btn.text_label.get_mapped() and win.stop_btn.spinner.get_mapped(),
              (win.stop_btn.text_label.get_visible(), win.stop_btn.spinner.get_visible(), win.stop_btn.text_label.get_mapped()))
        check("stop_button_wide_enough", bounds(win.stop_btn, win.header).get_width() > 70, bounds(win.stop_btn, win.header).get_width())
        check("scan_empty_hidden_while_scanning", not win.scan_btn.get_visible() and not win.empty_btn.get_visible() and win.gear.get_visible())
        check("selector_locked_while_scanning", not win.ready_box.get_sensitive() and win.ready_hint.get_visible())
        check("stop_action_enabled", win.actions["stop"].get_enabled() and not win.actions["scan"].get_enabled())
        win.on_stop(); pump_for(0.3)
        check("stop_restores_buttons", not win.busy and win.scan_btn.get_visible() and win.empty_btn.get_visible() and not win.stop_btn.get_visible())
        check("stop_signals_worker", seen["cancel"].is_set() and not win.stop_btn.spinner.get_spinning())
        check("stop_applies_nothing", not win.label.entries and win.stack.get_visible_child_name() == "ready")
        check("selector_unlocked_after_stop", win.ready_box.get_sensitive() and not win.ready_hint.get_visible())
        win.on_stop(); check("stop_when_idle_is_harmless", not win.busy)
        # a worker that ignores Stop and still finishes must not change anything
        def stubborn(path, cancel=None, **kw):
            time.sleep(0.4); return orig_collect(path, cancel=None, **kw)
        appmod.collect = stubborn
        win.scan_path_async(TREE); pump_for(0.1); win.on_stop(); pump_for(1.0)
        check("late_result_dropped", not win.label.entries and not win.busy and win.stack.get_visible_child_name() == "ready")
        # and a new scan right after a stopped one works
        appmod.collect = orig_collect
        win.scan_path_async(TREE); pump_for(1.0)
        check("scan_after_stop", len(win.label.visible_entries()) == 16 and win.stack.get_visible_child_name() == "editor" and not win.busy,
              (len(win.label.entries), win.busy))
        win.on_new(); pump()
        # --- async folder scan end to end (worker thread, then result applied on the main loop)
        got = {}
        win.scan_path_async(TREE)
        check("busy_while_scanning", win.busy and not win.actions["scan"].get_enabled())
        def wait(n=0):
            if win.busy and n < 100:
                GLib.timeout_add(100, wait, n + 1); return False
            check("async_scan_result", not win.busy and len(win.label.visible_entries()) == 16, len(win.label.entries))
            finish(); return False
        def finish():
            print({k: v for k, v in res.items() if not v} or "all checks passed", f"({len(res)} checks)")
            if fails: print("FAILS:", fails)
            win.get_application().quit()
        GLib.timeout_add(100, wait); return False
    except Exception:
        traceback.print_exc(); fails.append("EXCEPTION")
        win.get_application().quit()
    return False

class T(App):
    def __init__(self):
        super().__init__()
        from gi.repository import Gio
        self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)  # do not hand over to a running gInlay window
    def do_activate(self):
        w = Window(self); w.present(); GLib.timeout_add(400, drive, w)
T().run([])
if not res: fails.append("no checks ran")
if fails: print("FAILS:", fails); sys.exit(1)
