"""AWA: renaming, archiving and trashing topics.

* Rename: the topic keeps all its tasks, chats, documents, meetings and its label. Its folder is renamed and the jobs that save into it follow.
* Archive: the topic disappears from Today, the Tracker, Chat and scheduled jobs but nothing is moved or deleted; search still finds it.
  Restore it any time.
* Trash: the topic and everything in it (tasks, chats, documents, transcripts, recordings) is moved into AWA-data/trash. Nothing is erased
  until you choose "Delete forever" on it there. Restoring brings it back as it was. The trash is included in the nightly backup.
"""
import json, re, shutil, time
from pathlib import Path

from . import workspace


def _meta_path(srv):
    return workspace.ctx_for(srv).topics_meta()


def _meta(srv):
    try:
        m = json.loads(_meta_path(srv).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = {}
    m.setdefault("archived", [])
    return m


def _save_meta(srv, m):
    tmp = _meta_path(srv).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_meta_path(srv))


def flag(srv, topics):
    """Adds "archived": true/false to topic dicts for the app."""
    arch = set(_meta(srv)["archived"])
    return [{**t, "archived": t["name"] in arch} for t in topics]


def _clean_name(name):
    n = re.sub(r"\s+", " ", str(name or "")).strip()
    if not n:
        raise ValueError("Give the topic a name.")
    if len(n) > 60:
        raise ValueError("That name is too long (60 characters at most).")
    return n


def _folder(srv, name):
    return workspace.ctx_for(srv).topic_dir(srv.slug(name))


def _topic(srv, topics, name):
    t = next((x for x in topics if x["name"] == name), None)
    if t is None:
        raise ValueError("There is no topic called “%s”." % name)
    return t


def rename(srv, old, new):
    new = _clean_name(new)
    with srv.LOCK:
        topics = srv.load_topics()
        t = _topic(srv, topics, old)
        if new == old:
            return topics
        if any(x["name"].lower() == new.lower() for x in topics if x is not t):
            raise ValueError("There is already a topic called “%s”." % new)
        src, dst = _folder(srv, old), _folder(srv, new)
        if srv.slug(old) != srv.slug(new):
            if dst.exists():
                raise ValueError("A folder for “%s” already exists (left over from an earlier topic). Choose another name." % new)
            if src.exists():
                src.rename(dst)
        t["name"] = new
        srv.save_topics(topics)
        m = _meta(srv)
        m["archived"] = [new if n == old else n for n in m["archived"]]
        _save_meta(srv, m)
        # things that remember the topic by name
        from . import jobs
        js = jobs.load(srv)
        for j in js:
            if j["topic"] == old:
                j["topic"] = new
        jobs.save(srv, js)
        cp = workspace.ctx_for(srv).completions()
        if cp.exists():
            out = []
            for line in cp.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(line)
                    if r.get("topic") == old:
                        r["topic"] = new
                    out.append(json.dumps(r, ensure_ascii=False))
                except ValueError:
                    out.append(line)
            cp.write_text("\n".join(out) + ("\n" if out else ""), encoding="utf-8")
        for mp in dst.glob("meetings/*/meta.json"):
            try:
                mm = json.loads(mp.read_text(encoding="utf-8"))
                if mm.get("topic") == old:
                    mm["topic"] = new
                    mp.write_text(json.dumps(mm, ensure_ascii=False), encoding="utf-8")
            except (OSError, ValueError):
                pass
        return topics


def set_archived(srv, name, archived):
    with srv.LOCK:
        _topic(srv, srv.load_topics(), name)
        m = _meta(srv)
        if archived and name not in m["archived"]:
            m["archived"].append(name)
        if not archived:
            m["archived"] = [n for n in m["archived"] if n != name]
        _save_meta(srv, m)
        if archived:       # an archived topic's scheduled jobs would only produce reports nobody looks at: pause them
            from . import jobs
            js = jobs.load(srv)
            for j in js:
                if j["topic"] == name and j["enabled"]:
                    j["enabled"], j["next_run"] = False, ""
            jobs.save(srv, js)
        return srv.load_topics()


# ---------- trash ----------
def _trash_dir(srv):
    d = workspace.ctx_for(srv).trash_dir()
    d.mkdir(exist_ok=True)
    return d


def trash(srv, name):
    with srv.LOCK:
        topics = srv.load_topics()
        t = _topic(srv, topics, name)
        tid = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), srv.slug(name))
        box = _trash_dir(srv) / tid
        box.mkdir(parents=True)
        src = _folder(srv, name)
        if src.exists():
            shutil.move(str(src), str(box / "data"))
        (box / "topic.json").write_text(json.dumps({"topic": t, "was_archived": name in _meta(srv)["archived"], "trashed_at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False), encoding="utf-8")
        srv.save_topics([x for x in topics if x["name"] != name])
        m = _meta(srv)
        m["archived"] = [n for n in m["archived"] if n != name]
        _save_meta(srv, m)
        from . import jobs
        js = jobs.load(srv)
        for j in js:
            if j["topic"] == name and j["enabled"]:
                j["enabled"], j["next_run"] = False, ""
        jobs.save(srv, js)
        return srv.load_topics()


def list_trash(srv):
    out = []
    for box in sorted(_trash_dir(srv).iterdir(), reverse=True):
        try:
            info = json.loads((box / "topic.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        data = box / "data"
        out.append({"id": box.name, "name": info["topic"]["name"], "trashed_at": info["trashed_at"], "tasks": len(info["topic"]["tasks"]),
                    "docs": len(list((data / "docs").glob("*.md"))) if (data / "docs").exists() else 0,
                    "size": sum(f.stat().st_size for f in data.rglob("*") if f.is_file()) if data.exists() else 0})
    return out


def _box(srv, tid):
    tid = re.sub(r"[^A-Za-z0-9._-]", "", str(tid))
    box = _trash_dir(srv) / tid
    if not tid or not (box / "topic.json").exists():
        raise ValueError("That item is not in the trash.")
    return box


def restore(srv, tid):
    with srv.LOCK:
        box = _box(srv, tid)
        info = json.loads((box / "topic.json").read_text(encoding="utf-8"))
        t = info["topic"]
        topics = srv.load_topics()
        name = t["name"]
        n = 1
        while any(x["name"].lower() == name.lower() for x in topics) or _folder(srv, name).exists():
            n += 1
            name = "%s (restored%s)" % (t["name"], "" if n == 2 else " %d" % (n - 1))
        t["name"] = name
        if (box / "data").exists():
            shutil.move(str(box / "data"), str(_folder(srv, name)))
        srv.save_topics(topics + [t])
        if info.get("was_archived"):
            m = _meta(srv)
            m["archived"].append(name)
            _save_meta(srv, m)
        shutil.rmtree(box)
        return srv.load_topics(), name


def purge(srv, tid):
    """Deletes a trashed topic for good. The only irreversible step: the app asks twice, and this is the only place it happens."""
    with srv.LOCK:
        box = _box(srv, tid)
        shutil.rmtree(box)
