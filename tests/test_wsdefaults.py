"""Workspaces, step 5: per-workspace defaults. The default label is for NEW topics and documents only; it never loosens an existing label."""
import http.client, json, os, sys, tempfile, threading
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-wsdef-"))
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
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(path, body=None, ws=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {"Content-Type": "application/json"}
    if ws: h["X-Workspace"] = ws
    c.request("POST" if body is not None else "GET", path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); t = r.read()
    try: return r.status, json.loads(t)
    except ValueError: return r.status, None

check("before migration: new topics are local-only", (req("/api/topic", {"name": "Old"}, None)[0] == 200) and server.load_topics()[0]["label"] == "local-only")
wsmigrate.migrate(D, server.load_topics)
wsstore.create(D, "Side projects", default_label="cloud-allowed")
req("/api/topic", {"name": "InJob"}, "current-job")
req("/api/topic", {"name": "InSide"}, "side-projects")
lab = lambda ws: {t["name"]: t["label"] for t in req("/api/topics", None, ws)[1]["topics"]}
check("Current job default is local-only", lab("current-job")["InJob"] == "local-only")
check("Side projects default is cloud-allowed (only for its new topics)", lab("side-projects") == {"InSide": "cloud-allowed"})
check("existing topic stays local-only", lab("current-job")["Old"] == "local-only")

# changing the default does not touch existing items
wsstore.update(D, "current-job", default_label="cloud-allowed")
check("existing local-only topics stay local-only after the default is loosened", lab("current-job")["Old"] == "local-only" and lab("current-job")["InJob"] == "local-only")
req("/api/topic", {"name": "NewOne"}, "current-job")
check("a topic made after the change gets the new default", lab("current-job")["NewOne"] == "cloud-allowed")
wsstore.update(D, "current-job", default_label="local-only")
check("tightening affects only new topics too", lab("current-job")["NewOne"] == "cloud-allowed")

# documents
req("/api/doc/save", {"topic": "Old", "name": "Plan", "label": "local-only", "body": "secret"}, "current-job")
wsstore.update(D, "current-job", default_label="cloud-allowed")
req("/api/doc/save", {"topic": "Old", "name": "Plan", "body": "edited without a label"}, "current-job")
with workspace.using("current-job"):
    check("an existing doc saved without a label keeps local-only", server.read_doc("Old", "Plan")["label"] == "local-only" and "edited" in server.read_doc("Old", "Plan")["body"])
req("/api/doc/save", {"topic": "Old", "name": "Fresh", "body": "new"}, "current-job")
with workspace.using("current-job"):
    check("a NEW doc saved without a label gets the workspace default", server.read_doc("Old", "Fresh")["label"] == "cloud-allowed")
req("/api/doc/save", {"topic": "Old", "name": "Explicit", "label": "local-only", "body": "x"}, "current-job")
with workspace.using("current-job"):
    check("an explicit label always wins", server.read_doc("Old", "Explicit")["label"] == "local-only")
    check("automatic documents (transcripts) stay local-only whatever the default", "write_doc(topic, name, \"local-only\"" in open(os.path.join(HERE, "nox", "server.py"), encoding="utf-8").read())
wsstore.update(D, "current-job", default_label="local-only")

# summaries and templates are per workspace
with workspace.using("current-job"):
    a_q = workspace.workspace_ctx().quick_dir()
    a_t = workspace.workspace_ctx().templates_dir()
with workspace.using("side-projects"):
    b_q = workspace.workspace_ctx().quick_dir()
    b_t = workspace.workspace_ctx().templates_dir()
check("quick chat (and its summary.json) live in different folders", a_q != b_q and "side-projects" in str(b_q))
check("each workspace has its own template folder", a_t == D / "workspaces" / "current-job" / "templates" and b_t == D / "workspaces" / "side-projects" / "templates")
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
