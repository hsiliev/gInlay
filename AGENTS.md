# AGENTS.md

Notes for AI coding agents (and people) continuing work on gInlay. User-facing docs are in
`README.md`. This file describes the code as it is; when behaviour changes, update it.

## What it is

A GTK 4 (4.22 or newer) + Cairo desktop app, written in Python, that designs and prints CD/DVD case inserts
and disc labels. The main target is Linux Mint Cinnamon; it ships as a `.deb`.

## Commands

Use the system Python (`/usr/bin/python3`): the GTK bindings come from distro packages
(`python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-4.0`). `python3-pil` and `python3-numpy` are
optional and only needed for image effects.

    /usr/bin/python3 main.py [label.ginlay]                  # run
    PYTHONPATH=. /usr/bin/python3 tests/test_layout.py       # one test file (plain scripts, no pytest)
    for t in tests/test_*.py; do PYTHONPATH=. /usr/bin/python3 "$t"; done   # what CI runs
    PYTHONPATH=. /usr/bin/python3 tests/drive_app.py         # drives the real window; needs a display
    PYTHONPATH=. /usr/bin/python3 tests/drive_ui.py          # dialogs, menus, drives; needs a display
    GOLDEN=update PYTHONPATH=. /usr/bin/python3 tests/test_render.py    # after an intended drawing change
    PYTHONPATH=. /usr/bin/python3 tests/shot.py /tmp/ui      # screenshots of the UI; needs a display
    PYTHONPATH=. /usr/bin/python3 tests/render_png.py out.png /some/folder slimline
    packaging/build-deb.sh 0.0.0                             # note: deletes ./build first

CI does not run the `drive_*.py` checks, so run them yourself after UI changes. To run them without
windows on your desktop, start `gtk4-broadwayd :5` and set `GDK_BACKEND=broadway BROADWAY_DISPLAY=:5`;
use a fresh one for each script. Broadway aborts on any drag and drop (a GTK bug): try that on X11,
for example inside `Xephyr`. File and print dialogs come from the desktop portal;
`GDK_DEBUG=no-portals` keeps them in the app's own display.

`tests/test_render.py` compares every drawing call with `tests/golden/`; review that diff when it
changes. Set `GINLAY_CONFIG` to a temporary folder in tests so the real preferences are never
touched, and `import scratch` before creating temporary files so they are removed.

## Layout

| File | Contents |
|---|---|
| `ginlay/model.py` | `Label`, `Entry`, `Item`, the three format dataclasses, JSON load/save, entry tree operations |
| `ginlay/render.py` | All drawing: panel geometry, pagination, frames, crop marks, spine, comment macros, text and images |
| `ginlay/scan.py` | Folder and archive scanning into entries |
| `ginlay/drives.py` | Optical drive discovery (sysfs, udevadm) and mounting (udisksctl) |
| `ginlay/jobs.py` | Cancellable subprocess and cancel checks |
| `ginlay/prefs.py` | Preferences stored in `~/.config/ginlay/preferences.json` |
| `ginlay/app.py` | Main window: start page, editor, mouse and keyboard handling, undo, file and print actions |
| `ginlay/dialogs.py` | Entry, Files and Folders, Preferences, Text and Image effects dialogs |
| `ginlay/widgets.py` | Format switcher, keyed drop-down, comment editor with macro chips, CSS |
| `packaging/` | `.deb` build script, control file, desktop entry |
| `.github/workflows/` | `tests.yml` (push and PR), `release.yml` (publishing a release builds and attaches the `.deb`) |

## Design rules

- **One drawing path.** `render.draw_label` serves both the preview and printing. Never draw
  label content anywhere else.
- **Units.** The model is in inches from the top-left corner of the paper; rendering is in
  points (`PT = 72`).
- **`model.py` has no GTK imports.** Keep it that way.
- **Nothing blocks.** GTK 4 has no `run()`: dialogs take a callback (`dialogs.Dialog`,
  `Window._ask_path`). Use no deprecated GTK APIs.
- **Undo** is a stack of JSON snapshots. Call `Window.snapshot()` before changing the label;
  pass a key to merge repeated edits into one step.
- **Slow work** (scanning, mounting) goes through `Window.run_async` and must honour the
  cancel event. Only touch widgets from the main loop.
- **Saved files** (`.ginlay`, JSON) must stay loadable: give new fields a default.
  `Label.from_json` ignores unknown keys.
- Deleting an entry only removes it from the label. The app must never modify the scanned
  disc or folder.
- Optional dependencies must degrade quietly, as image effects do without Pillow or numpy.

## Behaviour

### Formats

Default dimensions are in the dataclasses in `model.py`.

- **Standard case**: a back with a spine strip on each side, and a narrower front directly
  below it. `back_mode` "same" repeats the front's list on the back; "continue" uses the back
  as a second page (the front is filled first, then the list carries on at the top).
- **Slimline case**: one outline made of body, foldover, spine, slim foldunder and fat
  foldunder, with dashed fold lines.
- **Circular disc**: two circles; text rows are clipped to the ring and split into left and
  right halves. Crop mark is a crosshair at the centre.

### Sheets

Entries that do not fit continue on further sheets, and all sheets are printed. In the
standard "same" mode later sheets carry only fronts, as many as fit. Free-form items and the
comment line appear on the first sheet only.

### Content

- Two columns of rows with optional ruled lines. Folders are bold, children are indented, and
  the size is right-aligned as the entry's `comment`.
- Scanning lists folders first, ignores hidden files, and counts deeper folders towards
  sizes. Options: folder levels, folders only, look inside zip and tar archives.
- Top-level folders start open and nested ones closed.
- Comment line macros: `%files% %folders% %spacefree% %spaceused% %pctfree% %pctused%
  %shortdate% %longdate%`.
- Spine text plus an optional initials tag (set in Preferences).
- Text and image items can be moved, resized, layered, made a panel background; images also
  have flip, rotate, brightness, contrast and blur.

## Current limits and known gaps

- The sheet size is fixed to A4 (`model.PAPER_*`), even though the print dialog offers other paper.
- Format dimensions can only be changed by editing a saved `.ginlay` file; there is no UI.
- `scan_folder` supports `include` and `exclude` filters that the UI does not offer.
- `Label.title` is stored but not used.
- Drive inspection in `Window.reload_drives` runs on the UI thread.
- Audio CDs are detected and rejected.

Possible future work (ideas, not commitments; ask before starting): other paper sizes,
a page setup dialog, audio CD track lists, a booklet format, `.arj` archives, PNG or text
export, recent files, zoom, a metric/imperial switch, copy and paste of items.

## Conventions

- Keep code compact and dependency-light, matching the surrounding style.
- Add or extend a `tests/test_*.py` script for new logic.
- Code, icons and text must be original or under a licence compatible with Apache 2.0. Do not
  copy material from other products, and do not add assets of unknown origin.
- Use made-up data in screenshots and tests.
