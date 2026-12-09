"""Restore an AWA backup, or prove that the latest backup can be restored.

  python3 ~/awa/restore.py check                         restore the newest backup into a scratch folder, compare it with the live data,
                                                         start the app code on it, then delete the scratch folder. Changes nothing.
  python3 ~/awa/restore.py restore <archive|latest> <target-folder> [--audio]
                                                         unpack a backup into a NEW folder (it refuses to touch an existing one).
                                                         --audio also puts the meeting recordings back.
To put a restored copy in use: stop the app (systemctl --user stop awa), move your current ~/AWA-data aside (never delete it first),
move <target-folder>/AWA-data to ~/AWA-data, then start the app again (systemctl --user start awa).
"""
import hashlib, json, os, shutil, subprocess, sys, tarfile, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
from . import backup

DEST = backup.DEST


def newest():
    arcs = sorted(DEST.glob("AWA-data-*.tar.gz"))
    if not arcs:
        sys.exit("There is no backup in %s yet." % DEST)
    return arcs[-1]


def unpack(archive, target, with_audio=False):
    target = Path(target)
    if target.exists() and any(target.iterdir()):
        sys.exit("%s already exists and is not empty. Choose a new folder; nothing was changed." % target)
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar.getmembers():          # never write outside the target folder
            if m.name.startswith("/") or ".." in Path(m.name).parts:
                sys.exit("The archive contains an unsafe path (%s). Stopped." % m.name)
        tar.extractall(target, filter="data") if sys.version_info >= (3, 12) else tar.extractall(target)
    n_audio = 0
    if with_audio and (DEST / "audio").exists():
        for p in (DEST / "audio").rglob("*"):
            if p.is_file() and not p.name.endswith(".tmp"):
                t = target / "AWA-data" / p.relative_to(DEST / "audio")
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, t)
                n_audio += 1
    return n_audio


def check():
    arc = newest()
    arc_time = arc.stat().st_mtime
    scratch = Path(tempfile.mkdtemp(prefix="awa-restore-check-", dir=str(Path.home())))
    problems = []
    try:
        unpack(arc, scratch / "r", with_audio=True)
        root = scratch / "r" / "AWA-data"
        keep, audio = backup.data_files()
        same = changed = 0
        for rel in keep:
            live = backup.DATA / rel
            if not live.exists():
                continue
            got = root / rel
            if not got.exists():
                if live.stat().st_mtime < arc_time - 5:
                    problems.append("missing from the restored copy: %s" % rel)
                continue
            if backup.sha(live) == backup.sha(got):
                same += 1
            elif live.stat().st_mtime > arc_time - 5:
                changed += 1                    # edited after the backup was taken: expected
            else:
                problems.append("differs: %s" % rel)
        for rel in audio:
            got = root / rel
            if not got.exists():
                problems.append("recording not restored: %s" % rel)
            elif got.stat().st_size != (backup.DATA / rel).stat().st_size:
                problems.append("recording differs in size: %s" % rel)
        # the app itself can read the restored copy (the PIN file is left out of the copy so the check can look at the data)
        (root / "auth.json").unlink(missing_ok=True)
        probe = ("import json; from nox import server, jobs;t=server.load_topics();print(json.dumps({'topics':len(t),'tasks':sum(len(x['tasks']) for x in t),"
                 "'docs':sum(len(server.list_docs(x['name'])) for x in t),'jobs':len(jobs.load(server))}))")
        r = subprocess.run([sys.executable, "-c", probe], cwd=str(HERE), env=dict(os.environ, AWA_DATA=str(root)), capture_output=True, text=True, timeout=120)
        app = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None
        if app is None:
            problems.append("the app could not read the restored copy: " + (r.stderr or "")[-200:])
        live_t = subprocess.run([sys.executable, "-c", probe], cwd=str(HERE), env=dict(os.environ, AWA_DATA=str(backup.DATA)), capture_output=True, text=True, timeout=120)
        live_app = json.loads(live_t.stdout.strip().splitlines()[-1]) if live_t.returncode == 0 and live_t.stdout.strip() else {}
        print("Backup checked: %s (made %s)" % (arc.name, time.strftime("%Y-%m-%d %H:%M", time.localtime(arc_time))))
        print("  files identical to the live data: %d, edited since the backup: %d, recordings restored: %d" % (same, changed, len(audio)))
        print("  the app reads the restored copy: %s   (live: %s)" % (app, live_app))
        for p in problems:
            print("  PROBLEM:", p)
        print("RESULT:", "OK, this backup can be restored." if not problems else "PROBLEMS FOUND")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return 0 if not problems else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["check"]:
        sys.exit(check())
    if a[:1] == ["restore"] and len(a) >= 3:
        arc = newest() if a[1] == "latest" else Path(a[1])
        n = unpack(arc, a[2], "--audio" in a)
        print("Restored %s into %s/AWA-data (%d recordings put back). Nothing in your live data was touched." % (arc.name, a[2], n))
        sys.exit(0)
    print(__doc__)
    sys.exit(2)
