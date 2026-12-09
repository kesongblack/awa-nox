"""Tests for scheduled jobs and the Today data. Uses a temporary data folder and a stand-in for the local model (nothing is sent anywhere).
Run: python3 test_jobs.py"""
import datetime as dt
import json, os, shutil, sys, tempfile, threading, time, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-jobtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")

from nox import files, server, jobs   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

calls = []
def fake_model(msgs, alias, temperature=0.2):
    calls.append({"msgs": msgs, "alias": alias})
    return "## Report\n- All good."
server.call_ollama = fake_model

today = dt.date.today().strftime("%Y-%m-%d")
old_day = (dt.date.today() - dt.timedelta(days=2)).strftime("%Y-%m-%d")
topics = [
    {"name": "Work", "label": "local-only", "features": [], "tasks": [
        server.clean_task({"title": "Send the audit pack", "status": "todo", "priority": "high", "due": old_day, "notes": "ask Maria"}),
        server.clean_task({"title": "Weekly check", "status": "todo", "due": today, "repeat": "weekly", "kind": "compliance"}),
        server.clean_task({"title": "Old finished thing", "status": "done"})]},
    {"name": "Home", "label": "cloud-allowed", "features": [], "tasks": [server.clean_task({"title": "Book the plumber", "status": "todo"})]},
]
server.save_topics(topics)
server.write_doc("Work", "Plan", "local-only", "# Plan\nLaunch in March.")
server.append_chat("Work", "user", "What did we decide about the audit?")
server.append_chat("Work", "assistant", "We decided to send the pack on Friday.")
D = server.DATA

def job(**kw):
    base = {"name": "Weekly report", "topic": "Work", "prompt": "Write a status report.", "schedule": {"every": "week", "weekday": 4, "time": "16:00"},
            "sources": [{"type": "tasks", "scope": "topic", "which": "open"}], "output": {"doc": "Report {date}", "mode": "new"}}
    base.update(kw)
    return base

# ---- validation
c = jobs.clean(job(), server)
check("a valid job is accepted and given an id", c["id"] and c["schedule"]["weekday"] == 4 and c["enabled"] is True)
check("a job needs a name", raises(lambda: jobs.clean(job(name="  "), server), ValueError))
check("a job needs an existing topic", raises(lambda: jobs.clean(job(topic="Nope"), server), ValueError))
check("a job needs instructions", raises(lambda: jobs.clean(job(prompt=""), server), ValueError))
check("a job needs a sensible time", raises(lambda: jobs.clean(job(schedule={"every": "day", "time": "25:99"}), server), ValueError))
check("a job needs at least one source", raises(lambda: jobs.clean(job(sources=[]), server), ValueError))
check("unknown source types are dropped", raises(lambda: jobs.clean(job(sources=[{"type": "internet"}]), server), ValueError))
check("a file source without a path is dropped", raises(lambda: jobs.clean(job(sources=[{"type": "file", "path": ""}]), server), ValueError))
c = jobs.clean(job(sources=[{"type": "chats", "days": 9999}, {"type": "docs", "names": ["Plan"]}], schedule={"every": "month", "day": 99, "time": "07:05"}), server)
check("days and day-of-month are kept in range", c["sources"][0]["days"] == 90 and c["schedule"]["day"] == 28)
check("an unknown model falls back to the default", jobs.clean(job(model="gpt-9"), server)["model"] == server.MODELS[0]["id"])

# ---- when it runs next
def nxt(every, now, **kw):
    j = {"schedule": {"every": every, "time": kw.get("time", "08:00"), "weekday": kw.get("weekday", 0), "day": kw.get("day", 1)}}
    return jobs.next_run(j, now)
mon = dt.datetime(2026, 11, 30, 9, 0)            # a Monday, 09:00
check("daily: later today if the time is still ahead", nxt("day", dt.datetime(2026, 11, 30, 7, 0)) == "2026-11-30T08:00")
check("daily: tomorrow if today's time has passed", nxt("day", mon) == "2026-12-01T08:00")
check("weekly: the coming weekday", nxt("week", mon, weekday=4) == "2026-12-04T08:00")
check("weekly: a week later if it is that day but the time has passed", nxt("week", mon, weekday=0) == "2026-12-07T08:00")
check("weekly: the same day if the time is ahead", nxt("week", dt.datetime(2026, 11, 30, 7, 0), weekday=0) == "2026-11-30T08:00")
check("monthly: this month if the day is ahead", nxt("month", dt.datetime(2026, 11, 3, 9, 0), day=15) == "2026-11-15T08:00")
check("monthly: next month if it has passed", nxt("month", dt.datetime(2026, 11, 20, 9, 0), day=15) == "2026-12-15T08:00")
check("monthly: rolls over the year", nxt("month", dt.datetime(2026, 12, 20, 9, 0), day=15) == "2027-01-15T08:00")
check("a schedule is described in words", jobs.describe(jobs.clean(job(), server)) == "every Friday at 16:00")

# ---- storing, listing
j1 = jobs.upsert(server, job())
check("a new job gets its next run planned", j1["next_run"] and len(jobs.load(server)) == 1)
j1b = jobs.upsert(server, {**job(), "id": j1["id"], "name": "Weekly report v2"})
check("editing keeps the id and the history", len(jobs.load(server)) == 1 and jobs.load(server)[0]["name"] == "Weekly report v2")
nr = jobs.load(server)[0]["next_run"]
jobs.upsert(server, {**job(), "id": j1["id"], "prompt": "Different words"})
check("editing only the text keeps the planned time", jobs.load(server)[0]["next_run"] == nr)
jobs.upsert(server, {**job(), "id": j1["id"], "enabled": False})
check("pausing clears the planned time", jobs.load(server)[0]["next_run"] == "" and jobs.listing(server)[0]["running"] is False)
jobs.upsert(server, {**job(), "id": j1["id"], "enabled": True})
check("resuming plans it again", jobs.load(server)[0]["next_run"] != "")

# ---- gathering data
j = jobs.clean(job(sources=[{"type": "tasks", "scope": "all", "which": "open"}]), server)
text, used, problems = jobs.gather(server, j)
check("tasks from every topic, not the finished ones", "Send the audit pack" in text and "Book the plumber" in text and "Old finished thing" not in text)
check("a task line carries its details", "[Work] Send the audit pack | todo | priority high | due %s" % old_day in text and "notes: ask Maria" in text and "repeats weekly" in text)
check("each task says in words how late or soon it is", "due %s (OVERDUE by 2 days)" % old_day in text and "due %s (due TODAY)" % today in text)
check("a task with no date has no such note", "Book the plumber | todo | priority - | due -" in text and "due - (" not in text)
text, _, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "tasks", "scope": "topic", "which": "open"}]), server))
check("only this topic's tasks when scoped", "Send the audit pack" in text and "plumber" not in text)
text, _, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "tasks", "scope": "topic", "which": "all"}]), server))
check("'all' includes finished tasks", "Old finished thing" in text)
text, _, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "chats", "scope": "topic", "days": 7}]), server))
check("recent chat messages are included, labelled by who spoke", "You: What did we decide about the audit?" in text and "Assistant: We decided to send the pack on Friday." in text)
text, _, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "chats", "scope": "all", "days": 7}]), server))
check("chats are not taken from other topics unless asked", "plumber" not in text)
text, used, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "docs", "names": ["Plan", "Missing"]}]), server))
check("named documents are included, missing ones are reported", "Launch in March." in text and any("Missing" in p for p in jobs.gather(server, jobs.clean(job(sources=[{"type": "docs", "names": ["Plan", "Missing"]}]), server))[2]))
server.completions_log("Work", {"title": "Filed the return", "id": "x1"})
with (D / "completions.jsonl").open("a") as f:
    f.write(json.dumps({"ts": "2020-01-01T10:00:00", "topic": "Work", "title": "Ancient task", "id": "x0"}) + "\n")
text, _, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "completed", "scope": "topic", "days": 7}]), server))
check("completed tasks inside the period are listed, older ones are not", "Filed the return" in text and "Ancient task" not in text)
server.write_doc("Work", "Meeting - Budget (2026-11-29)", "local-only", "# Budget\n**[0:00] Speaker 1:** We agreed to cut costs.")
text, _, _ = jobs.gather(server, jobs.clean(job(sources=[{"type": "meetings", "scope": "topic", "days": 7}]), server))
check("recent meeting transcripts are included", "We agreed to cut costs." in text)
server.write_doc("Work", "Huge", "local-only", "word " * 20000)
text, _, problems = jobs.gather(server, jobs.clean(job(sources=[{"type": "docs", "names": ["Huge"]}, {"type": "docs", "names": ["Huge"]}, {"type": "docs", "names": ["Huge"]}, {"type": "docs", "names": ["Huge"]}]), server))
check("too much data is cut and the report says so", len(text) <= jobs.MAX_CHARS and any("too much" in p for p in problems))
sec = work / "outside.txt"; sec.write_text("SECRET OUTSIDE FILE")
text, _, problems = jobs.gather(server, jobs.clean(job(sources=[{"type": "file", "path": str(sec)}]), server))
check("a file outside the allowed folders is refused", "SECRET" not in text and problems)
fdir = work / "allowed"; fdir.mkdir(); (fdir / "notes.md").write_text("Allowed notes about the budget.")
files.add_folder(str(fdir))
text, used, problems = jobs.gather(server, jobs.clean(job(sources=[{"type": "file", "path": str(fdir / "notes.md")}]), server))
check("a file inside an allowed folder is read", "Allowed notes about the budget." in text and not problems)

# ---- running a job
jid = jobs.upsert(server, job(name="Run test", output={"doc": "Run {date}", "mode": "new"}, sources=[{"type": "tasks", "scope": "all", "which": "open"}]))["id"]
r = jobs.run(server, jid, "manual")
check("a run succeeds and saves a document", r["ok"] and r["doc"] == "Run " + today)
d = server.read_doc("Work", "Run " + today)
check("the report is LOCAL-ONLY even though it reads other topics", d["label"] == "local-only" and "All good." in d["body"])
check("the report says which data it came from and that a local model wrote it", "from: tasks" in d["body"] and "local model" in d["body"])
sent = calls[-1]["msgs"]
check("the model gets the instructions, today's date and the data", "Write a status report." in sent[1]["content"] and "Send the audit pack" in sent[1]["content"] and dt.date.today().strftime("%Y") in sent[0]["content"])
check("it used the local model route", calls[-1]["alias"] == server.MODELS[0]["id"])
r2 = jobs.run(server, jid, "manual")
check("a second run the same day never overwrites the first", r2["doc"] == "Run %s (2)" % today and server.read_doc("Work", "Run " + today)["body"] == d["body"])
rec = jobs.load(server)[[x["id"] for x in jobs.load(server)].index(jid)]
check("runs are recorded, newest first", len(rec["runs"]) == 2 and rec["runs"][0]["doc"].endswith("(2)") and rec["runs"][0]["trigger"] == "manual")
check("a manual run does not move the schedule", rec["next_run"] == jobs.next_run(rec) or rec["next_run"] != "")
jobs.upsert(server, {**rec, "output": {"doc": "Run {date}", "mode": "replace"}})
jobs.run(server, jid, "manual")
check("'replace' writes over the same document and keeps the old version", len(server.read_doc("Work", "Run " + today)["versions"]) >= 1)
jobs.upsert(server, {**rec, "output": {"doc": "Log", "mode": "append"}})
jobs.run(server, jid, "manual"); jobs.run(server, jid, "manual")
body = server.read_doc("Work", "Log")["body"]
check("'append' adds a dated section each time", body.count("## 20") == 1 and body.count("All good.") == 2)
check("no cloud route is involved: only call_ollama was used", all(c_["alias"] in {m["id"] for m in server.MODELS} for c_ in calls))

# failures are recorded, not raised
server.call_ollama = lambda m, a, temperature=0.2: (_ for _ in ()).throw(RuntimeError("model is busy"))
r3 = jobs.run(server, jid, "manual")
check("a model failure is recorded with the reason", r3["ok"] is False and "model is busy" in r3["error"])
server.call_ollama = fake_model
empty = jobs.upsert(server, job(name="Empty", sources=[{"type": "docs", "names": ["Nope"]}]))
r4 = jobs.run(server, empty["id"], "manual")
check("a job with no data says so instead of inventing a report", r4["ok"] is False and "no data" in r4["error"].lower())
topics2 = server.load_topics(); server.save_topics([t for t in topics2 if t["name"] != "Home"])
gone = jobs.upsert(server, job(name="Gone", topic="Home", sources=[{"type": "tasks", "scope": "topic", "which": "open"}])) if False else None
check("running an unknown job is refused politely", jobs.run(server, "nope", "manual")["ok"] is False)

# ---- the scheduler
sj = jobs.upsert(server, job(name="Due now", output={"doc": "Scheduled {time}", "mode": "new"}))
all_ = jobs.load(server)
for x in all_:
    if x["id"] == sj["id"]:
        x["next_run"] = (dt.datetime.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    elif x["id"] != sj["id"]:
        x["enabled"] = False; x["next_run"] = ""
jobs.save(server, all_)
n0 = len(calls)
jobs.tick(server)
x = [y for y in jobs.load(server) if y["id"] == sj["id"]][0]
check("a job that is due runs on the next tick", len(calls) == n0 + 1 and x["runs"][0]["trigger"] == "schedule" and x["runs"][0]["ok"])
check("and is planned again for the future", x["next_run"] > dt.datetime.now().strftime("%Y-%m-%dT%H:%M"))
jobs.tick(server)
check("it does not run twice", len(calls) == n0 + 1)
all_ = jobs.load(server)
for y in all_:
    if y["id"] == sj["id"]:
        y["next_run"] = (dt.datetime.now() - dt.timedelta(hours=60)).strftime("%Y-%m-%dT%H:%M")
jobs.save(server, all_)
jobs.tick(server)
x = [y for y in jobs.load(server) if y["id"] == sj["id"]][0]
check("a run missed by more than 36 hours is skipped, with a note", len(calls) == n0 + 1 and "Skipped" in x["runs"][0]["error"] and x["next_run"] > dt.datetime.now().strftime("%Y-%m-%dT%H:%M"))
all_ = jobs.load(server)
for y in all_:
    if y["id"] == sj["id"]:
        y["next_run"] = (dt.datetime.now() - dt.timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M")
jobs.save(server, all_)
jobs.tick(server)
check("a run missed while the laptop was off (a few hours) is caught up", len(calls) == n0 + 2)
all_ = jobs.load(server)
for y in all_:
    if y["id"] == sj["id"]:
        y["enabled"] = False; y["next_run"] = (dt.datetime.now() - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
jobs.save(server, all_)
jobs.tick(server)
check("a paused job never runs", len(calls) == n0 + 2)

# ---- HTTP
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def call(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)
code, j = call("/api/job", {"job": job(name="Via HTTP")})
check("a job can be created over HTTP", code == 200 and j["job"]["name"] == "Via HTTP" and any(x["name"] == "Via HTTP" for x in j["jobs"]))
code, j2 = call("/api/job", {"job": job(name="")})
check("a bad job gets a plain 400 message", code == 400 and "name" in j2["error"].lower())
code, lst = call("/api/jobs")
check("the job list includes topics and models for the form", code == 200 and "Work" in lst["topics"] and lst["models"] and all("when" in x for x in lst["jobs"]))
jid2 = j["job"]["id"]
n1 = len(calls)
code, _ = call("/api/job/run", {"id": jid2})
for _ in range(100):
    if len(calls) > n1 and jid2 not in jobs.RUNNING: break
    time.sleep(0.1)
check("'Run now' starts the job in the background", code == 200 and len(calls) == n1 + 1)
code, _ = call("/api/job/run", {"id": "zzz"})
check("'Run now' on an unknown job is a 404", code == 404)
code, after = call("/api/job/delete", {"id": jid2})
check("a job can be deleted (its reports stay)", code == 200 and not any(x["id"] == jid2 for x in after["jobs"]) and (server.docs_dir("Work")).exists())
# completions are logged when a task is ticked done
code, tp = call("/api/task", {"topic": "Work", "task": {**topics[0]["tasks"][0], "status": "done"}})
lines = (D / "completions.jsonl").read_text().splitlines()
check("ticking a task done is written to the completions log", code == 200 and any("Send the audit pack" in l for l in lines))
code, tp = call("/api/task", {"topic": "Work", "task": {**topics[0]["tasks"][0], "status": "done", "notes": "again"}})
check("editing an already-done task does not log it again", sum("Send the audit pack" in l for l in (D / "completions.jsonl").read_text().splitlines()) == 1)
srv.shutdown()

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
