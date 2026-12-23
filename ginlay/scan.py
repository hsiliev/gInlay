"""Scan a folder (a mounted disc or any directory) into label entries."""
from __future__ import annotations

import datetime
import os
import shutil
import tarfile
import threading
import zipfile
from dataclasses import dataclass, field

from .jobs import Cancelled, check  # noqa: F401 - Cancelled is re-exported for callers
from .model import Entry, Label


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n}B"
    for unit, div in (("K", 1024), ("M", 1024**2), ("G", 1024**3)):
        if n < div * 1024 or unit == "G":
            v = n / div
            return f"{v:.0f}{unit}" if v >= 10 or unit == "K" else f"{v:.1f}{unit}"
    return f"{n}B"


ARCHIVE_SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")


def is_archive(name: str) -> bool:
    return name.lower().endswith(ARCHIVE_SUFFIXES)


Member = tuple[list[str], bool, int]     # path parts, is a folder, size


def _zip_members(path: str) -> list[Member]:
    with zipfile.ZipFile(path) as z:
        return [([p for p in i.filename.split("/") if p], i.is_dir(), i.file_size) for i in z.infolist()]


def _tar_members(path: str) -> list[Member]:
    with tarfile.open(path) as t:
        return [([p for p in m.name.split("/") if p and p != "."], m.isdir(), m.size)
                for m in t.getmembers() if m.isdir() or m.isfile()]


def _add_member(root: dict, parts: list[str], is_dir: bool, size: int) -> None:
    node = root
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            return              # a file is in the way: skip the member
    if is_dir:
        node.setdefault(parts[-1], {})
    else:
        node[parts[-1]] = size


def archive_tree(path: str) -> dict:
    """Read an archive's member list into nested dicts: name -> dict (folder) or int (file size)."""
    read = _zip_members if path.lower().endswith(".zip") else _tar_members
    try:
        members = read(path)
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError):
        return {}
    root: dict = {}
    for parts, is_dir, size in members:
        if parts:
            _add_member(root, parts, is_dir, size)
    return root


OPEN_DEPTH = 1  # folders at this depth or deeper start closed; the Files and folders editor opens them


@dataclass
class _Scan:
    """One run of scan_folder: the options, and the entries collected so far."""
    levels: int
    folders_only: bool
    exclude: tuple[str, ...]
    include: tuple[str, ...]
    scan_archives: bool
    cancel: threading.Event | None
    out: list[Entry] = field(default_factory=list)

    def wanted(self, name: str) -> bool:
        low = name.lower()
        if self.include and not any(s.lower() in low for s in self.include):
            return False
        return not any(s.lower() in low for s in self.exclude)

    def file(self, name: str, size: int, depth: int) -> None:
        if not self.folders_only and self.wanted(name):
            self.out.append(Entry(name, False, size, depth, human_size(size)))

    def folder(self, name: str, depth: int, contents, total) -> int:
        """Add a folder, then list it with contents(depth) or, below the last level, only measure it."""
        entry = Entry(name, True, 0, depth, open=depth < OPEN_DEPTH)
        self.out.append(entry)
        entry.size = contents(depth + 1) if depth + 1 < self.levels else total()
        entry.comment = human_size(entry.size)
        return entry.size

    def archive(self, name: str, path: str, size: int, depth: int) -> None:
        """An archive is listed like a folder holding its members."""
        self.out.append(Entry(name, True, size, depth, human_size(size), open=depth < OPEN_DEPTH))
        if depth + 1 < self.levels:
            self.tree(archive_tree(path), depth + 1)

    def tree(self, tree: dict, depth: int) -> int:
        """List archive members below depth, folders first. Returns their total size."""
        total = 0
        check(self.cancel)
        for name, node in sorted(tree.items(), key=lambda kv: (not isinstance(kv[1], dict), kv[0].lower())):
            if isinstance(node, dict):
                total += self.folder(name, depth, lambda d: self.tree(node, d), lambda: _tree_total(node))
            else:
                total += node
                self.file(name, node, depth)
        return total

    def entry(self, it: os.DirEntry, depth: int) -> int:
        """List one directory entry. Returns the bytes it takes."""
        if it.is_dir(follow_symlinks=False):
            return self.folder(it.name, depth, lambda d: self.walk(it.path, d),
                               lambda: _tree_size(it.path, self.cancel))
        try:
            size = it.stat(follow_symlinks=False).st_size
        except OSError:
            return 0
        if self.scan_archives and is_archive(it.name) and not self.folders_only:
            self.archive(it.name, it.path, size, depth)
        else:
            self.file(it.name, size, depth)
        return size

    def walk(self, path: str, depth: int) -> int:
        try:
            items = sorted(os.scandir(path),
                           key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
        except OSError:
            return 0
        total = 0
        for it in items:
            check(self.cancel)
            if not it.name.startswith("."):
                total += self.entry(it, depth)
        return total


def scan_folder(path: str, levels: int = 2, folders_only: bool = False, exclude: tuple[str, ...] = (),
                include: tuple[str, ...] = (), scan_archives: bool = False,
                cancel: threading.Event | None = None) -> list[Entry]:
    """Depth-first listing of the first `levels` levels below path (deeper folders still count towards sizes), folders before files, case-insensitive order.
    Top-level folders start open and nested ones closed, so the first view stays short."""
    scan = _Scan(levels, folders_only, exclude, include, scan_archives, cancel)
    scan.walk(path, 0)
    return scan.out


def _tree_total(tree: dict) -> int:
    return sum(_tree_total(v) if isinstance(v, dict) else v for v in tree.values())


def _tree_size(path: str, cancel: threading.Event | None = None) -> int:
    total = 0
    for dp, _dn, fn in os.walk(path):
        check(cancel)
        for f in fn:
            try:
                total += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return total


def collect(path: str, cancel: threading.Event | None = None, **kw) -> tuple[list[Entry], int]:
    """Scan a folder: (entries, free bytes). Safe to run in a worker thread."""
    entries = scan_folder(path, cancel=cancel, **kw)
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        free = 0
    return entries, free


def apply_scan(label: Label, path: str, entries: list[Entry], free: int, name: str = "") -> None:
    label.entries, label.root, label.space_free = entries, path, free
    label.scan_date = datetime.date.today().isoformat()
    if not label.spine_text:
        label.spine_text = name or os.path.basename(path.rstrip("/")) or path


def scan_into(label: Label, path: str, **kw) -> None:
    entries, free = collect(path, **kw)
    apply_scan(label, path, entries, free)
