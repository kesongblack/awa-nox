"""AWA: scheduled jobs. You describe a report once ("every Monday 8:00, from last week's completed tasks and meetings, write a
status report") and the laptop writes it on schedule with the LOCAL model and saves it as a document in a topic.

* Jobs never use the cloud. Whatever they read stays on the laptop, and the document they write is local-only.
* A job only reads: tasks, completions, chats, documents, meeting transcripts and files from your allowed folders. It can't change them.
* Reports are written by a small model: they are drafts to read, and each says which data it was made from.
* If the laptop was off at the scheduled time, the job runs when it is back on (if that is within 36 hours), once.
"""
import datetime as dt
import json, re, secrets, threading, time
from pathlib import Path

from . import files
from . import workspace

MAX_CHARS = 30000        # all the data given to the model (about 8,000 tokens: keeps the small model fast and accurate)
PER_SOURCE = 12000
KEEP_RUNS = 10
CATCH_UP_HOURS = 36
SOURCE_TYPES = ("tasks", "completed", "chats", "docs", "meetings", "file")
JOB_LOCK = threading.Lock()      # one job at a time, so the laptop stays responsive
RUNNING = {}                     # job id -> started (epoch)
_state = threading.Lock()


# ---------- storage ----------
def _path(srv):
    return workspace.ctx_for(srv).jobs_file()


def load(srv):
    try:
        return json.loads(_path(srv).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save(srv, jobs):
    p = _path(srv)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(jobs, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


# ---------- validation ----------
def _int(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def clean(j, srv):
    """Checks a job sent by the app and returns it in canonical form. Raises ValueError with a plain message."""
    name = str(j.get("name") or "").strip()[:60]
    if not name:
        raise ValueError("Give the job a name.")
    topic = j.get("topic")
    if not any(t["name"] == topic for t in srv.load_topics()):
        raise ValueError("Choose the topic the report is saved in.")
    prompt = str(j.get("prompt") or "").strip()[:4000]
    if not prompt:
        raise ValueError("Say what the report should contain.")
    sch = j.get("schedule") or {}
    every = sch.get("every") if sch.get("every") in ("day", "week", "month") else "week"
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(sch.get("time") or ""))
    if not m:
        raise ValueError("The time should look like 08:30.")
    schedule = {"every": every, "time": m.group(0), "weekday": _int(sch.get("weekday"), 0, 6, 0), "day": _int(sch.get("day"), 1, 28, 1)}
    sources = []
    for s in (j.get("sources") or [])[:8]:
        t = s.get("type")
        if t not in SOURCE_TYPES:
            continue
        c = {"type": t}
        if t in ("tasks", "completed", "chats", "meetings"):
            c["scope"] = "all" if s.get("scope") == "all" else "topic"
        if t == "tasks":
            c["which"] = "all" if s.get("which") == "all" else "open"
        if t in ("completed", "chats", "meetings"):
            c["days"] = _int(s.get("days"), 1, 90, 7)
        if t == "docs":
            c["names"] = [str(n)[:80] for n in (s.get("names") or [])[:10] if str(n).strip()]
            if not c["names"]:
                continue
        if t == "file":
            c["path"] = str(s.get("path") or "").strip()[:500]
            if not c["path"]:
                continue
        sources.append(c)
    if not sources:
        raise ValueError("Choose at least one thing the report should be based on.")
    out = j.get("output") or {}
    output = {"doc": str(out.get("doc") or (name + " {date}")).strip()[:80], "mode": out.get("mode") if out.get("mode") in ("new", "replace", "append") else "new"}
    model = j.get("model") if j.get("model") in {m_["id"] for m_ in srv.MODELS} else srv.MODELS[0]["id"]
    return {"id": re.sub(r"[^a-z0-9]", "", str(j.get("id") or "").lower())[:12] or secrets.token_hex(4), "name": name, "topic": topic,
            "enabled": bool(j.get("enabled", True)), "schedule": schedule, "prompt": prompt, "sources": sources, "output": output, "model": model}


# ---------- schedule ----------
def next_run(job, now=None):
    now = now or dt.datetime.now()
    sch = job["schedule"]
    hh, mm = map(int, sch["time"].split(":"))
    at = lambda d: dt.datetime(d.year, d.month, d.day, hh, mm)
    if sch["every"] == "day":
        t = at(now)
        if t <= now:
            t += dt.timedelta(days=1)
    elif sch["every"] == "week":
        t = at(now) + dt.timedelta(days=(sch["weekday"] - now.weekday()) % 7)
        if t <= now:
            t += dt.timedelta(days=7)
    else:
        t = dt.datetime(now.year, now.month, sch["day"], hh, mm)
        if t <= now:
            t = dt.datetime(now.year + (now.month == 12), now.month % 12 + 1, sch["day"], hh, mm)
    return t.strftime("%Y-%m-%dT%H:%M")


def describe(job):
    s = job["schedule"]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return {"day": "every day", "week": "every " + days[s["weekday"]], "month": "on day %d of each month" % s["day"]}[s["every"]] + " at " + s["time"]


# ---------- gathering the data ----------
def _scope_topics(srv, job, src):
    from . import topics_admin
    archived = set(topics_admin._meta(srv)["archived"])      # "all topics" leaves out archived ones
    return [t for t in srv.load_topics() if (src.get("scope") == "all" and t["name"] not in archived) or t["name"] == job["topic"]]


def _cut(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + "\n[…cut: too long]"


def _when(due, now):
    """'(OVERDUE by 3 days)', '(due TODAY)', '(due in 2 days)': worked out here so the small model doesn't have to do date arithmetic."""
    try:
        n = (dt.datetime.strptime(due, "%Y-%m-%d").date() - now.date()).days
    except (TypeError, ValueError):
        return ""
    return " (OVERDUE by %d day%s)" % (-n, "" if n == -1 else "s") if n < 0 else " (due TODAY)" if n == 0 else " (due in %d day%s)" % (n, "" if n == 1 else "s")


def gather(srv, job):
    """Returns (text for the model, [short description of each source used], [problems])."""
    blocks, used, problems = [], [], []
    real = 0                     # sources that actually had something in them
    now = dt.datetime.now()
    for src in job["sources"]:
        try:
            t = src["type"]
            if t == "tasks":
                lines = []
                for tp in _scope_topics(srv, job, src):
                    for k in tp["tasks"]:
                        if k.get("archived"):
                            continue
                        if src.get("which") == "all" or k["status"] != "done":
                            from . import taskrules
                            bl = taskrules.blockers(tp, k)
                            lines.append("- [%s] %s | %s | priority %s | due %s%s%s%s%s" % (tp["name"], k["title"], k["status"], k["priority"] or "-", k["due"] or "-", _when(k["due"], now),
                                         " | repeats " + k["repeat"] if k["repeat"] else "", " | notes: " + k["notes"] if k["notes"] else "",
                                         " | BLOCKED, waiting on: " + ", ".join(b["title"] for b in bl) if bl else ""))
                head, body, label = "TASKS (%s)" % ("all" if src.get("which") == "all" else "not done"), "\n".join(lines) or "(none)", "tasks"
            elif t == "completed":
                cutoff = (now - dt.timedelta(days=src["days"])).strftime("%Y-%m-%dT%H:%M:%S")
                names = {tp["name"] for tp in _scope_topics(srv, job, src)}
                lines = []
                p = workspace.ctx_for(srv).completions()
                for l in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
                    try:
                        r = json.loads(l)
                    except ValueError:
                        continue
                    if r["ts"] >= cutoff and r["topic"] in names:
                        lines.append("- %s [%s] %s" % (r["ts"][:10], r["topic"], r["title"]))
                head, body, label = "TASKS COMPLETED in the last %d days" % src["days"], "\n".join(lines) or "(none recorded)", "completed tasks (%d days)" % src["days"]
            elif t == "chats":
                cutoff = (now - dt.timedelta(days=src["days"])).strftime("%Y-%m-%dT%H:%M:%S")
                lines = []
                for tp in _scope_topics(srv, job, src):
                    for f in sorted(srv.chats_dir(tp["name"]).glob("chat*.jsonl")):
                        for l in f.read_text(encoding="utf-8").splitlines():
                            try:
                                m = json.loads(l)
                            except ValueError:
                                continue
                            if m.get("ts", "") >= cutoff and m.get("content"):
                                lines.append("[%s %s] %s: %s" % (tp["name"], m["ts"][:10], "You" if m["role"] == "user" else "Assistant", _cut(m["content"], 500)))
                head, body, label = "CHAT MESSAGES in the last %d days" % src["days"], "\n".join(lines) or "(none)", "chats (%d days)" % src["days"]
            elif t == "docs":
                parts = []
                for n in src["names"]:
                    try:
                        parts.append("--- DOCUMENT: %s ---\n%s" % (n, _cut(srv.read_doc(job["topic"], n)["body"], PER_SOURCE // max(1, len(src["names"])))))
                    except (FileNotFoundError, ValueError):
                        problems.append("Document “%s” was not found." % n)
                head, body, label = "DOCUMENTS", "\n\n".join(parts) or "(none found)", "documents (%s)" % ", ".join(src["names"])
            elif t == "meetings":
                cutoff = time.time() - src["days"] * 86400
                parts = []
                for tp in _scope_topics(srv, job, src):
                    d = srv.docs_dir(tp["name"])
                    for f in sorted(d.glob("Meeting - *.md")) if d.exists() else []:
                        if f.stat().st_mtime >= cutoff:
                            parts.append("--- MEETING TRANSCRIPT: %s ---\n%s" % (f.stem, _cut(srv.parse_doc(f.read_text(encoding="utf-8"))[1], 8000)))
                head, body, label = "MEETINGS in the last %d days" % src["days"], "\n\n".join(parts) or "(none)", "meetings (%d days)" % src["days"]
            else:  # file
                r = files.read_file(src["path"])
                head, body, label = "FILE: " + r["name"], r["text"], "file " + r["name"]
            blocks.append("=== %s ===\n%s" % (head, _cut(body, PER_SOURCE)))
            used.append(label)
            if body.strip() not in EMPTY:
                real += 1
        except Exception as e:
            problems.append("%s: %s" % (src["type"], str(e)[:120]))
    text = ""
    for b in blocks:
        if len(text) + len(b) > MAX_CHARS:
            problems.append("Some data was left out because there was too much of it.")
            break
        text += b + "\n\n"
    return (text.strip() if real else ""), used, problems


EMPTY = {"(none)", "(none found)", "(none recorded)"}


SYSTEM = ("You write work reports for the user from the data they provide. Use only that data. Do not invent tasks, names, dates, numbers or "
          "events; if something asked for is not in the data, say it is not in the data. Write clear, concise Markdown that someone can read in a minute: "
          "short headings, bullet points, names and dates exactly as given.")


# ---------- running ----------
def _doc_name(srv, job, now):
    n = job["output"]["doc"].replace("{date}", now.strftime("%Y-%m-%d")).replace("{week}", now.strftime("%G-W%V")).replace("{time}", now.strftime("%H%M"))
    return srv.safe_name(n)


def run(srv, job_id, trigger="schedule"):
    """Runs one job now and records the result. Never raises: failures are recorded in the job's history."""
    with _state:
        if job_id in RUNNING:
            return {"ok": False, "error": "This job is already running."}
        RUNNING[job_id] = time.time()
    rec = {"at": time.strftime("%Y-%m-%d %H:%M"), "trigger": trigger, "ok": False}
    try:
        with JOB_LOCK:
            jobs = load(srv)
            job = next((j for j in jobs if j["id"] == job_id), None)
            if job is None:
                return {"ok": False, "error": "No such job."}
            now = dt.datetime.now()
            try:
                if not any(t["name"] == job["topic"] for t in srv.load_topics()):
                    raise ValueError("The topic “%s” no longer exists. Edit the job and choose another." % job["topic"])
                data, used, problems = gather(srv, job)
                if not data:
                    raise ValueError("There was no data to work from. " + " ".join(problems))
                msgs = [{"role": "system", "content": SYSTEM + " Today is %s." % now.strftime("%A %d %B %Y")},
                        {"role": "user", "content": "WHAT TO WRITE:\n%s\n\nDATA:\n%s" % (job["prompt"], data)}]
                body = srv.call_ollama(msgs, job["model"]).strip()
                if not body:
                    raise ValueError("The model returned nothing.")
                header = "*Written by the job “%s” on %s from: %s. A local model wrote this from your data: check anything important.*" % (
                    job["name"], now.strftime("%Y-%m-%d %H:%M"), ", ".join(used))
                if problems:
                    header += "\n\n*Note: " + " ".join(problems) + "*"
                name = _doc_name(srv, job, now)
                with srv.LOCK:
                    exists = srv.doc_path(job["topic"], name).exists()
                    if job["output"]["mode"] == "append" and exists:
                        old = srv.read_doc(job["topic"], name)["body"]
                        srv.write_doc(job["topic"], name, "local-only", old.rstrip() + "\n\n---\n\n## %s\n\n%s\n\n%s" % (now.strftime("%Y-%m-%d %H:%M"), header, body))
                    elif job["output"]["mode"] == "replace" or not exists:
                        srv.write_doc(job["topic"], name, "local-only", "%s\n\n%s" % (header, body))
                    else:
                        n = 2
                        while srv.doc_path(job["topic"], "%s (%d)" % (name, n)).exists():
                            n += 1
                        name = "%s (%d)" % (name, n)
                        srv.write_doc(job["topic"], name, "local-only", "%s\n\n%s" % (header, body))
                rec.update(ok=True, doc=name, chars=len(body), note=" ".join(problems))
            except Exception as e:
                rec.update(error=str(e)[:300])
            jobs = load(srv)          # (re-read: the job may have been edited while it ran)
            for j in jobs:
                if j["id"] == job_id:
                    j["runs"] = ([rec] + j.get("runs", []))[:KEEP_RUNS]
                    if trigger == "schedule" or not j.get("next_run"):
                        j["next_run"] = next_run(j) if j["enabled"] else ""
            save(srv, jobs)
            return {"ok": rec["ok"], **rec}
    finally:
        with _state:
            RUNNING.pop(job_id, None)


def tick(srv):
    """Called every few seconds by the scheduler: runs whatever is due."""
    now = dt.datetime.now()
    for j in load(srv):
        if not j["enabled"] or not j.get("next_run") or j["id"] in RUNNING:
            continue
        due = dt.datetime.strptime(j["next_run"], "%Y-%m-%dT%H:%M")
        if due > now:
            continue
        if (now - due) > dt.timedelta(hours=CATCH_UP_HOURS):   # the laptop was off for too long: skip this one, plan the next
            jobs = load(srv)
            for k in jobs:
                if k["id"] == j["id"]:
                    k["runs"] = ([{"at": now.strftime("%Y-%m-%d %H:%M"), "trigger": "schedule", "ok": False, "error": "Skipped: the laptop was off at %s." % j["next_run"].replace("T", " ")}] + k.get("runs", []))[:KEEP_RUNS]
                    k["next_run"] = next_run(k)
            save(srv, jobs)
            continue
        run(srv, j["id"], "schedule")


def start(srv, every=20):
    def loop():
        while True:
            for ws_id in workspace.active_ids(srv.DATA):       # one pass per workspace in use
                try:
                    with workspace.using(ws_id):
                        tick(srv)
                except Exception:
                    pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="awa-jobs").start()


# ---------- what the app shows ----------
def listing(srv):
    out = []
    for j in load(srv):
        out.append({**j, "running": j["id"] in RUNNING, "when": describe(j)})
    return out


def upsert(srv, raw):
    jobs = load(srv)
    new = clean(raw, srv)
    old = next((j for j in jobs if j["id"] == new["id"]), None)
    if old is None:
        new["runs"], new["next_run"] = [], next_run(new) if new["enabled"] else ""
        jobs.append(new)
    else:
        new["runs"] = old.get("runs", [])
        changed = new["schedule"] != old["schedule"] or new["enabled"] != old["enabled"] or not old.get("next_run")
        new["next_run"] = (next_run(new) if new["enabled"] else "") if changed else old["next_run"]
        jobs[jobs.index(old)] = new
    save(srv, jobs)
    return new


def delete(srv, job_id):
    save(srv, [j for j in load(srv) if j["id"] != job_id])
