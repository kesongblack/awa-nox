"""Tests for the task list model: archiving, dependencies, ordering. Run: python3 test_tasks.py"""
import json, os, shutil, sys, tempfile, threading, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-taskstest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, jobs, search   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

D = server.DATA
D.mkdir(parents=True, exist_ok=True)

# ---- the file format stays compatible
OLD = """# Tasks

## Work
label: local-only | features:

| Sub-task | Kind | Status | Priority | Estimate | Due | Repeat | Label | Doc | Notes | ID |
|---|---|---|---|---|---|---|---|---|---|---|
| Old task | dev | todo | high |  | 2026-12-01 |  |  |  |  | abc123 |
"""
(D / "TASKS.md").write_text(OLD, encoding="utf-8")
t = server.load_topics()[0]["tasks"][0]
check("a TASKS.md from before archiving and dependencies still loads", t["title"] == "Old task" and t["id"] == "abc123" and t["archived"] == "" and t["depends"] == "")
server.save_topics(server.load_topics())
check("saving it adds the new columns without losing anything", "| Depends | Archived |" in (D / "TASKS.md").read_text() and server.load_topics()[0]["tasks"][0]["due"] == "2026-12-01")

# ---- cleaning
c = server.clean_task({"title": "x", "archived": "true", "depends": "abc123, def456  abc123 ; nonsense, 12"})
check("'archived' is stored as 1 or nothing", c["archived"] == "1" and server.clean_task({"title": "x", "archived": "no"})["archived"] == "" and server.clean_task({"title": "x"})["archived"] == "")
check("dependencies keep only well-formed ids, once each", c["depends"] == "abc123,def456")

# ---- archiving
server.save_topics([{"name": "Work", "label": "local-only", "features": [], "tasks": [
    server.clean_task({"title": "Live task", "status": "todo", "id": "a1a1a1", "due": "2026-12-04"}),
    server.clean_task({"title": "Archived task with secretword", "status": "todo", "id": "b2b2b2", "archived": "1", "notes": "secretword"}),
    server.clean_task({"title": "Archived but also searchable", "status": "done", "id": "c3c3c3", "archived": "1"})]}])
j = {"name": "J", "topic": "Work", "prompt": "p", "schedule": {"every": "day", "time": "07:00"}, "sources": [{"type": "tasks", "scope": "topic", "which": "all"}]}
text, _, _ = jobs.gather(server, jobs.clean(j, server))
check("scheduled reports leave out archived sub-tasks, even when asked for 'all'", "Live task" in text and "Archived task" not in text)
r = search.run(server, "secretword")["results"]
check("search still finds an archived sub-task and says so", any(h["kind"] == "task" and h["title"].endswith("(archived)") for h in r))
sysmsgs = []
server.call_ollama = lambda msgs, model, temperature=0.2: (sysmsgs.append(msgs[0]["content"]), "ok")[1]
server.ask_hermes("Work", "hello", "qwen3-4b-instruct", None)
check("the assistant's list of current sub-tasks leaves out archived ones", "Live task" in sysmsgs[-1] and "Archived task" not in sysmsgs[-1])

# ---- prerequisites
from nox import taskrules as tr
def world():
    server.save_topics([{"name": "P", "label": "local-only", "features": [], "tasks": [
        server.clean_task({"title": "Design", "id": "d00001", "status": "todo"}),
        server.clean_task({"title": "Build", "id": "b00002", "status": "todo", "depends": "d00001"}),
        server.clean_task({"title": "Ship", "id": "c00003", "status": "todo", "depends": "b00002"}),
        server.clean_task({"title": "Party", "id": "a00004", "status": "todo"})]}])
    return server.load_topics()[0]
tp = world()
T = lambda i: next(t for t in tp["tasks"] if t["id"] == i)
upd = lambda i, **kw: tr.check_update(tp, T(i), server.clean_task({**T(i), **kw}))
def rule_err(fn):
    try: fn(); return None
    except tr.TaskRuleError as e: return str(e)
check("an unfinished prerequisite blocks starting a sub-task", "can't be started yet" in (rule_err(lambda: upd("b00002", status="doing")) or "") and "“Design”" in (rule_err(lambda: upd("b00002", status="doing")) or ""))
check("and blocks completing it", "can't be completed yet" in (rule_err(lambda: upd("b00002", status="done")) or ""))
check("every unfinished prerequisite is named", "“Design”" in (rule_err(lambda: tr.check_update(tp, T("c00003"), server.clean_task({**T("c00003"), "depends": "b00002,d00001", "status": "doing"}))) or "") and "“Build”" in (rule_err(lambda: tr.check_update(tp, T("c00003"), server.clean_task({**T("c00003"), "depends": "b00002,d00001", "status": "doing"}))) or ""))
check("todo and waiting are always allowed", rule_err(lambda: upd("b00002", status="waiting")) is None and rule_err(lambda: upd("b00002", title="Build it")) is None)
check("a sub-task without prerequisites is never blocked", rule_err(lambda: upd("a00004", status="done")) is None)
T("d00001")["status"] = "done"
check("once the prerequisite is done, the next can start and finish", rule_err(lambda: upd("b00002", status="doing")) is None and rule_err(lambda: upd("b00002", status="done")) is None)
check("but the one after it still waits", "“Build”" in (rule_err(lambda: upd("c00003", status="doing")) or ""))
T("d00001")["status"] = "todo"; T("d00001")["archived"] = "1"
check("an archived prerequisite no longer blocks", rule_err(lambda: upd("b00002", status="doing")) is None)
T("d00001")["archived"] = ""
check("a sub-task can't wait on itself", "itself" in (rule_err(lambda: upd("a00004", depends="a00004")) or ""))
check("a direct loop is refused and shows the chain", "loop" in (rule_err(lambda: upd("d00001", depends="b00002")) or "") and "“Design”" in (rule_err(lambda: upd("d00001", depends="b00002")) or ""))
check("a longer loop (A needs C, C needs B, B needs A) is refused", "loop" in (rule_err(lambda: upd("d00001", depends="c00003")) or ""))
check("a diamond of prerequisites is fine (no false loop)", rule_err(lambda: upd("a00004", depends="b00002,c00003,d00001")) is None)
upd("a00004", depends="d00001,zzzzzz")
check("a prerequisite that no longer exists falls away quietly", tr.check_update(tp, T("a00004"), server.clean_task({**T("a00004"), "depends": "d00001,e99999"}))["depends"] == "d00001")
T("b00002")["status"] = "doing"
check("a sub-task already in progress can't gain an unfinished prerequisite", "already in progress" in (rule_err(lambda: tr.check_update(tp, T("b00002"), server.clean_task({**T("b00002"), "depends": "d00001,a00004"}))) or ""))
check("a new sub-task created already 'done' with an unfinished prerequisite is refused", "can't be completed" in (rule_err(lambda: tr.check_update(tp, None, server.clean_task({"title": "New", "status": "done", "depends": "d00001"}))) or ""))
tp = world()
check("blockers() lists what is unfinished", [b["title"] for b in tr.blockers(tp, T("c00003"))] == ["Build"] and tr.blockers(tp, T("a00004")) == [])
check("dependents() lists who waits on a task", [t["title"] for t in tr.dependents(tp, "b00002")] == ["Ship"])
tr.forget(tp, "b00002")
check("deleting a prerequisite releases whoever waited on it", T("c00003")["depends"] == "")

# ---- manual order
tp = world()
ids = lambda: [t["id"] for t in tp["tasks"]]
tr.move(tp, "a00004", "d00001")
check("a sub-task can be moved to just before another", ids() == ["a00004", "d00001", "b00002", "c00003"])
tr.move(tp, "a00004", "")
check("or to the end", ids() == ["d00001", "b00002", "c00003", "a00004"])
tr.move(tp, "c00003", "b00002")
check("moving up one place", ids() == ["d00001", "c00003", "b00002", "a00004"])
tr.move(tp, "d00001", "d00001")
check("moving something before itself changes nothing", ids() == ["d00001", "c00003", "b00002", "a00004"])
check("moving a missing sub-task, or before a missing one, is refused", "isn't there" in (rule_err(lambda: tr.move(tp, "nope", "")) or "") and "isn't there" in (rule_err(lambda: tr.move(tp, "d00001", "nope")) or "") and ids()[0] == "d00001")
server.save_topics([{**tp}]); check("the order is what is saved in TASKS.md", [t["id"] for t in server.load_topics()[0]["tasks"]] == ids())

# ---- over HTTP
server.save_topics([{"name": "Work", "label": "local-only", "features": [], "tasks": [
    server.clean_task({"title": "Live task", "status": "todo", "id": "a1a1a1", "due": "2026-12-04"}),
    server.clean_task({"title": "Archived task with secretword", "status": "todo", "id": "b2b2b2", "archived": "1", "notes": "secretword"}),
    server.clean_task({"title": "Archived but also searchable", "status": "done", "id": "c3c3c3", "archived": "1"})]}])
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
code, jj = post("/api/task", {"topic": "Work", "task": {**server.load_topics()[0]["tasks"][0], "archived": "1"}})
tk = {x["id"]: x for x in jj["topics"][0]["tasks"]}
check("archiving a sub-task over HTTP keeps it and flags it", code == 200 and tk["a1a1a1"]["archived"] == "1" and len(tk) == 3)
code, jj = post("/api/task", {"topic": "Work", "task": {**tk["a1a1a1"], "archived": ""}})
check("restoring it clears the flag", {x["id"]: x for x in jj["topics"][0]["tasks"]}["a1a1a1"]["archived"] == "")
code, jj = post("/api/task", {"topic": "Work", "task": {**tk["a1a1a1"], "status": "doing"}})
check("changing only the status (the quick status control) keeps everything else", {x["id"]: x for x in jj["topics"][0]["tasks"]}["a1a1a1"]["status"] == "doing" and {x["id"]: x for x in jj["topics"][0]["tasks"]}["a1a1a1"]["due"] == "2026-12-04")
world()
code, jj = post("/api/task", {"topic": "P", "task": {**server.load_topics()[0]["tasks"][1], "status": "doing"}})
check("starting a blocked sub-task over HTTP is a plain 400 and changes nothing", code == 400 and "can't be started yet" in jj["error"] and server.load_topics()[0]["tasks"][1]["status"] == "todo")
code, jj = post("/api/task", {"topic": "P", "task": {**server.load_topics()[0]["tasks"][0], "depends": "c00003"}})
check("a loop over HTTP is a plain 400", code == 400 and "loop" in jj["error"])
code, jj = post("/api/task", {"topic": "P", "task": {**server.load_topics()[0]["tasks"][0], "status": "done"}})
code2, jj2 = post("/api/task", {"topic": "P", "task": {**server.load_topics()[0]["tasks"][1], "status": "doing"}})
check("finishing the prerequisite over HTTP then lets the next start", code == 200 and code2 == 200)
code, jj = post("/api/task/move", {"topic": "P", "id": "a00004", "before": "d00001"})
check("moving over HTTP", code == 200 and [t["id"] for t in jj["topics"][0]["tasks"]][0] == "a00004")
code, jj = post("/api/task/move", {"topic": "P", "id": "nope", "before": ""})
check("moving something that isn't there is a 400", code == 400)
tkP = {t["id"]: t for t in server.load_topics()[0]["tasks"]}
code, jj = post("/api/task/delete", {"topic": "P", "id": "b00002"})
check("deleting something unfinished work waits on is refused, with the reason", code == 400 and "waiting on it" in jj["error"] and "b00002" in {t["id"] for t in server.load_topics()[0]["tasks"]})
code, jj = post("/api/task", {"topic": "P", "task": {**tkP["b00002"], "archived": "1"}})
check("archiving it is refused too", code == 400 and "can't be archived" in jj["error"] and not {t["id"]: t for t in server.load_topics()[0]["tasks"]}["b00002"]["archived"])
code, jj = post("/api/task", {"topic": "P", "task": {**tkP["b00002"], "status": "done"}})
code, jj = post("/api/task/delete", {"topic": "P", "id": "b00002"})
check("once the prerequisite itself is done, deleting it works and releases the link", code == 200 and next(t for t in jj["topics"][0]["tasks"] if t["id"] == "c00003")["depends"] == "")
c = server.clean_task({"title": "x", "group": "  Phase | 1\n two  "})
check("group label is tidied (no table-breaking characters)", c["group"] == "Phase 1 two" and server.clean_task({"title": "x"})["group"] == "")
check("a long group label is cut", len(server.clean_task({"title": "x", "group": "g" * 99})["group"]) == 40)
check("group survives save and load", server.parse_tasks(server.render_tasks([{"name": "T", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "a", "group": "Phase 1"})]}]))[0]["tasks"][0]["group"] == "Phase 1")
srv.shutdown()

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
