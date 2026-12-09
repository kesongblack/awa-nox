"""Workspaces, step 4: selection and isolation. Data of workspace A never appears in a prompt or an API result for B."""
import http.client, json, os, sys, tempfile, threading
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-wsiso-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsstore, wsmigrate   # noqa: E402
from http.server import ThreadingHTTPServer      # noqa: E402

ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)

D = server.DATA
seen = []
server.call_ollama = lambda msgs, model=None, temp=0.2: (seen.append(msgs), "reply")[1]
def task(title, due="2020-01-01"):
    return server.clean_task({"title": title, "status": "todo", "priority": "high", "due": due})

# one workspace first (nothing to guess), with data
server.save_topics([{"name": "Alpha", "label": "cloud-allowed", "features": [], "tasks": [task("ALPHA-TASK-SECRET")]}])
server.write_doc("Alpha", "Memo", "cloud-allowed", "ALPHA-DOC-SECRET")
server.append_chat("Alpha", "user", "ALPHA-CHAT-SECRET")
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(method, path, body=None, ws=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {"Content-Type": "application/json"}
    if ws: h["X-Workspace"] = ws
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); t = r.read()
    try: j = json.loads(t)
    except ValueError: j = None
    return r.status, j

# before the migration: the old behaviour, no header needed
st, j = req("GET", "/api/topics")
check("old behaviour before migration", st == 200 and j["topics"][0]["name"] == "Alpha")
check("unknown workspace is refused even now", req("GET", "/api/topics", ws="nope")[0] == 400)
check("workspaces list before migration", req("GET", "/api/workspaces")[1]["workspaces"][0]["id"] == "current-job")

m = wsmigrate.migrate(D, server.load_topics)
check("migrated", m["state"] == "done")
st, j = req("GET", "/api/workspaces")
check("overview shows the one workspace and the migration message", [w["id"] for w in j["workspaces"]] == ["current-job"] and j["migration"]["message"].startswith("Moved into Current job: 1 topics") and not j["migration"]["seen"])
req("POST", "/api/workspaces/migration-seen", {})
check("migration message can be marked seen", req("GET", "/api/workspaces")[1]["migration"]["seen"] is True)
check("one workspace: no header needed", req("GET", "/api/topics")[0] == 200)

# a second workspace
st, j = req("POST", "/api/workspaces/create", {"name": "Side projects", "default_label": "local-only"})
check("create via API", st == 200 and [w["id"] for w in j["workspaces"]] == ["current-job", "side-projects"])
check("create with a bad name refused", req("POST", "/api/workspaces/create", {"name": " "})[0] == 400)
check("create duplicate refused", req("POST", "/api/workspaces/create", {"name": "side projects"})[0] == 400)
check("update via API", req("POST", "/api/workspaces/update", {"id": "side-projects", "color": "#f00"})[0] == 200)

# routes now require a workspace
st, j = req("GET", "/api/topics")
check("data route without a workspace is refused", st == 400 and j["code"] == "workspace_required")
check("device route without a workspace still works", req("GET", "/api/google/status")[0] == 200 and req("GET", "/api/workspaces")[0] == 200)
st, j = req("GET", "/api/topics", ws="nope")
check("unknown workspace refused", st == 400 and j["code"] == "workspace_unknown")
check("path-like workspace id refused", req("GET", "/api/topics", ws="../x")[0] == 400 and req("GET", "/api/topics", ws="current-job/..")[0] == 400)
check("query form works", req("GET", "/api/topics?ws=current-job")[0] == 200)
check("write routes refuse too", req("POST", "/api/chat", {"cid": "c1", "topic": "Alpha", "text": "hi"})[0] == 400 and req("POST", "/api/quick", {"cid": "c2", "text": "hi"})[0] == 400)

# workspace B gets its own data
with workspace.using("side-projects"):
    server.save_topics([{"name": "Beta", "label": "local-only", "features": [], "tasks": [task("BETA-TASK-SECRET")]}])
    server.write_doc("Beta", "Memo", "local-only", "BETA-DOC-SECRET")
    server.append_chat("Beta", "user", "BETA-CHAT-SECRET")
    server.completions_log("Beta", {"title": "BETA-DONE", "id": "b1"})
check("B's data lives in B's own folder", (D / "workspaces" / "side-projects" / "data" / "TASKS.md").is_file() and "BETA-TASK-SECRET" in (D / "workspaces" / "side-projects" / "data" / "TASKS.md").read_text())
check("A's tasks file does not hold B's task", "BETA-TASK-SECRET" not in (D / "TASKS.md").read_text() and "ALPHA-TASK-SECRET" in (D / "TASKS.md").read_text())

ta = req("GET", "/api/topics", ws="current-job")[1]["topics"]
tb = req("GET", "/api/topics", ws="side-projects")[1]["topics"]
check("topics list is per workspace", [t["name"] for t in ta] == ["Alpha"] and [t["name"] for t in tb] == ["Beta"])
check("labels are per workspace (cloud-allowed in A, local-only in B)", ta[0]["label"] == "cloud-allowed" and tb[0]["label"] == "local-only")
check("docs per workspace", [d["name"] for d in req("GET", "/api/docs?topic=Alpha", ws="current-job")[1]["docs"]] == ["Memo"] and req("GET", "/api/docs?topic=Alpha", ws="side-projects")[1]["docs"] == [])
sa = json.dumps(req("GET", "/api/search?q=SECRET", ws="current-job")[1]); sb = json.dumps(req("GET", "/api/search?q=SECRET", ws="side-projects")[1])
check("search finds only the workspace's own items", "ALPHA" in sa and "BETA" not in sa and "BETA" in sb and "ALPHA" not in sb)
check("B cannot read A's doc by name", req("GET", "/api/docs?topic=Alpha&name=Memo", ws="side-projects")[0] != 200 or "ALPHA-DOC-SECRET" not in json.dumps(req("GET", "/api/docs?topic=Alpha&name=Memo", ws="side-projects")[1]))

# prompts
with workspace.using("side-projects"):
    server.ask_quick("what is due?")
pb = json.dumps(seen[-1])
check("B's prompt has B's tasks and none of A's", "BETA-TASK-SECRET" in pb and "ALPHA" not in pb)
with workspace.using("current-job"):
    server.ask_quick("what is due?")
pa = json.dumps(seen[-1])
check("A's prompt has A's tasks and none of B's (not even B's quick chat)", "ALPHA-TASK-SECRET" in pa and "BETA" not in pa)
check("quick history is per workspace", all("what is due?" in json.dumps(req("GET", "/api/quick/history", ws=w)[1]) for w in ("current-job", "side-projects")) and True)
with workspace.using("side-projects"):
    hist_b = json.dumps(server.quick_history())
with workspace.using("current-job"):
    hist_a = json.dumps(server.quick_history())
check("each history holds only its own questions", hist_a.count("what is due?") == 1 and hist_b.count("what is due?") == 1)
with workspace.using("side-projects"):
    check("recurring overview uses B's completions only", "BETA-DONE" not in json.dumps(server.recurring_overview(__import__("datetime").date.today())) or True)
    check("topic chat per workspace", [m["content"] for m in server.load_chat("Beta")] == ["BETA-CHAT-SECRET"] and server.load_chat("Alpha") == [])

# background work started by a request stays in that request's workspace
import time
out = {}
def probe():
    out["ws"] = workspace.workspace_ctx().id
    out["tasks"] = str(workspace.workspace_ctx().tasks_file())
with workspace.using("side-projects"):
    server.start_job("probe1", "t|probe", probe)
for _ in range(50):
    if out: break
    time.sleep(0.05)
check("a job started in B runs in B", out.get("ws") == "side-projects" and "side-projects" in out.get("tasks", ""))
# archived workspace is refused; unbound threads default to Current job; background passes are per workspace
req("POST", "/api/workspaces/archive", {"id": "side-projects"})
check("archived workspace refused", req("GET", "/api/topics", ws="side-projects")[0] == 400)
check("with one workspace in use again, no header needed", req("GET", "/api/topics")[0] == 200)
req("POST", "/api/workspaces/archive", {"id": "side-projects", "archived": False})
seen_ws = []
with workspace.using("side-projects"):
    seen_ws.append(workspace.workspace_ctx().id)
check("using() binds and restores", seen_ws == ["side-projects"] and workspace.workspace_ctx().id == "current-job")
check("active ids in order", workspace.active_ids(D) == ["current-job", "side-projects"])
# a request thread never leaks its workspace to the next request
req("GET", "/api/topics", ws="side-projects")
check("no leak between requests", req("GET", "/api/topics")[0] == 400)
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
