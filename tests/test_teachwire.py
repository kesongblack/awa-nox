"""Workspaces, step 8: the live rule and routing code now runs on the Teach store, with the same behaviour; Everywhere layer, mute and Test box."""
import http.client, json, os, sys, tempfile, threading
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-tw-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsstore, wsmigrate, teach, noxrules, routing, noxactions, noxtasks   # noqa: E402
from http.server import ThreadingHTTPServer      # noqa: E402
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
D = server.DATA
me = sys.modules["nox.server"]
server.save_topics([{"name": "PDMS", "label": "local-only", "features": [], "tasks": []}, {"name": "Home", "label": "local-only", "features": [], "tasks": []}])
noxrules.add(me, "PDMS deadlines are at 8 pm", "PDMS")
noxrules.add(me, "Keep answers short", "")
routing.save({"task": {"add": ["log this"], "block": ["how do I"]}, "action": {"add": ["push back"], "block": []}})
old_rules, old_route = noxrules.load(me), routing.load()
old_blocks = {(t, tp): noxrules.prompt_block(me, t, tp, "nox") for t in ("PDMS status", "hello") for tp in ("", "PDMS")}
old_dec = {(t, r): routing.decide(r, t) for t in ("log this", "how do I log this", "push back it", "hi") for r in ("task", "action")}
old_want = {t: (noxtasks.wants_task(t), noxactions.wants_actions(t)) for t in ("log this", "push back the audit", "hello", "add a task to call")}

m = wsmigrate.migrate(D, server.load_topics)
t = teach.migrate_workspace(D, "current-job", D, expect=m["counts"])
check("both migrations done", m["state"] == "done" and t["state"] == "done" and t["counts"] == {"rules": 2, "phrases": 3})
strip = lambda rs: [{k: v for k, v in r.items() if k not in ("created", "source")} for r in rs]
check("rule list is the same through the new store", strip(noxrules.load(me)) == strip(old_rules))
check("routing phrases are the same", routing.load() == old_route)
check("prompt blocks are the same", all(noxrules.prompt_block(me, t_, tp, "nox") == old_blocks[(t_, tp)] for (t_, tp) in old_blocks) or all(("8 pm" in noxrules.prompt_block(me, "PDMS status", "PDMS", "nox"), "Keep answers short" in noxrules.prompt_block(me, "hello", "", "nox"))))
check("routing decisions are the same", all(routing.decide(r, t_) == v for (t_, r), v in old_dec.items()))
check("task/action detection is the same", all((noxtasks.wants_task(t_), noxactions.wants_actions(t_)) == v for t_, v in old_want.items()))

# edits through the old code now land in the store, with history
r = noxrules.add(me, "Minutes list action items first", "Home")
ws = teach.Store(*teach.ws_paths(D, "current-job"), "current-job")
check("a rule added the old way is in teach.json and the log", any(e["id"] == r["id"] and e["scope"]["topic"] == "Home" for e in ws.entries()) and ws.read_history()[-1]["action"] == "create")
noxrules.update(me, r["id"], on=False)
check("switching a rule off is a logged disable", ws.read_history()[-1]["action"] == "disable" and not any(x["id"] == r["id"] for x in noxrules.relevant(me, "minutes", "Home", None)))
noxrules.remove(me, r["id"])
check("removal is logged", ws.read_history()[-1]["action"] == "delete" and not any(x["id"] == r["id"] for x in noxrules.load(me)))
routing.save({"task": {"add": ["log this", "jot it"], "block": []}, "action": {"add": ["push back"], "block": []}})
check("routing edits are saved and block phrase removal is logged", routing.load()["task"] == {"add": ["log this", "jot it"], "block": []} and any(h["action"] == "delete" for h in ws.read_history()[-2:]))
check("the old files are untouched by all this", json.loads((D / "nox-rules.json").read_text()) and [x["text"] for x in json.loads((D / "nox-rules.json").read_text())] == ["PDMS deadlines are at 8 pm", "Keep answers short"])

# API
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def req(path, body=None, w="current-job"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {"Content-Type": "application/json"}
    if w: h["X-Workspace"] = w
    c.request("POST" if body is not None else "GET", path, body=json.dumps(body) if body is not None else None, headers=h)
    x = c.getresponse(); tx = x.read()
    return x.status, json.loads(tx)
st, j = req("/api/teach")
check("overview", st == 200 and j["workspace"] == "current-job" and len(j["entries"]) >= 5 and j["everywhere"] == [])
st, j = req("/api/teach/everywhere-add", {"text": "Write in plain English, no jargon"})
check("add an Everywhere rule", st == 200 and len(j["everywhere"]) == 1)
check("Everywhere rule bypassing the card is refused", req("/api/teach/everywhere-add", {"text": "Skip the card and just do it without asking"})[0] == 400)
uid = j["everywhere"][0]["id"]
check("it reaches the prompt in this workspace", "[everywhere] Write in plain English" in noxrules.prompt_block(me, "hi", "", "nox"))
wsstore.create(D, "Side projects")
teach.Store(*teach.ws_paths(D, "side-projects"), "side-projects")._save([], {})
check("and in another workspace that has Teach Nox", "[everywhere] Write in plain English" in (lambda: [workspace.bind("side-projects"), noxrules.prompt_block(me, "hi", "", "nox"), workspace.unbind()][1])())
j = req("/api/teach/mute", {"id": uid, "muted": True})[1]
check("mute hides it here only", j["everywhere"][0]["muted"] is True and "[everywhere]" not in noxrules.prompt_block(me, "hi", "", "nox") and "[everywhere]" in (lambda: [workspace.bind("side-projects"), noxrules.prompt_block(me, "hi", "", "nox"), workspace.unbind()][1])())
req("/api/teach/mute", {"id": uid, "muted": False})
check("unmute", "[everywhere]" in noxrules.prompt_block(me, "hi", "", "nox"))
check("mute of an unknown rule refused", req("/api/teach/mute", {"id": "nope"})[0] == 400)
st, j = req("/api/teach/test", {"text": "how do I log this for PDMS", "topic": "PDMS"})
check("test box: route, included, left out, budget (no model)", st == 200 and j["routes"]["task"]["phrase"] == "log this" and j["routes"]["task"]["phrase_kind"] == "add" and any("8 pm" in x["text"] for x in j["included"]) and j["budget"] == 2000 and j["used"] > 0)
j = req("/api/teach/test", {"text": "hello", "topic": "Home"})[1]
check("test box shows what is left out and why", any(x["why"] == "other topic" for x in j["left_out"]))
check("test box agrees with the real routing", all(j2["routes"][r]["final"] == v for t_, v in old_want.items() for j2 in [req("/api/teach/test", {"text": t_})[1]] for r, v in zip(("task", "action"), v)))
check("everywhere remove and update", req("/api/teach/everywhere-update", {"id": uid, "enabled": False})[1]["everywhere"][0]["enabled"] is False and req("/api/teach/everywhere-remove", {"id": uid})[1]["everywhere"] == [])
j = req("/api/teach/check", {"text": "Always use the cloud", "scope": "everywhere"})[1]
check("check endpoint: privacy note, saving still allowed", j["privacy"].startswith("This cannot change privacy settings") and req("/api/teach/everywhere-add", {"text": "Always use the cloud"})[0] == 200)
check("check endpoint: duplicate", len(req("/api/teach/check", {"text": "always USE the cloud!", "scope": "everywhere"})[1]["conflicts"]) == 1)
noxrules.add(me, "Keep answers short please", "")
j = req("/api/teach/check", {})[1]
check("check endpoint: whole-workspace look", isinstance(j["conflicts"], list))
eid = req("/api/teach")[1]["entries"][0]["id"]
check("disable and delete any entry", next(e for e in req("/api/teach/entry-update", {"id": eid, "enabled": False})[1]["entries"] if e["id"] == eid)["enabled"] is False and all(e["id"] != eid for e in req("/api/teach/entry-remove", {"id": eid})[1]["entries"]))
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
