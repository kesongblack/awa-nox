"""AWA nightly backup (run by the Windows task "AWA nightly backup" at 02:00, or from Settings: "Back up now").

What is saved, into C:\\Users\\<you>\\AWA-backup:
  AWA-data-YYYY-MM-DD.tar.gz   everything the app stores: tasks, chats, documents and their versions, transcripts, jobs, settings, the PIN hash,
                               logs. (Meeting audio is kept separately, below, because it is large and never changes.)
  audio/                       every meeting recording, copied once and never overwritten or deleted
  uploads/                     the files you uploaded from your phone (the upload folder, wherever you moved it)
  files/                       the Files folder (AWA-Drop): your folders, uploads and the Word copies of documents; never deleted from
  backup-status.json           when the last backup ran and whether it worked (the app shows a warning if it is old or failed)
Daily archives are kept for 14 days, plus each Sunday's for 8 weeks.
NOT saved: models and other downloads (they can be downloaded again), the program files (kept in your Windows project folder), and the
files in your own folders that the assistant opens (they are yours; their earlier versions are in .awa-versions beside them).
Everything stays on this laptop. For safety against losing the laptop, also copy the AWA-backup folder somewhere else now and then.
"""
import hashlib, json, os, shutil, sys, tarfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
DATA = Path(os.environ.get("AWA_DATA", Path.home() / "AWA-data"))
DEST = Path(os.environ.get("AWA_BACKUP_DIR", "/mnt/c/Users/%s/AWA-backup" % os.environ.get("AWA_WIN_USER", "rocal")))
KEEP_DAYS, KEEP_SUNDAYS_DAYS = 14, 56
SKIP_DIRS = {"tmp", "cloud-sandbox"}          # scratch folders: nothing worth keeping


def is_audio(rel):
    parts = rel.parts
    if len(parts) > 3 and parts[0] == "workspaces" and parts[2] == "data":      # another workspace's recordings are kept the same way
        parts = parts[3:]
    return len(parts) >= 5 and parts[0] == "topics" and parts[2] == "meetings" and parts[4].startswith("audio.")


def data_files():
    """Every file to put in the archive (relative paths), and every meeting recording."""
    keep, audio = [], []
    for p in sorted(DATA.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(DATA)
        if rel.parts[0] in SKIP_DIRS or p.name.endswith(".tmp"):
            continue
        (audio if is_audio(rel) else keep).append(rel)
    return keep, audio


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def make_archive(keep, out):
    tmp = out.with_name(out.name + ".tmp")
    with tarfile.open(tmp, "w:gz") as tar:
        for rel in keep:
            tar.add(DATA / rel, arcname="AWA-data/" + str(rel).replace(os.sep, "/"), recursive=False)
    with tarfile.open(tmp, "r:gz") as tar:          # read it all back: a backup that cannot be read is no backup
        names = {m.name for m in tar.getmembers() if m.isfile()}
        for m in tar.getmembers():
            if m.isfile():
                tar.extractfile(m).read()
    missing = [str(r) for r in keep if "AWA-data/" + str(r).replace(os.sep, "/") not in names]
    if missing:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("The archive is missing %d file(s), e.g. %s" % (len(missing), missing[0]))
    tmp.replace(out)
    return len(names)


def copy_new(src, dst):
    """Copies files that are not in dst yet, or whose size differs. Never deletes anything in dst."""
    n = size = 0
    if not src.exists():
        return 0, 0
    for p in src.rglob("*"):
        if not p.is_file():
            continue
        t = dst / p.relative_to(src)
        if t.exists() and t.stat().st_size == p.stat().st_size:
            continue
        t.parent.mkdir(parents=True, exist_ok=True)
        tmp = t.with_name(t.name + ".tmp")
        shutil.copy2(p, tmp)
        if tmp.stat().st_size != p.stat().st_size:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Copy of %s is incomplete." % p.name)
        tmp.replace(t)
        n += 1
        size += p.stat().st_size
    return n, size


def upload_dir():
    try:
        from . import files
        files.init(DATA)
        return Path(files.upload_dir())
    except Exception:
        return None


def drop_dir():
    """The Files folder. A copy of the data (a test) is never paired with the real Files folder."""
    try:
        if not os.environ.get("AWA_DROP") and DATA != Path.home() / "AWA-data":
            return None
        from . import dropbox, files
        files.init(DATA)
        return dropbox.path()
    except Exception:
        return None


def prune():
    now = time.time()
    for a in DEST.glob("AWA-data-*.tar.gz"):
        try:
            day = time.strptime(a.name[len("AWA-data-"):-len(".tar.gz")], "%Y-%m-%d")
        except ValueError:
            continue
        age = (now - time.mktime(day)) / 86400
        if age > KEEP_SUNDAYS_DAYS or (age > KEEP_DAYS and day.tm_wday != 6):
            a.unlink(missing_ok=True)


def main():
    status = {"ok": False, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "error": ""}
    try:
        if not DATA.is_dir():
            raise RuntimeError("The data folder %s does not exist." % DATA)
        DEST.mkdir(parents=True, exist_ok=True)
        keep, audio = data_files()
        out = DEST / ("AWA-data-%s.tar.gz" % time.strftime("%Y-%m-%d"))
        nfiles = make_archive(keep, out)
        copied_audio = 0
        for rel in audio:
            t = DEST / "audio" / rel
            if not (t.exists() and t.stat().st_size == (DATA / rel).stat().st_size):
                t.parent.mkdir(parents=True, exist_ok=True)
                tmp = t.with_name(t.name + ".tmp")
                shutil.copy2(DATA / rel, tmp)
                tmp.replace(t)
                copied_audio += 1
        ud = upload_dir()
        un, usize = copy_new(ud, DEST / "uploads") if ud and ud.exists() else (0, 0)
        dd = drop_dir()
        dn = copy_new(dd, DEST / "files")[0] if dd and dd.exists() else 0
        prune()
        audio_total = sum(1 for _ in (DEST / "audio").rglob("audio.*")) if (DEST / "audio").exists() else 0
        status.update(ok=True, archive=out.name, size=out.stat().st_size, files=nfiles, audio_files=audio_total, audio_new=copied_audio,
                      uploads_new=un, files_new=dn, source_files=len(keep), audio_source_files=len(audio))
        line = "backup ok: %s (%d files, %.1f KB), audio: %d recording(s) (%d new), uploads: %d new, Files folder: %d new" % (out.name, nfiles, out.stat().st_size / 1024, audio_total, copied_audio, un, dn)
    except Exception as e:
        status["error"] = str(e)[:300]
        line = "BACKUP FAILED: " + status["error"]
    text = json.dumps(status)
    for target in (DATA / "backup-status.json", DEST / "backup-status.json"):     # (each on its own: a missing data folder must not hide the failure)
        try:
            target.parent.mkdir(parents=True, exist_ok=True) if target.parent != DATA else None
            target.write_text(text, encoding="utf-8")
        except OSError:
            pass
    try:
        with (DEST / "backup.log").open("a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), line))
    except OSError:
        pass
    print(line)
    return 0 if status["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
