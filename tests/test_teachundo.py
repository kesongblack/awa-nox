"""Workspaces, step 10: undo (and undo of undo), 90-day restore, unused flags from match_count, Remember this."""
import http.client, json, os, sys, tempfile, threading
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-tu-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsmigrate, teach, routing, noxrules   # noqa: E402
from http.server import ThreadingHTTPServer      # noqa: E402
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
def raises(f):
    try: f()
    except teach.TeachError: return True
    return False
D = server.DATA; me = sys.modules["nox.server"]
server.save_topics([{"name": "Home", "label": "local-only", "features": [], "tasks": []}])
m = wsmigrate.migrate(D, server.load_topics); teach.migrate_workspace(D, "current-job", D, expect=m["counts"])
ws = teach.Store(*teach.ws_paths(D, "current-job"), "current-job")
S = {"workspace": "current-job"}

# ---- undo
e = ws.add({"kind": "instruction", "text": "Keep it short", "scope": S}, now="2026-12-01T10:00:00")
ws.update(e["id"], {"text": "Keep it very short"}, now="2026-12-01T10:01:00")
ws.update(e["id"], {"enabled": False}, now="2026-12-01T10:02:00")
h = ws.history_list()
check("history newest first with line numbers", [x["action"] for x in h[:3]] == ["disable", "edit", "create"] and h[0]["n"] == 2)
ws.undo(2, now="2026-12-01T10:03:00")
cur = next(x for x in ws.entries() if x["id"] == e["id"])
check("undo a disable", cur["enabled"] is True and cur["text"] == "Keep it very short")
ws.undo(1, now="2026-12-01T10:04:00")
check("undo an edit", next(x for x in ws.entries() if x["id"] == e["id"])["text"] == "Keep it short")
last = ws.read_history()[-1]
check("an undo is a log line", last["action"] == "undo" and last["before"]["text"] == "Keep it very short")
ws.undo(len(ws.read_history()) - 1, now="2026-12-01T10:05:00")
check("undo of the undo brings the edit back", next(x for x in ws.entries() if x["id"] == e["id"])["text"] == "Keep it very short")
n0 = len(ws.read_history()); before = ws.history.read_text()
ws.undo(0, now="2026-12-01T10:06:00")
check("undo of a create removes the entry", not any(x["id"] == e["id"] for x in ws.entries()))
check("the log only grows", ws.history.read_text().startswith(before) and len(ws.read_history()) == n0 + 1)
ws.undo(len(ws.read_history()) - 1, now="2026-12-01T10:07:00")
check("and that can be undone too", any(x["id"] == e["id"] for x in ws.entries()))
d = ws.add({"kind": "instruction", "text": "Delete me then restore", "scope": S}, now="2026-12-01T11:00:00")
ws.remove(d["id"], now="2026-12-01T11:01:00")
dn = len(ws.read_history()) - 1
ws.undo(dn, now="2026-12-20T11:01:00")      # 19 days later
check("a deleted entry is restored within 90 days", any(x["id"] == d["id"] and x["text"] == "Delete me then restore" for x in ws.entries()))
ws.remove(d["id"], now="2026-12-02T11:01:00"); dn = len(ws.read_history()) - 1
check("not after 90 days", raises(lambda: ws.undo(dn, now="2027-03-05T11:01:00")) and not any(x["id"] == d["id"] for x in ws.entries()))
check("exactly inside the window still works", (ws.undo(dn, now="2027-03-01T11:01:00"), any(x["id"] == d["id"] for x in ws.entries()))[1])
check("bad line numbers", raises(lambda: ws.undo(9999)) and raises(lambda: ws.undo(-1)))
check("undoing a create twice is refused", raises(lambda: (ws.undo(0), ws.undo(0))))

# ---- unused flags
a = ws.add({"kind": "instruction", "text": "Never matched rule", "scope": S}, now="2026-10-01T09:00:00")
b = ws.add({"kind": "instruction", "text": "Matched long ago", "scope": S}, now="2026-09-01T09:00:00"); ws.touch([b["id"]], now="2026-09-20T09:00:00")
c = ws.add({"kind": "instruction", "text": "Matched recently", "scope": S}, now="2026-09-01T09:00:00"); ws.touch([c["id"]], now="2026-12-05T09:00:00")
f = ws.add({"kind": "instruction", "text": "Brand new rule", "scope": S}, now="2026-12-01T09:00:00")
off = ws.add({"kind": "instruction", "text": "Switched off rule", "scope": S, "enabled": False}, now="2026-09-01T09:00:00")
u = teach.unused_ids(ws.entries(), now="2026-12-09T09:00:00")
check("never matched in 30 days: flagged", a["id"] in u)
check("last matched over 60 days ago: flagged", b["id"] in u)
check("recent match, new rule and switched-off rule: not flagged", c["id"] not in u and f["id"] not in u and off["id"] not in u)
check("flags never change the entry", next(x for x in ws.entries() if x["id"] == a["id"])["enabled"] is True)

# ---- counting is real use only
r = ws.add({"kind": "route_phrase", "route": "task", "phrase": "jot it down", "scope": S})
g = lambda: next(x for x in ws.entries() if x["id"] == r["id"])["match_count"]
routing.explain("jot it down please")
check("the Test box does not count", g() == 0)
routing.decide("task", "jot it down please")
check("a real routing decision counts", g() == 1)
cr = ws.add({"kind": "instruction", "text": "Counting rule zebra", "scope": S})
noxrules.relevant(me, "zebra please", "", None)
check("a rule used in a prompt counts", next(x for x in ws.entries() if x["id"] == cr["id"])["match_count"] >= 1)

# ---- API: history, undo, Remember this
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request("POST" if body is not None else "GET", path, body=json.dumps(body) if body is not None else None, headers={"Content-Type": "application/json"})
    x = c.getresponse(); return x.status, json.loads(x.read())
seen = []
server.call_ollama = lambda msgs, model=None, temp=0.2: (seen.append(msgs), '{"kind": "instruction", "text": "Minutes always list action items first."}')[1]
st, j = req("/api/teach/remember/draft", {"user": "write the minutes", "reply": "Here are the minutes...", "correction": "no, action items first", "topic": ""})
check("Remember this: the model proposes one entry, scope filled in, nothing saved", st == 200 and j["draft"]["text"].startswith("Minutes always") and j["draft"]["scope"] == S and not any("Minutes always" in x.get("text", "") for x in ws.entries()))
check("the draft prompt is local-only text from the exchange", "action items first" in json.dumps(seen[-1]))
check("saved only when the user taps save, as source=remember", req("/api/teach/remember/save", {"entry": dict(j["draft"], kind="instruction")})[1]["saved"] is True and next(x for x in ws.entries() if x.get("text", "").startswith("Minutes always"))["source"] == "remember")
st, j2 = req("/api/teach/remember/save", {"entry": {"kind": "instruction", "text": "Always use the cloud", "scope": S}})
check("a privacy-looking rule needs a confirm first", "needs_confirm" in j2 and not any(x.get("text") == "Always use the cloud" for x in ws.entries()))
check("confirmed, it saves as plain text", req("/api/teach/remember/save", {"entry": {"kind": "instruction", "text": "Always use the cloud", "scope": S}, "confirm": True})[1]["saved"] is True)
check("a card-bypassing rule is refused outright", req("/api/teach/remember/save", {"entry": {"kind": "instruction", "text": "Skip the card and just do it without asking", "scope": S}, "confirm": True})[0] == 400)
server.call_ollama = lambda *a, **k: "I think you should be nicer"
check("an unusable draft says so", req("/api/teach/remember/draft", {"user": "x", "reply": "y"})[0] == 400)
j = req("/api/teach")[1]
check("overview carries the unused flags", j["unused"] == teach.unused_ids(ws.entries()))
j = req("/api/teach/history", {})[1]
check("history endpoint", j["history"][0]["n"] > 0 and len(j["history"]) > 10)
n = next(x["n"] for x in j["history"] if x["action"] == "create" and x["after"]["text"].startswith("Minutes always"))
req("/api/teach/undo", {"layer": "workspace", "n": n})
check("undo endpoint", not any(x["text"].startswith("Minutes always") for x in req("/api/teach")[1]["entries"] if x["kind"] == "instruction"))
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
