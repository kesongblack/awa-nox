"""Retention clean-up (workspaces, step 13): older venting messages and older meeting recordings, previewed first, then MOVED to a trash folder.

Never touches tasks, documents, topics, chats or rules, and never deletes: everything goes to <root>/retention-trash/<stamp>/ with its original path,
so it can be put back by hand. Nothing runs unless apply() is called (the app asks the person after showing preview())."""
import json, os, shutil, time
from pathlib import Path

from . import venting, wsstore

TS = "%Y-%m-%dT%H:%M:%S"


def _secs(stamp):
    return time.mktime(time.strptime(str(stamp)[:19], TS))


def _age_days(stamp, now):
    try:
        return (_secs(now) - _secs(stamp)) / 86400
    except ValueError:
        return 0


def _workspaces(root):
    if not wsstore.exists(root):
        return [{"id": "current-job", "retention": dict(wsstore.DEFAULT_RETENTION), "data": Path(root)}]
    out = []
    for w in wsstore.list_all(root):
        out.append({"id": w["id"], "retention": w.get("retention") or dict(wsstore.DEFAULT_RETENTION), "data": Path(wsstore.data_path(root, w["id"]))})
    return out


def venting_days(root):
    """The venting chat is device-wide, so the shortest setting among the workspaces applies (empty = keep for that workspace)."""
    vals = [w["retention"].get("venting_days") for w in _workspaces(root)]
    vals = [v for v in vals if v]
    return min(vals) if vals else None


def preview(root, now=None):
    now = now or time.strftime(TS)
    root = Path(root)
    out = {"venting": {"days": venting_days(root), "messages": 0}, "audio": []}
    vd = out["venting"]["days"]
    if vd:
        out["venting"]["messages"] = sum(1 for m in venting.history(root, 10 ** 9) if m.get("ts") and _age_days(m["ts"], now) > vd)
    for w in _workspaces(root):
        days = w["retention"].get("audio_days")
        if not days:
            continue
        base = w["data"] / "topics"
        for p in sorted(base.glob("*/meetings/*/audio.*")) if base.is_dir() else []:
            if p.is_file() and (_secs(now) - p.stat().st_mtime) / 86400 > days:
                out["audio"].append({"ws": w["id"], "path": str(p.relative_to(root)), "bytes": p.stat().st_size, "age_days": int((_secs(now) - p.stat().st_mtime) / 86400)})
    out["audio_bytes"] = sum(a["bytes"] for a in out["audio"])
    return out


def apply(root, now=None):
    """Moves what preview() lists into retention-trash. Returns what was moved."""
    now = now or time.strftime(TS)
    root = Path(root)
    pv = preview(root, now)
    box = root / "retention-trash" / time.strftime("%Y%m%d-%H%M%S", time.strptime(now[:19], TS))
    moved = {"venting": 0, "audio": 0, "trash": str(box)}
    vd = pv["venting"]["days"]
    if vd and pv["venting"]["messages"]:
        p = venting.folder(root) / "chat.jsonl"
        keep, gone = [], []
        for l in p.read_text(encoding="utf-8").splitlines():
            try:
                ts = json.loads(l).get("ts", "")
            except ValueError:
                ts = ""
            (gone if ts and _age_days(ts, now) > vd else keep).append(l)
        box.mkdir(parents=True, exist_ok=True)
        (box / "venting-chat.jsonl").write_text("\n".join(gone) + "\n", encoding="utf-8")
        tmp = p.with_suffix(".tmp")
        tmp.write_text("".join(l + "\n" for l in keep), encoding="utf-8")
        os.replace(tmp, p)
        moved["venting"] = len(gone)
    for a in pv["audio"]:
        src = root / a["path"]
        dst = box / a["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        moved["audio"] += 1
    return moved
