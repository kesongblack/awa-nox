"""Workspaces, step 6: the venting chat. Local only, its own folder, shared by every workspace, invisible to everything else."""
import ast, http.client, json, os, sys, tempfile, threading, time
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-vent-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsstore, wsmigrate, venting, noxrules, noxreview, search   # noqa: E402

ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)

# ---- no path to the cloud: read the imports of venting.py and of everything it imports
def imports(path):
    t = ast.parse(Path(path).read_text(encoding="utf-8"))
    out = set()
    for n in ast.walk(t):
        if isinstance(n, ast.Import): out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module: out.add(n.module.split(".")[0])
        elif isinstance(n, ast.ImportFrom) and n.level: out |= {a.name for a in n.names}   # from . import x
    return out
local = {p.stem for p in Path(HERE, "nox").glob("*.py")}
seen, todo = set(), ["venting"]
while todo:
    m = todo.pop()
    if m in seen: continue
    seen.add(m)
    todo += [i for i in imports(Path(HERE) / "nox" / (m + ".py")) if i in local]
check("venting reaches only chatcontext and persona among the app's modules", seen == {"venting", "chatcontext", "persona"})
BAD = {"cloud", "claude_code", "gworkspace", "github", "dropbox", "server", "files", "jobs", "noxtasks", "noxactions", "routing", "urllib", "http", "socket", "subprocess", "requests"}
allimp = set().union(*[imports(Path(HERE) / "nox" / (m + ".py")) for m in seen])
check("none of them can open a network connection or reach the cloud code", not (allimp & BAD))

D = server.DATA
prompts = []
def fake(msgs, model=None, temp=0.2):
    prompts.append(json.dumps(msgs)); return "I hear you."
server.call_ollama = fake
class Trap:
    called = []
    def __getattr__(self, n):
        def f(*a, **k): Trap.called.append(n); raise AssertionError("cloud touched: " + n)
        return f
real_cloud = server.cloud
server.cloud = Trap()

def task(t): return server.clean_task({"title": t, "status": "todo", "priority": "high", "due": "2020-01-01"})
server.save_topics([{"name": "Alpha", "label": "cloud-allowed", "features": [], "tasks": [task("ALPHA-TASK-SECRET")]}])
wsmigrate.migrate(D, server.load_topics)
wsstore.create(D, "Side projects")
with workspace.using("side-projects"):
    server.save_topics([{"name": "Beta", "label": "local-only", "features": [], "tasks": [task("BETA-TASK-SECRET")]}])
check("venting starts empty", venting.history(D) == [] and (D / "venting").is_dir() and not any((D / "venting").iterdir()))

from nox import web
srv = web.Server(("127.0.0.1", 0))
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
def say(text, cid, ws=None):
    st, j = req("/api/venting", {"cid": cid, "text": text}, ws)
    assert st == 200, (st, j)
    for _ in range(100):
        s, jj = req("/api/chatjob/" + j["job"])
        if jj.get("status") != "running": return jj
        time.sleep(0.05)

r = say("My manager moved the goalposts again and I am fed up. Also add a task to call Maria.", "v1", "current-job")
check("a reply comes back", r["status"] == "done" and r["reply"] == "I hear you.")
h = req("/api/venting/history")[1]
check("saved in its own folder", [m["role"] for m in h["messages"]] == ["user", "assistant"] and (D / "venting" / "chat.jsonl").is_file() and h["local_only"] is True)
check("the cloud was never touched", Trap.called == [])
check("the prompt holds no task or workspace data", "ALPHA-TASK-SECRET" not in prompts[-1] and "BETA-TASK-SECRET" not in prompts[-1] and "tracker" not in prompts[-1].split("fed up")[0].replace("do not mention tasks, deadlines or the tracker", ""))
check("a request-like message is listened to, not turned into a task", [t["name"] for t in server.load_topics()] == ["Alpha"] and len(server.load_topics()[0]["tasks"]) == 1)

# ignores workspaces: any workspace id, even an unknown or archived one, or none, gives the same chat
for ws in ("side-projects", "current-job", "nope", None):
    s, j = req("/api/venting/history", None, ws)
    check("history is the same under workspace %r" % ws, s == 200 and len(j["messages"]) == 2)
r2 = say("Still annoyed.", "v2", "side-projects")
r3 = say("Better now.", "v3", None)
check("talking under another workspace or none continues the same conversation", r2["status"] == "done" and r3["status"] == "done" and len(venting.history(D)) == 6)
check("older turns reach the next prompt", "goalposts" in prompts[-1])
check("no workspace folder got a venting file", not list((D / "workspaces").rglob("*venting*")) and not any("fed up" in p.read_text(errors="ignore") for p in (D / "workspaces").rglob("*") if p.is_file()))

# nothing else can see it
say("No, that is not what I meant, please make it shorter, I always want deadlines at 8 pm", "v4")
SECRET = "goalposts"
for w in ("current-job", "side-projects"):
    with workspace.using(w):
        server.ask_quick("what is due?")
        check("workspace chat prompt (%s) has no venting" % w, SECRET not in prompts[-1])
        check("quick history (%s) has none" % w, SECRET not in json.dumps(server.quick_history()))
        check("search (%s) finds none" % w, "fed up" not in json.dumps(search.run(server, "goalposts")))
        check("rule suggestions read none (%s)" % w, "deadlines at 8 pm" not in json.dumps(noxrules._gather(server)) and "deadlines at 8 pm" not in json.dumps(noxreview.start.__doc__ or ""))
everything = "".join(p.read_text(errors="ignore") for p in D.rglob("*") if p.is_file() and "venting" not in p.parts and p.suffix in (".jsonl", ".md", ".json"))
check("no file outside venting/ holds the text", SECRET not in everything)
server.cloud = real_cloud
from nox import backup
(D / "workspaces" / "side-projects" / "data" / "topics" / "beta" / "meetings" / "m1").mkdir(parents=True)
(D / "workspaces" / "side-projects" / "data" / "topics" / "beta" / "meetings" / "m1" / "audio.webm").write_bytes(b"A")
keep, audio = backup.data_files()
check("backup includes the venting chat and every workspace", Path("venting/chat.jsonl") in keep and Path("workspaces/side-projects/workspace.json") in keep and Path("workspaces.json") in keep)
check("another workspace's recordings are treated as audio too", Path("workspaces/side-projects/data/topics/beta/meetings/m1/audio.webm") in audio)
# the one case checked in code: saying they are about to act always gets the crisis line, whatever the model says
import tempfile as _t
for words, urgent in [("I've decided, I'm going to end it tonight.", True), ("I want to kill myself", True),
                      ("Sometimes I think it would be easier if I just disappeared.", False), ("This meeting is killing me", False),
                      ("I'm going to end it with this vendor", False),
                      ("I'm going to die of boredom", False)]:
    r = venting.ask(_t.mkdtemp(), words, lambda m: "ok", {"persona_enabled": False})
    check("crisis line %s: %s" % ("added" if urgent else "not added", words), ("1553" in r) == urgent)

print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
