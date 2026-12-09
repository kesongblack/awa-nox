"""A workspace created while the app is running gets its Teach Nox store at once (found in the two-workspace trial), and Everywhere rules reach it."""
import http.client, json, os, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
work = Path(tempfile.mkdtemp(prefix="awa-nt-"))
os.environ["AWA_DATA"] = str(work / "data"); os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, teach, wsmigrate   # noqa: E402
from http.server import ThreadingHTTPServer   # noqa: E402
ok = bad = 0
def check(n, c):
    global ok, bad
    if c: ok += 1
    else: bad += 1; print("FAIL:", n)
server.save_topics([]); m = wsmigrate.migrate(server.DATA, server.load_topics); teach.migrate_workspace(server.DATA, "current-job", server.DATA, expect=m["counts"])
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(path, body=None, ws=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30); h = {"Content-Type": "application/json"}
    if ws: h["X-Workspace"] = ws
    c.request("POST" if body is not None else "GET", path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); return r.status, json.loads(r.read())
check("create a second workspace", req("/api/workspaces/create", {"name": "Side projects"})[0] == 200)
check("its Teach Nox store exists straight away", teach.stores(server.DATA, "side-projects") is not None)
st, j = req("/api/teach/everywhere-add", {"kind": "instruction", "text": "Keep answers short"}, ws="side-projects")
check("an Everywhere rule can be added from it", st == 200)
st, j = req("/api/teach", ws="current-job")
check("and shows in the other workspace", st == 200 and any(e["text"] == "Keep answers short" for e in j["everywhere"]))
check("rules for the new workspace work", req("/api/teach/test", {"text": "hello"}, ws="side-projects")[0] == 200)
print("%d passed, %d failed" % (ok, bad)); sys.exit(1 if bad else 0)
