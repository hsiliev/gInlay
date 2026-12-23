"""Label data model. All lengths are in inches, sheet coordinates are measured
from the top-left corner of the paper."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict, fields


# The one paper the labels are laid out and printed on: A4 (GTK name and size in inches).
PAPER_NAME = "iso_a4"
PAPER_WIDTH, PAPER_HEIGHT = 210 / 25.4, 297 / 25.4
BACK_WIDTH = 5.91      # standard case back, centred on the paper by default


@dataclass
class Entry:
    name: str
    is_dir: bool = False
    size: int = 0
    depth: int = 0
    comment: str = ""      # short text shown right-aligned, e.g. "12K"
    open: bool = True      # folders only: show children?
    align: str = "left"    # left | center | right


@dataclass
class Item:
    """Free-form object placed anywhere on the sheet (text block or image)."""
    kind: str = "text"             # text | image
    x: float = 1.0
    y: float = 1.0
    w: float = 1.5
    h: float = 0.5
    # text
    text: str = ""
    font: str = "Sans 10"
    color: str = "#000000"
    bg: str = ""                   # "" = transparent
    halign: str = "left"           # left | center | right
    valign: str = "top"            # top | middle | bottom
    rotation: int = 0              # 0 | 90 | 180 | 270
    autosize: bool = True
    # image
    path: str = ""
    layer: str = "above"           # above | below the entry text
    background: bool = False       # stretch over the panel under it, behind everything
    flip_h: bool = False
    flip_v: bool = False
    turn: int = 0                  # 0 | 90 | 180 | 270 clockwise, applied to the picture
    brightness: float = 0.0        # -1 .. 1
    contrast: float = 0.0          # -1 .. 1
    blur: float = 0.0              # gaussian radius in source pixels


@dataclass
class StandardFormat:
    """Jewel-case insert. Defaults measured from a reference printout."""
    x: float = (PAPER_WIDTH - BACK_WIDTH) / 2     # back label left edge on the sheet
    y: float = 0.63                # back label top edge
    spine_width: float = 0.25
    back_width: float = BACK_WIDTH
    back_height: float = 4.61
    front_width: float = 4.80
    front_height: float = 4.76
    back_rows: int = 28
    front_rows: int = 30


@dataclass
class SlimlineFormat:
    """Slim case insert: body | foldover | spine | slim foldunder | fat foldunder."""
    x: float = 1.0
    y: float = 0.63
    fat_foldunder: float = 0.5
    slim_foldunder: float = 0.25
    spine_width: float = 0.20
    slim_foldover: float = 0.25
    spine_standoff: float = 0.04
    body_width: float = 4.72
    body_height: float = 4.72


@dataclass
class CircularFormat:
    """Round label for printing on sticky disc paper."""
    center_x: float = PAPER_WIDTH / 2
    center_y: float = 3.0
    inner_diameter: float = 1.5
    outer_diameter: float = 4.65
    inner_margin: float = 0.10
    outer_margin: float = 0.15


FORMAT_CLASSES = {"standard": StandardFormat, "slimline": SlimlineFormat, "circular": CircularFormat}
FORMAT_NAMES = {"standard": "Standard case", "slimline": "Slimline case", "circular": "Circular disc"}


DATA_COMMENT = "%files% files, %spaceused% used (%shortdate%)"


@dataclass
class Label:
    kind: str = "standard"
    title: str = ""
    spine_text: str = ""
    initials: str = ""
    comment: str = DATA_COMMENT
    show_comment: bool = True
    back_mode: str = "same"    # standard case: "same" = back repeats the front, "continue" = back is a second page
    show_rules: bool = True
    crop_marks: bool = True
    font: str = "Sans 7"
    spine_font: str = "Sans Bold 11"
    entries: list[Entry] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    root: str = ""
    space_free: int = 0
    scan_date: str = ""            # ISO date, set at scan time
    standard: StandardFormat = field(default_factory=StandardFormat)
    slimline: SlimlineFormat = field(default_factory=SlimlineFormat)
    circular: CircularFormat = field(default_factory=CircularFormat)

    # row geometry shared by every format
    row_pitch: float = 0.1503
    first_row_offset: float = 0.26
    column_gap: float = 0.20
    column_margin: float = 0.10

    @property
    def fmt(self):
        return getattr(self, self.kind)

    # ----- entries -----
    def visible_entries(self) -> list[Entry]:
        out, hide_below = [], None
        for e in self.entries:
            if hide_below is not None:
                if e.depth > hide_below:
                    continue
                hide_below = None
            out.append(e)
            if e.is_dir and not e.open:
                hide_below = e.depth
        return out

    def block_end(self, i: int) -> int:
        """Index one past the entry at i and all its descendants."""
        d = self.entries[i].depth
        j = i + 1
        while j < len(self.entries) and self.entries[j].depth > d:
            j += 1
        return j

    def move_entry(self, i: int, delta: int) -> int:
        """Move entry i (with descendants) past its previous/next sibling. Returns new index."""
        d = self.entries[i].depth
        end = self.block_end(i)
        block = self.entries[i:end]
        if delta < 0:
            j = i - 1
            while j >= 0 and self.entries[j].depth > d:
                j -= 1
            if j < 0 or self.entries[j].depth < d:
                return i
            self.entries[j:end] = block + self.entries[j:i]
            return j
        if end >= len(self.entries) or self.entries[end].depth != d:
            return i
        nend = self.block_end(end)
        self.entries[i:nend] = self.entries[end:nend] + block
        return i + (nend - end)

    def parent_of(self, i: int) -> int:
        """Index of the folder holding entry i, or -1 at the top level."""
        d = self.entries[i].depth
        j = i - 1
        while j >= 0 and self.entries[j].depth >= d:
            j -= 1
        return j

    def can_drop(self, i: int, t: int) -> bool:
        """Entry i may be moved next to entry t only inside the same folder."""
        return i != t and self.entries[i].depth == self.entries[t].depth and self.parent_of(i) == self.parent_of(t)

    def move_next_to(self, i: int, t: int, after: bool) -> int:
        """Move entry i (with its contents) before or after sibling t. Returns its new index."""
        if not self.can_drop(i, t):
            return i
        end = self.block_end(i)
        block = self.entries[i:end]
        at = self.block_end(t) if after else t
        if at > i:
            at -= len(block)
        del self.entries[i:end]
        self.entries[at:at] = block
        return at

    def delete_entry(self, i: int) -> None:
        del self.entries[i:self.block_end(i)]

    # ----- (de)serialisation -----
    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> "Label":
        d = json.loads(text)
        kw = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        for name, klass in FORMAT_CLASSES.items():
            known = {f.name for f in fields(klass)}
            kw[name] = klass(**{k: v for k, v in d.get(name, {}).items() if k in known})
        eknown = {f.name for f in fields(Entry)}
        iknown = {f.name for f in fields(Item)}
        kw["entries"] = [Entry(**{k: v for k, v in e.items() if k in eknown}) for e in d.get("entries", [])]
        kw["items"] = [Item(**{k: v for k, v in i.items() if k in iknown}) for i in d.get("items", [])]
        if kw.get("kind") not in FORMAT_CLASSES:
            kw["kind"] = "standard"
        return cls(**kw)
