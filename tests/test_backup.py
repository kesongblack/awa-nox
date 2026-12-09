"""Tests for the backup and restore tools. Everything happens in temporary folders. Run: python3 test_backup.py"""
import json, os, shutil, subprocess, sys, tarfile, tempfile, time
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-backuptest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "backup")
from nox import backup, restore, files   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

D, B = backup.DATA, backup.DEST
def put(rel, data, base=D):
    p = base / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data if isinstance(data, bytes) else data.encode()); return p
put("TASKS.md", "| Sub-task |\n| Task one |\n")
put("settings.json", json.dumps({"folders": [], "upload_dir": str(work / "uploads")}))
put("auth.json", '{"hash": "abc"}')
put("topics/work/docs/Plan.md", "label: local-only\n\n# Plan\n")
put("topics/work/docs/.versions/Plan/20260101-000000.md", "old plan")
put("topics/work/chats/chat.jsonl", '{"role":"user","content":"hi"}\n')
put("topics/work/meetings/m1/audio.webm", b"A" * 5000)
put("topics/work/meetings/m1/meta.json", '{"name":"Meeting - x"}')
put("topics/work/meetings/m1/segments.json", '{"segments":[]}')
put("topics/work/meetings/m2/audio.m4a", b"B" * 3000)
put("tmp/voice-1.webm", b"junk")
put("cloud-sandbox/x", b"junk")
put("jobs.json", "[]")
put("topics/work/docs/half.md.tmp", "half-written")
put("a.pdf", b"P" * 100, work / "uploads")
put("sub/b.docx", b"D" * 200, work / "uploads")

keep, audio = backup.data_files()
ks = {str(r) for r in keep}
check("the archive list has the app's data", {"TASKS.md", "settings.json", "auth.json", "jobs.json", "topics/work/docs/Plan.md", "topics/work/chats/chat.jsonl"} <= ks)
check("earlier versions of documents are included", "topics/work/docs/.versions/Plan/20260101-000000.md" in ks)
check("transcript data beside a recording is included", "topics/work/meetings/m1/meta.json" in ks and "topics/work/meetings/m1/segments.json" in ks)
check("recordings are handled separately, not in the archive list", len(audio) == 2 and not any("audio." in k for k in ks))
check("scratch folders and half-written files are skipped", not any(k.startswith(("tmp/", "cloud-sandbox/")) or k.endswith(".tmp") for k in ks))

rc = backup.main()
st = json.loads((B / "backup-status.json").read_text())
arc = B / ("AWA-data-%s.tar.gz" % time.strftime("%Y-%m-%d"))
check("a backup run succeeds and writes a status file", rc == 0 and st["ok"] and arc.exists() and not list(B.glob("*.tmp")))
check("the status is also kept inside the data (so the app can show it)", json.loads((D / "backup-status.json").read_text())["ok"] is True)
with tarfile.open(arc) as t:
    names = {m.name for m in t.getmembers() if m.isfile()}
check("the archive holds every data file and no recording", "AWA-data/TASKS.md" in names and "AWA-data/topics/work/docs/Plan.md" in names and not any("audio." in n for n in names))
check("every recording is copied to the audio folder", (B / "audio/topics/work/meetings/m1/audio.webm").read_bytes() == b"A" * 5000 and (B / "audio/topics/work/meetings/m2/audio.m4a").exists())
check("uploaded files are copied, folders included", (B / "uploads/a.pdf").read_bytes() == b"P" * 100 and (B / "uploads/sub/b.docx").exists())
check("the status counts them", st["audio_files"] == 2 and st["audio_new"] == 2 and st["uploads_new"] == 2)
check("the log has a line", "backup ok" in (B / "backup.log").read_text())

rc = backup.main()
st2 = json.loads((B / "backup-status.json").read_text())
check("a second run copies no recording or upload again", rc == 0 and st2["audio_new"] == 0 and st2["uploads_new"] == 0 and st2["audio_files"] == 2)
(D / "topics/work/meetings/m1/audio.webm").unlink()
backup.main()
check("a recording deleted from the app is NOT deleted from the backup", (B / "audio/topics/work/meetings/m1/audio.webm").exists())
(work / "uploads/a.pdf").write_bytes(b"P" * 150)
backup.main()
check("a changed upload is copied again", (B / "uploads/a.pdf").stat().st_size == 150)

# retention
def old(days, name=None):
    day = time.localtime(time.time() - days * 86400)
    p = B / ("AWA-data-%s.tar.gz" % time.strftime("%Y-%m-%d", day)); p.write_bytes(b"x"); return p, day.tm_wday
a3, _ = old(3); a20, w20 = old(20); a40, w40 = old(40); a70, w70 = old(70)
sun = None
for k in range(15, 55):
    p, w = old(k)
    if w == 6: sun = p; break
    p.unlink()
backup.prune()
check("recent archives are kept", a3.exists())
check("old weekday archives are removed", (not a20.exists()) if w20 != 6 else a20.exists())
check("a Sunday archive is kept for 8 weeks", sun is not None and sun.exists())
check("anything older than 8 weeks is removed", not a70.exists())
check("today's archive survives pruning", arc.exists())

# a bad run is reported, not hidden
os.rename(D, work / "data-moved")
rc = backup.main()
st3 = json.loads((B / "backup-status.json").read_text())
check("a failing backup says so in the status and the exit code", rc == 1 and st3["ok"] is False and "does not exist" in st3["error"])
os.rename(work / "data-moved", D)

# restoring
target = work / "restored"
n = restore.unpack(arc, target, with_audio=True)
check("a backup unpacks into a new folder", (target / "AWA-data/TASKS.md").read_text() == "| Sub-task |\n| Task one |\n")
check("with --audio the recordings come back too", n == 2 and (target / "AWA-data/topics/work/meetings/m1/audio.webm").read_bytes() == b"A" * 5000)
try:
    restore.unpack(arc, target); refused = False
except SystemExit as e:
    refused = "already exists" in str(e)
check("restoring refuses to write into a folder that already has files", refused)
bad = work / "evil.tar.gz"
with tarfile.open(bad, "w:gz") as t:
    f = work / "x.txt"; f.write_text("x"); t.add(f, arcname="../../escape.txt")
try:
    restore.unpack(bad, work / "r2"); safe = False
except SystemExit as e:
    safe = "unsafe path" in str(e)
check("an archive that tries to write outside its folder is refused", safe and not (work.parent / "escape.txt").exists())
# the check command, end to end (includes starting the app code on the restored copy)
backup.main()
(D / "topics/work/meetings/m1").mkdir(parents=True, exist_ok=True)
put("topics/work/meetings/m1/audio.webm", b"A" * 5000)
backup.main()
(work / "data/TASKS.md").write_text("| Sub-task |\n| Edited after the backup |\n")
os.utime(work / "data/TASKS.md", (time.time() + 10, time.time() + 10))
env = dict(os.environ)
r = subprocess.run([sys.executable, os.path.join(HERE, "restore.py"), "check"], env=env, capture_output=True, text=True, timeout=300)
check("the restore check passes on a good backup", r.returncode == 0 and "RESULT: OK" in r.stdout)
import re
m = re.search(r"edited since the backup: (\d+)", r.stdout)
check("it tells apart edits made after the backup from damage", m and int(m.group(1)) >= 1 and "PROBLEM" not in r.stdout)
check("it shows the app can read the restored copy", "'topics'" in r.stdout and "the app reads the restored copy: {" in r.stdout)
check("it leaves no scratch folder behind", not list(Path.home().glob("awa-restore-check-*")))
# damage is caught
newest = sorted(B.glob("AWA-data-*.tar.gz"))[-1]
newest.write_bytes(newest.read_bytes()[:200])
r = subprocess.run([sys.executable, os.path.join(HERE, "restore.py"), "check"], env=env, capture_output=True, text=True, timeout=300)
check("a damaged archive is reported, not trusted", r.returncode != 0)

# what the app shows
from nox import server
(D / "backup-status.json").unlink(missing_ok=True)
check("with no status file the app says no backup has run", server.backup_status().get("never") is True)
(D / "backup-status.json").write_text(json.dumps({"ok": True, "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3 * 3600)), "files": 5}))
bs = server.backup_status()
check("the age of the last backup is worked out in hours", bs["ok"] and 2.9 <= bs["age_hours"] <= 3.1 and bs["running"] is False)
(D / "backup-status.json").write_text(json.dumps({"ok": False, "time": "2026-01-01T00:00:00", "error": "disk full"}))
bs = server.backup_status()
check("a failed backup is reported with its reason and a large age", bs["ok"] is False and bs["error"] == "disk full" and bs["age_hours"] > 1000)

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
