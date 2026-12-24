# gInlay

CD/DVD label designer and printer for Linux (GTK 4 + Cairo). See `AGENTS.md` for how it works inside.

> **Vibe-coded:** this app was built almost entirely by prompting an AI coding assistant
> (Claude Code), with a human steering and testing, not hand-written line by line. Expect rough
> edges, and review the code before relying on it.

![gInlay editing a standard case insert, with sample data](docs/screenshot.png)

## Install

A Debian/Ubuntu package (`.deb`) is attached to every
[release](https://github.com/hsiliev/gInlay/releases). Download it and install with:

    sudo apt install ./ginlay_<version>_all.deb

It needs GTK 4.22 or newer (Linux Mint 27, Ubuntu 26.04 or later). It pulls in the GTK dependencies and adds `ginlay` to the command line and the app menu.
Build it yourself with `packaging/build-deb.sh <version>`.

## Run from source

    /usr/bin/python3 main.py [label.ginlay]

Needs the system packages `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-4.0`
(the project `.venv` cannot see them unless created with `--system-site-packages`).

## How it works

Like a document scanner: gInlay opens on a start screen with a drive selector. Pick an
optical drive (or *Choose folder…*) and press **Scan** in the header bar; it works out whether
the disc and builds the label from its files. While scanning, Scan turns
into a red **Stop** button. **Empty label** opens the editor without scanning anything.
The ⋮ button next to it holds the scan options only: folder levels, folders only, look inside zip/tar
archives. In the editor the header has **<** (back to the start
screen), **Save** and **Print**; the menu has Open, Preferences, About and Quit.

The editor shows the label exactly as it prints (same drawing code) and has, below the
preview, Undo / Redo, **Text**, **Image**, **Files and folders**, and sheet navigation.

- Formats: standard case insert (back + front, standard sizes), slimline case, circular disc.
- Files and Folders editor: reorder, add, change, delete (from the label only),
  open/close folders. Deleting never touches the disc.
- Free-form text (font, colour, background, alignment, 90° rotation, auto size) and
  images (BMP PNG JPG GIF TIFF PCX…): drag to move, corner to resize (Shift keeps
  aspect), arrow keys nudge, right-click for layer / centre / make background /
  effects (flip, rotate, brightness, contrast, blur; needs `python3-pil` and `python3-numpy`).
- Spine text and initials tag, comment line with macros
  (`%files% %folders% %spacefree% %spaceused% %pctfree% %pctused% %length% %shortdate% %longdate%`).
- Entries that do not fit continue on further sheets; all sheets are printed.
- Undo / redo, save / open (`.ginlay`, JSON).
- Labels are laid out on A4. **Print** (Ctrl+P) opens the GTK print dialog with A4 preselected.

## Not implemented

- No separate booklet format (continuation sheets cover the multi-page case); `.arj`
  archives.

## Development checks

    PYTHONPATH=. /usr/bin/python3 tests/drive_app.py        # drives the real window (needs a display)
    PYTHONPATH=. /usr/bin/python3 tests/test_scan.py        # also test_effects.py, test_drives.py
    PYTHONPATH=. /usr/bin/python3 tests/shot.py /tmp/ui     # screenshots of the Ready and editor pages
    PYTHONPATH=. /usr/bin/python3 tests/render_png.py out.png /path/to/a/folder slimline

## License

Copyright 2026 Hristo Iliev. Licensed under the Apache License 2.0, see [LICENSE](LICENSE).
