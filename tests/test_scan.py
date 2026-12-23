"""Scanner checks incl. archives. Run: PYTHONPATH=. python3 tests/test_scan.py"""
import scratch  # noqa: F401 - removes temporary files at exit
import os, tarfile, tempfile, zipfile
from ginlay.scan import scan_folder

d = tempfile.mkdtemp()
open(os.path.join(d, "readme.txt"), "w").write("x" * 2000)
os.mkdir(os.path.join(d, "docs")); open(os.path.join(d, "docs", "a.md"), "w").write("y" * 10)
with zipfile.ZipFile(os.path.join(d, "pack.zip"), "w") as z:
    z.writestr("src/main.c", "c" * 5000); z.writestr("src/util/x.h", "h" * 100); z.writestr("top.txt", "t" * 7)
with tarfile.open(os.path.join(d, "bk.tar.gz"), "w:gz") as t:
    p = os.path.join(d, "readme.txt"); t.add(p, arcname="data/readme.txt")
open(os.path.join(d, "bad.zip"), "w").write("not a zip")

def names(**kw): return [(e.depth, e.name, e.is_dir, e.comment) for e in scan_folder(d, **{"levels": 3, **kw})]

plain = names()
assert any(n == "pack.zip" and not f for _, n, f, _ in plain)   # plain file when off

on = names(scan_archives=True)
assert (0, "pack.zip", True) in [(a, b, c) for a, b, c, _ in on]                       # listed like a folder
assert (1, "src", True, "5K") in on and (2, "main.c", False, "5K") in on and (2, "util", True, "100B") in on and (1, "top.txt", False, "7B") in on
assert (1, "data", True, "2K") in on and (2, "readme.txt", False, "2K") in on
assert any(n == "bad.zip" and f for _, n, f, _ in on)                                  # corrupt archive: listed, empty, no crash
# no depth limit: top-level folders start open, nested ones closed
es = scan_folder(d, levels=3, scan_archives=True)
assert all(e.open == (e.depth < 1) for e in es if e.is_dir), [(e.name, e.depth, e.open) for e in es if e.is_dir]
deep = tempfile.mkdtemp(); os.makedirs(os.path.join(deep, "a/b/c/d")); open(os.path.join(deep, "a/b/c/d/x.txt"), "w").write("x")
assert [e.name for e in scan_folder(deep, levels=9)] == ["a", "b", "c", "d", "x.txt"]
assert [(e.name, e.comment) for e in scan_folder(deep, levels=2)] == [("a", "1B"), ("b", "1B")]   # deeper content still counted
assert names(scan_archives=True, folders_only=True) == names(folders_only=True)
print("scan: all checks passed")

# --- cancellation: an already-set flag stops the scan; a running scan stops between files
import threading, time
from ginlay import jobs
from ginlay.scan import collect, Cancelled
ev = threading.Event(); ev.set()
try: collect(d, cancel=ev); raise SystemExit("scan did not stop")
except Cancelled: pass
big = tempfile.mkdtemp()
for i in range(400):
    os.mkdir(os.path.join(big, f"d{i:03d}")); open(os.path.join(big, f"d{i:03d}", "f"), "w").write("x")
ev = threading.Event(); threading.Timer(0.0, ev.set).start(); time.sleep(0.05)
try: collect(big, cancel=ev); raise SystemExit("big scan did not stop")
except Cancelled: pass
assert len(collect(big)[0]) == 800                   # and an uncancelled scan still completes
# --- a subprocess is killed promptly when cancelled
ev = threading.Event(); threading.Timer(0.3, ev.set).start(); t0 = time.time()
try: jobs.run(["sleep", "30"], timeout=60, cancel=ev); raise SystemExit("sleep was not cancelled")
except Cancelled: assert time.time() - t0 < 2, time.time() - t0
assert jobs.run(["echo", "hi"]).stdout.strip() == "hi"
print("cancellation: all checks passed")
