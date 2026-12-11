"""Scan a folder (a mounted disc or any directory) into label entries."""
from __future__ import annotations

import datetime
import os
import shutil
import tarfile
import threading
import zipfile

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


def archive_tree(path: str) -> dict:
    """Read an archive's member list into nested dicts: name -> dict (folder) or int (file size)."""
    members: list[tuple[list[str], bool, int]] = []
    try:
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                members = [([p for p in i.filename.split("/") if p], i.is_dir(), i.file_size) for i in z.infolist()]
        else:
            with tarfile.open(path) as t:
                members = [([p for p in m.name.split("/") if p and p != "."], m.isdir(), m.size)
                           for m in t.getmembers() if m.isdir() or m.isfile()]
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError):
        return {}
    root: dict = {}
    for parts, is_dir, size in members:
        if not parts:
            continue
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                break
        else:
            if is_dir:
                node.setdefault(parts[-1], {})
            else:
                node[parts[-1]] = size
    return root


OPEN_DEPTH = 1  # folders at this depth or deeper start closed; the Files and folders editor opens them


def scan_folder(path: str, levels: int = 2, folders_only: bool = False, exclude: tuple[str, ...] = (),
                include: tuple[str, ...] = (), scan_archives: bool = False,
                cancel: threading.Event | None = None) -> list[Entry]:
    """Depth-first listing of the first `levels` levels below path (deeper folders still count towards sizes), folders before files, case-insensitive order.
    Top-level folders start open and nested ones closed, so the first view stays short."""
    out: list[Entry] = []

    def wanted(name: str) -> bool:
        low = name.lower()
        if include and not any(s.lower() in low for s in include):
            return False
        return not any(s.lower() in low for s in exclude)

    def emit_tree(tree: dict, depth: int) -> int:
        """List archive members below depth, folders first. Returns their total size."""
        total = 0
        check(cancel)
        for name, node in sorted(tree.items(), key=lambda kv: (not isinstance(kv[1], dict), kv[0].lower())):
            if isinstance(node, dict):
                idx = len(out)
                out.append(Entry(name, True, 0, depth, open=depth < OPEN_DEPTH))
                sub = emit_tree(node, depth + 1) if depth + 1 < levels else _tree_total(node)
                out[idx].size, out[idx].comment = sub, human_size(sub)
                total += sub
            else:
                total += node
                if not folders_only and wanted(name):
                    out.append(Entry(name, False, node, depth, human_size(node)))
        return total

    def walk(p: str, depth: int) -> int:
        total = 0
        try:
            items = sorted(os.scandir(p),
                           key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
        except OSError:
            return 0
        for it in items:
            check(cancel)
            if it.name.startswith("."):
                continue
            if it.is_dir(follow_symlinks=False):
                idx = len(out)
                out.append(Entry(it.name, True, 0, depth, open=depth < OPEN_DEPTH))
                sub = walk(it.path, depth + 1) if depth + 1 < levels else _tree_size(it.path, cancel)
                out[idx].size = sub
                out[idx].comment = human_size(sub)
                total += sub
            else:
                try:
                    st = it.stat(follow_symlinks=False)
                except OSError:
                    continue
                total += st.st_size
                if scan_archives and is_archive(it.name) and not folders_only:
                    # An archive is listed like a folder holding its members.
                    out.append(Entry(it.name, True, st.st_size, depth, human_size(st.st_size),
                                     open=depth < OPEN_DEPTH))
                    if depth + 1 < levels:
                        emit_tree(archive_tree(it.path), depth + 1)
                    continue
                if folders_only or not wanted(it.name):
                    continue
                out.append(Entry(it.name, False, st.st_size, depth, human_size(st.st_size)))
        return total

    walk(path, 0)
    return out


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
