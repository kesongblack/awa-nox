"""Tests for the user's own routing words (routing.py) and how noxtasks / noxactions use them.
Run: python3 test_routing.py"""
import json, os, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-routetest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, files, routing, noxtasks, noxactions   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

shared = json.loads(Path(HERE, "tests", "routing_cases.json").read_text(encoding="utf-8"))

# ---- storage ----
check("no file means no phrases", routing.load() == routing.empty())
saved = routing.save(shared["phrases"])
check("phrases are saved and read back", routing.load() == saved and saved["task"]["add"][0] == "park this")
d = routing.clean({"task": {"add": ["  ok  ", "x", "a" * 200, "", 5, None, "OK", "two  spaces"], "block": "nope"}, "bogus": {"add": ["zzz"]}, "action": 3})
check("clean: trims, drops too short/long/duplicate/non-text, ignores unknown routes", d["task"]["add"] == ["ok", "two spaces"] and d["task"]["block"] == [] and d["action"] == {"add": [], "block": []} and "bogus" not in d)
check("clean: at most 100 per list", len(routing.clean({"task": {"add": ["phrase %d" % i for i in range(300)]}})["task"]["add"]) == 100)
check("clean: a phrase with no letters or digits is dropped", routing.clean({"task": {"add": ["***", "!!!"]}})["task"]["add"] == [])
check("clean: garbage input is fine", routing.clean(None) == routing.empty() and routing.clean("x") == routing.empty())
(files.DATA / "routing.json").write_text("not json", encoding="utf-8")
check("a damaged file is ignored", routing.load() == routing.empty())
routing.save(shared["phrases"])

# ---- matching: the same cases the app tests ----
for c in shared["cases"]:
    got = routing.decide(c["route"], c["text"])[0]
    check("match: %s / %r -> %s" % (c["route"], c["text"], c["expect"]), got is c["expect"])
res, phrase, kind = routing.decide("task", "park this and add a task to my wishlist")
check("block beats add, and says which phrase", res is False and kind == "block" and phrase == "add a task to my wishlist")
check("regex characters in a phrase are plain text", routing.decide("task", "x", {"task": {"add": ["a(b"], "block": []}})[0] is None and routing.decide("task", "see a(b now", {"task": {"add": ["a(b"], "block": []}})[0] is True)

# ---- used by the server's own checks ----
check("user add phrase makes wants_task true", noxtasks.wants_task("park this for Monday") is True)
check("the built-in answer is still there without the phrase", noxtasks.wants_task("park this for Monday", (), False) is False)
check("user block phrase beats the built-in words", noxtasks.wants_task("add a task to my wishlist") is False and noxtasks.wants_task("add a task to my wishlist", (), False) is True)
check("an unrelated message is unchanged", noxtasks.wants_task("add a task to call Maria") is True and noxtasks.wants_task("hello") is False)
check("a question about what Nox did is never routed, even with a matching phrase", noxtasks.wants_task("wait, you created a task? park this?") is False)
check("user add phrase makes wants_actions true", noxactions.wants_actions("tidy up the drop folder") is True)
check("user block phrase stops wants_actions", noxactions.wants_actions("let's move on") is False)
check("built-in actions still work", noxactions.wants_actions("move the invoices into the Invoices folder") is True)
check("no phrases means exactly the old behaviour", (routing.save({}) and True) and noxtasks.wants_task("park this for Monday") is False and noxactions.wants_actions("hello") is False)

# ---- the test box ----
routing.save(shared["phrases"])
ex = routing.explain("park this for Monday")
check("explain: user phrase wins and is named", ex["task"]["final"] is True and ex["task"]["builtin"] is False and ex["task"]["phrase"] == "park this" and ex["task"]["phrase_kind"] == "add")
ex = routing.explain("add a task to my wishlist")
check("explain: a block phrase turns a built-in yes into no", ex["task"]["builtin"] is True and ex["task"]["final"] is False and ex["task"]["phrase_kind"] == "block")
ex = routing.explain("good morning")
check("explain: nothing matches", not ex["task"]["final"] and not ex["action"]["final"] and ex["task"]["phrase"] is None)

# ---- the server's routes ----
import http.client, threading
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
def call(method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    r = c.getresponse(); return r.status, json.loads(r.read() or b"{}")
st, j = call("GET", "/api/nox/routing")
check("GET routing lists the routes and the phrases", st == 200 and [r["id"] for r in j["routes"]] == ["task", "action"] and j["phrases"]["task"]["add"][0] == "park this")
st, j = call("POST", "/api/nox/routing/save", {"phrases": {"task": {"add": ["file it", "  ", "x"], "block": []}}})
check("POST save cleans and returns the phrases", st == 200 and j["phrases"]["task"]["add"] == ["file it"] and routing.load()["task"]["add"] == ["file it"])
st, j = call("POST", "/api/nox/routing/test", {"text": "file it under PDMS"})
check("POST test explains a sentence", st == 200 and j["routes"]["task"]["final"] is True and j["routes"]["task"]["phrase"] == "file it")
srv.shutdown()

print("\n%d passed, %d failed" % (ok, fail)); sys.exit(1 if fail else 0)
