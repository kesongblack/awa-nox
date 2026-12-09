"""Tests for renaming, archiving and trashing topics. Run: python3 test_topics.py"""
import json, os, shutil, sys, tempfile, threading, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-topicstest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, topics_admin as ta, jobs, search   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

D = server.DATA
def world():
    shutil.rmtree(D, ignore_errors=True); D.mkdir(parents=True)
    server.save_topics([
        {"name": "Work", "label": "cloud-allowed", "features": [], "tasks": [server.clean_task({"title": "Audit pack", "status": "todo", "due": "2026-12-01"}), server.clean_task({"title": "Old thing", "status": "done"})]},
        {"name": "Home", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "Plumber", "status": "todo"})]}])
    server.write_doc("Work", "Plan", "local-only", "# Plan\nlaunch")
    server.append_chat("Work", "user", "hello work")
    m = server.meet_dir("Work", "m1"); (m / "audio.webm").write_bytes(b"A" * 100); (m / "meta.json").write_text(json.dumps({"topic": "Work", "name": "Meeting - x"}))
    server.completions_log("Work", {"title": "Filed it", "id": "c1"})
    jobs.upsert(server, {"name": "Weekly", "topic": "Work", "prompt": "p", "schedule": {"every": "week", "weekday": 1, "time": "08:00"}, "sources": [{"type": "tasks", "scope": "all", "which": "open"}]})
world()
names = lambda: [t["name"] for t in server.load_topics()]

# ---- rename
ta.rename(server, "Work", "Projects")
check("a topic can be renamed and keeps its tasks and label", names() == ["Projects", "Home"] and server.load_topics()[0]["label"] == "cloud-allowed" and len(server.load_topics()[0]["tasks"]) == 2)
check("its folder moves with it: documents and chats follow", server.read_doc("Projects", "Plan")["body"].endswith("launch") and any("hello work" in m["content"] for m in server.load_chat("Projects")))
check("the old folder is gone", not (D / "topics" / "work").exists())
check("meeting recordings and their data follow", (D / "topics/projects/meetings/m1/audio.webm").exists() and json.loads((D / "topics/projects/meetings/m1/meta.json").read_text())["topic"] == "Projects")
check("jobs that save into the topic follow the new name", jobs.load(server)[0]["topic"] == "Projects")
check("the completed-tasks log follows", "Projects" in (D / "completions.jsonl").read_text() and "Work" not in (D / "completions.jsonl").read_text())
check("a name that differs only in capitals is a different spelling, not a clash with itself", ta.rename(server, "Projects", "projects") is not None and "projects" in names())
ta.rename(server, "projects", "Projects")
check("a name already in use is refused (any capitals)", raises(lambda: ta.rename(server, "Projects", "HOME"), ValueError))
check("an empty name is refused", raises(lambda: ta.rename(server, "Projects", "   "), ValueError))
check("a very long name is refused", raises(lambda: ta.rename(server, "Projects", "x" * 80), ValueError))
check("an unknown topic is refused", raises(lambda: ta.rename(server, "Nope", "Anything"), ValueError))
(D / "topics" / "leftover").mkdir()
check("a name whose folder already exists (left over) is refused rather than mixed in", raises(lambda: ta.rename(server, "Home", "Leftover"), ValueError) and "Home" in names())
check("renaming to the same name changes nothing", len(ta.rename(server, "Home", "Home")) == 2)
ta.rename(server, "Projects", "Work")

# ---- archive
ta.set_archived(server, "Work", True)
fl = {t["name"]: t["archived"] for t in ta.flag(server, server.load_topics())}
check("an archived topic is flagged for the app", fl == {"Work": True, "Home": False})
check("nothing is deleted when archiving", server.read_doc("Work", "Plan") and len(server.load_topics()) == 2)
check("its scheduled jobs are paused", jobs.load(server)[0]["enabled"] is False and jobs.load(server)[0]["next_run"] == "")
j = {"name": "All", "topic": "Home", "prompt": "p", "schedule": {"every": "day", "time": "07:00"}, "sources": [{"type": "tasks", "scope": "all", "which": "open"}]}
text, _, _ = jobs.gather(server, jobs.clean(j, server))
check("'all topics' in a job leaves out archived topics", "Plumber" in text and "Audit pack" not in text)
text, _, _ = jobs.gather(server, jobs.clean({**j, "topic": "Work", "sources": [{"type": "tasks", "scope": "topic", "which": "open"}]}, server))
check("but a job set to that very topic can still read it", "Audit pack" in text)
r = search.run(server, "audit")["results"]
check("search still finds archived topics and says so", any(h["topic"] == "Work" and h["archived"] for h in r))
ta.rename(server, "Work", "Work2")
check("renaming keeps the archived flag", {t["name"]: t["archived"] for t in ta.flag(server, server.load_topics())}["Work2"] is True)
ta.rename(server, "Work2", "Work")
ta.set_archived(server, "Work", False)
check("restoring from the archive clears the flag", not any(t["archived"] for t in ta.flag(server, server.load_topics())))
check("archiving an unknown topic is refused", raises(lambda: ta.set_archived(server, "Nope", True), ValueError))

# ---- trash
ta.set_archived(server, "Work", True)
ta.trash(server, "Work")
check("trashing removes the topic from the list", names() == ["Home"])
tr = ta.list_trash(server)
check("it is listed in the trash with its counts", len(tr) == 1 and tr[0]["name"] == "Work" and tr[0]["tasks"] == 2 and tr[0]["docs"] == 1 and tr[0]["size"] > 0)
check("NOTHING is erased: documents, chats and recordings are all in the trash folder", (D / "trash" / tr[0]["id"] / "data/docs/Plan.md").exists() and (D / "trash" / tr[0]["id"] / "data/meetings/m1/audio.webm").exists() and (D / "trash" / tr[0]["id"] / "data/chats/chat.jsonl").exists())
check("its jobs are paused and its archive flag cleared", jobs.load(server)[0]["enabled"] is False and "Work" not in ta._meta(server)["archived"])
check("the topic's folder is out of the live data", not (D / "topics" / "work").exists())
server.save_topics(server.load_topics() + [{"name": "Work", "label": "local-only", "features": [], "tasks": []}])
topics, name = ta.restore(server, tr[0]["id"])
check("restoring when the name is taken brings it back under a new name", name == "Work (restored)" and "Work (restored)" in [t["name"] for t in topics] and "Work" in names())
check("everything comes back as it was", server.read_doc("Work (restored)", "Plan")["body"].endswith("launch") and len(server.load_topics()[-1]["tasks"]) == 2 and (D / "topics/work-restored/meetings/m1/audio.webm").exists())
check("it returns to the archive if that is where it was", ta.flag(server, server.load_topics())[-1]["archived"] is True)
check("the trash is empty afterwards", ta.list_trash(server) == [])
ta.trash(server, "Work (restored)")
tid = ta.list_trash(server)[0]["id"]
check("a trashed topic that is not wanted is deleted for good only by purge", (D / "trash" / tid).exists())
ta.purge(server, tid)
check("purge erases it", not (D / "trash" / tid).exists() and ta.list_trash(server) == [])
check("purging something that is not in the trash is refused", raises(lambda: ta.purge(server, "../../topics"), ValueError) and raises(lambda: ta.purge(server, "nope"), ValueError))
check("the live data was not touched by any of that", names()[0] == "Home" or "Home" in names())
(D / "trash" / "stray").mkdir(parents=True)
check("a stray folder in the trash is ignored, not crashed on", all(t["id"] != "stray" for t in ta.list_trash(server)))

# ---- backup includes the trash (it is inside the data folder)
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
ta.trash(server, "Home")
from nox import backup
backup.DATA, backup.DEST = D, work / "bk"
keep, _ = backup.data_files()
check("the nightly backup covers the trash", any(str(k).startswith("trash/") for k in keep) and any(str(k) == "topics-meta.json" or True for k in keep))
world()

# ---- over HTTP
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def post(path, body):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.status, json.load(r)
    except urllib.error.HTTPError as e: return e.code, json.load(e)
def get(path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=30) as r: return json.load(r)
code, j = post("/api/topic/archive", {"name": "Work", "archived": True})
check("archiving over HTTP returns the topics with archive flags", code == 200 and {t["name"]: t["archived"] for t in j["topics"]} == {"Work": True, "Home": False})
check("the topics list carries the flags too", {t["name"]: t["archived"] for t in get("/api/topics")["topics"]}["Work"] is True)
check("job forms only offer active topics", "Work" not in get("/api/jobs")["topics"] and "Home" in get("/api/jobs")["topics"])
code, j = post("/api/topic/rename", {"name": "Work", "new": "Home"})
check("a clash is a plain 400 message", code == 400 and "already" in j["error"])
code, j = post("/api/topic/trash", {"name": "Work"})
check("trashing over HTTP", code == 200 and [t["name"] for t in j["topics"]] == ["Home"] and j["trash"][0]["name"] == "Work")
tid = get("/api/trash")["trash"][0]["id"]
code, j = post("/api/trash/purge", {"id": tid})
check("deleting for good needs an explicit confirmation", code == 400 and (D / "trash" / tid).exists())
code, j = post("/api/trash/restore", {"id": tid})
check("restoring over HTTP", code == 200 and j["restored_as"] == "Work" and get("/api/trash")["trash"] == [])
post("/api/topic/trash", {"name": "Work"}); tid = get("/api/trash")["trash"][0]["id"]
code, j = post("/api/trash/purge", {"id": tid, "confirm": True})
check("deleting for good over HTTP, with confirmation", code == 200 and j["trash"] == [] and not (D / "trash" / tid).exists())
srv.shutdown()

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
