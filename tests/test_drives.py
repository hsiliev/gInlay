"""Drive/media detection against recorded udev output. Run: PYTHONPATH=. python3 tests/test_drives.py"""
from ginlay import drives as d

EMPTY = "ID_CDROM=1\nID_CDROM_CD_R=1\nID_CDROM_DVD=1\n"
AUDIO = "ID_CDROM=1\nID_CDROM_MEDIA=1\nID_CDROM_MEDIA_CD_R=1\nID_CDROM_MEDIA_TRACK_COUNT=12\nID_CDROM_MEDIA_TRACK_COUNT_AUDIO=12\n"
DATA = "ID_CDROM=1\nID_CDROM_MEDIA=1\nID_CDROM_MEDIA_DVD_R=1\nID_CDROM_MEDIA_TRACK_COUNT=1\nID_CDROM_MEDIA_TRACK_COUNT_DATA=1\nID_FS_LABEL=BACKUP_2026\nID_FS_TYPE=udf\n"
MIXED = "ID_CDROM_MEDIA=1\nID_CDROM_MEDIA_TRACK_COUNT_AUDIO=1\nID_CDROM_MEDIA_TRACK_COUNT_DATA=1\nID_FS_LABEL=CDEXTRA\n"

assert d.parse_media(EMPTY).kind == "none" and d.parse_media("").kind == "none"
assert d.parse_media(AUDIO).kind == "audio"
m = d.parse_media(DATA, "/media/u/BACKUP_2026"); assert (m.kind, m.label, m.mount) == ("data", "BACKUP_2026", "/media/u/BACKUP_2026")
assert d.parse_media(MIXED).kind == "data"                       # enhanced CD: scan the data session
assert d.parse_mounted_at("Mounted /dev/sr0 at /media/hsiliev/BACKUP_2026.") == "/media/hsiliev/BACKUP_2026"
assert d.parse_mounted_at("Mounted /dev/sr0 at /media/u/My Disc.") == "/media/u/My Disc"     # spaces survive
assert d.parse_mounted_at("Error mounting /dev/sr0: no medium") == ""
assert d.Drive("/dev/sr1", "HL-DT-ST BD-RE BU40N").title == "HL-DT-ST BD-RE BU40N (/dev/sr1)"
real = d.list_drives(); print("drives here:", [x.title for x in real])
for x in real: print(x.device, "->", d.inspect(x.device).kind)

# mounting goes through udisksctl; here it is replaced with recorded outcomes
import subprocess
from ginlay import jobs


def mounting(outcome, fallback=""):
    """Result of mount() when udisksctl behaves as `outcome`: (stdout, stderr) or an exception."""
    def run(_cmd, **_kw):
        if isinstance(outcome, Exception):
            raise outcome
        return subprocess.CompletedProcess(_cmd, 0, *outcome)
    real = jobs.run, d.mount_point
    jobs.run, d.mount_point = run, lambda _dev: fallback
    try:
        return d.mount("/dev/sr9")
    except d.DriveError as exc:
        return f"error: {exc}"
    finally:
        jobs.run, d.mount_point = real


assert mounting(("Mounted /dev/sr9 at /media/u/D.", "")) == "/media/u/D"
assert mounting(("", ""), fallback="/media/u/E") == "/media/u/E"
assert mounting(("", "not authorized\n")) == "error: not authorized"
assert mounting(("busy", "")) == "error: busy"
assert mounting(("", "")) == "error: Could not mount /dev/sr9."
assert "not installed" in mounting(FileNotFoundError())
assert mounting(subprocess.TimeoutExpired("udisksctl", 60)) == "error: The drive did not respond."
print("drives: all checks passed")
