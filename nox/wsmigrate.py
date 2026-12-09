"""Workspaces, step 3: first-start migration into the "Current job" workspace.

Nothing moves. The workspace's data folder is an absolute pointer to the existing data folder, so TASKS.md, topics, documents, meetings and chats
stay exactly where they are. The migration only ADDS: workspaces.json, workspaces/current-job/, an empty venting/ folder and migration.json.
It is safe to run any number of times (once migration.json says done it does nothing), it checks counts before and after and stops (leaving the
old behaviour in charge) if they differ, and rollback() puts everything it added aside (never deletes) so the app falls back to the old paths.

Rules and routing phrases are COUNTED here; they are converted into the Teach store in step 7 (the originals are never touched).
Standard library only."""
import json, os, shutil, time
from pathlib import Path

from . import wsstore

FLAG = "migration.json"
CONTROL = ("TASKS.md", "nox-rules.json", "routing.json", "topics-meta.json", "settings.json", "jobs.json")
OWN = {"workspaces", "workspaces.json", FLAG, "venting"}


class MigrationError(RuntimeError):
    pass


def _inventory(root):
    """(files, bytes) of everything the old app owns: the data folder minus what the migration itself adds (and minus its safety copies)."""
    n = size = 0
    root = Path(root)
    for p in root.rglob("*"):
        rel = p.relative_to(root).parts
        if rel[0] in OWN or rel[0].startswith("workspaces-migration-") or rel[0].startswith("workspaces-rolledback-"):
            continue
        if p.is_file():
            n += 1
            size += p.stat().st_size
    return n, size


def _json_len(p, key=None):
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if key:
        d = d.get(key) if isinstance(d, dict) else None
    return len(d) if isinstance(d, (list, dict)) else 0


def _phrases(root):
    """How many phrases routing.json holds (add + block, all routes)."""
    try:
        d = json.loads((Path(root) / "routing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return sum(len(v.get("add", [])) + len(v.get("block", [])) for v in d.values() if isinstance(v, dict)) if isinstance(d, dict) else 0


def counts(root, topics_fn):
    """The numbers the user sees, taken straight from the files. `topics_fn()` returns the tracker's topics (each {"tasks": [...]})."""
    tps = topics_fn()
    n, size = _inventory(root)
    return {"topics": len(tps), "tasks": sum(len(t.get("tasks", [])) for t in tps), "rules": _json_len(Path(root) / "nox-rules.json"),
            "phrases": _phrases(root), "files": n, "bytes": size}


def status(root):
    try:
        return json.loads((Path(root) / FLAG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def migrated(root):
    s = status(root)
    return bool(s and s.get("done")) and wsstore.exists(root)


def summary_text(c):
    return "Moved into Current job: %d topics, %d tasks, %d rules, %d phrases" % (c["topics"], c["tasks"], c["rules"], c["phrases"])


def migrate(root, topics_fn, today=None, now=None):
    """Returns {"state": "done"|"already"|"aborted", "counts": {...}, "message": str}. Never raises for a mismatch: it rolls back and says so."""
    root = Path(root)
    if migrated(root):
        return {"state": "already", "counts": status(root)["counts"], "message": "Already migrated."}
    stamp = now or time.strftime("%Y%m%d-%H%M%S")
    before = counts(root, topics_fn)
    # 1. a safety copy of the small control files (the full nightly backup covers everything else)
    safe = root / ("workspaces-migration-%s" % stamp)
    safe.mkdir(parents=True, exist_ok=True)
    for name in CONTROL:
        if (root / name).is_file():
            shutil.copy2(root / name, safe / name)
    created = []
    try:
        # 2. the workspace: an absolute pointer to the folder that is already there
        if wsstore.exists(root) and not any(r["id"] == "current-job" for r in wsstore.list_all(root, True)):
            raise MigrationError("workspaces.json exists but has no Current job; not touching it.")
        if not wsstore.exists(root):
            wsstore.create(root, "Current job", ws_id="current-job", data_dir=str(root.resolve()), default_label="local-only", today=today)
            created += ["workspaces", "workspaces.json"]
        # 3. venting starts empty (decided by Kris)
        if not (root / "venting").exists():
            (root / "venting").mkdir()
            created.append("venting")
        # 4. the same counts, read again through the new path
        from . import workspace
        data = wsstore.data_path(root, "current-job")
        if data.resolve() != root.resolve():
            raise MigrationError("The workspace does not point at the existing data folder.")
        after = counts(data, topics_fn)
        if after != before:
            raise MigrationError("Counts changed during migration: before %s, after %s" % (before, after))
        (root / FLAG).write_text(json.dumps({"version": 1, "done": True, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "counts": before,
                                              "venting": "started empty", "safety_copy": safe.name}, indent=2) + "\n", encoding="utf-8")
        return {"state": "done", "counts": before, "message": summary_text(before)}
    except Exception as e:
        _set_aside(root, created, stamp)
        return {"state": "aborted", "counts": before, "message": "Migration stopped, the app keeps using its old folders: %s" % e}


def _set_aside(root, names, stamp):
    """Move what the migration added into workspaces-rolledback-<stamp>/ (never deleted)."""
    root = Path(root)
    names = [n for n in names if (root / n).exists()]
    if not names:
        return None
    dest = root / ("workspaces-rolledback-%s" % stamp)
    dest.mkdir(parents=True, exist_ok=True)
    for n in names:
        shutil.move(str(root / n), str(dest / n))
    return dest


def rollback(root, now=None):
    """Undo the migration: set workspaces.json, workspaces/, migration.json and the (empty) venting/ folder aside. No data was moved, so
    the old paths just work. A venting/ folder that already holds something is left where it is."""
    root = Path(root)
    stamp = now or time.strftime("%Y%m%d-%H%M%S")
    names = ["workspaces.json", "workspaces", FLAG]
    v = root / "venting"
    if v.is_dir() and not any(v.iterdir()):
        names.append("venting")
    return _set_aside(root, names, stamp)
