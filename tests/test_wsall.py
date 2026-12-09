"""Workspaces, step 12: the All view is read-only, tags rows with their workspace, and nothing in it reaches the cloud gate or a model."""
import http.client, json, os, sys, tempfile, threading
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-all-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsmigrate, wsstore, venting   # noqa: E402
from http.server import ThreadingHTTPServer      # noqa: E402
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
D = server.DATA
def task(t, due): return server.clean_task({"title": t, "status": "todo", "priority": "high", "due": due})
server.save_topics([{"name": "Alpha", "label": "cloud-allowed", "features": [], "tasks": [task("ALPHA-LATE", "2026-12-20"), server.clean_task({"title": "ALPHA-DONE", "status": "done"})]}])
server.write_doc("Alpha", "Report", "cloud-allowed", "x")
wsmigrate.migrate(D, server.load_topics); wsstore.create(D, "Side projects")
with workspace.using("side-projects"):
    server.save_topics([{"name": "Beta", "label": "local-only", "features": [], "tasks": [task("BETA-EARLY", "2026-12-10")]}])
    server.write_doc("Beta", "Notes", "local-only", "y")
venting._add(D, "user", "VENT-SECRET")
class Trap:
    called = []
    def __getattr__(self, n):
        def f(*a, **k): Trap.called.append(n); raise AssertionError("cloud touched")
        return f
server.cloud = Trap()
server.call_ollama = lambda *a, **k: (_ for _ in ()).throw(AssertionError("model called"))
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(method, path, body=None, ws=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {"Content-Type": "application/json"}
    if ws: h["X-Workspace"] = ws
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
    x = c.getresponse(); t = x.read()
    try: return x.status, json.loads(t)
    except ValueError: return x.status, None
st, j = req("GET", "/api/all")
check("works without naming a workspace", st == 200 and j["read_only"] is True)
check("rows from every workspace, each tagged, soonest due first", [(r["ws"], r["title"]) for r in j["tasks"]] == [("side-projects", "BETA-EARLY"), ("current-job", "ALPHA-LATE")])
check("finished tasks left out", all(r["title"] != "ALPHA-DONE" for r in j["tasks"]))
check("documents from both, tagged", {(d["ws"], d["name"]) for d in j["docs"]} == {("current-job", "Report"), ("side-projects", "Notes")})
check("workspace chips", [c["id"] for c in j["workspaces"]] == ["current-job", "side-projects"])
check("the venting chat is not in it", "VENT-SECRET" not in json.dumps(j))
check("no model was called and the cloud gate was never touched", Trap.called == [])
before = {str(p): p.read_bytes() for p in D.rglob("*") if p.is_file()}
req("GET", "/api/all")
check("reading changes no file", before == {str(p): p.read_bytes() for p in D.rglob("*") if p.is_file()})
check("it does not leave a workspace bound", req("GET", "/api/topics")[0] == 400)
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
