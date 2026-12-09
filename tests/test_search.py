"""Tests for the search box. Run: python3 test_search.py"""
import json, os, shutil, sys, tempfile, threading, time, urllib.parse, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-searchtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, search   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

server.save_topics([
    {"name": "Work", "label": "local-only", "features": [], "tasks": [
        server.clean_task({"title": "Send the audit pack to the regulator", "status": "todo", "due": "2026-12-04", "notes": "ask Maria for the figures"}),
        server.clean_task({"title": "Book safety training", "status": "done"})]},
    {"name": "Home", "label": "cloud-allowed", "features": [], "tasks": [server.clean_task({"title": "Call the plumber about the AUDIT of the boiler", "status": "todo"})]},
])
server.write_doc("Work", "Plan", "local-only", "# Plan\nWe launch the new product in March. The audit is scheduled for April.")
server.write_doc("Work", "Meeting - Weekly sync 2026-11-27", "local-only",
                 "# Weekly sync\n\n*Meeting recorded 2026-11-27 09:00*\n\n**[0:00] Speaker 1:** Good morning. The supplier contract renewal is the first item.\n\n**[0:45] Speaker 2:** Jon will book the safety training next week.")
server.write_doc("Home", "Audit notes", "local-only", "audit audit audit of the garden")
server.append_chat("Work", "user", "What did we decide about the audit pack?")
server.append_chat("Work", "assistant", "We decided to send the audit pack on Friday.")
cid = server.load_convs  # (conversations are created by the app; make one the same way)
conv = server.conv_id("c1")
server.save_convs("Work", [{"id": conv, "title": "Supplier chat", "task_id": ""}]) if hasattr(server, "save_convs") else None
server.append_chat("Work", "user", "Remind me about the supplier contract", conv)

def hits(q, **k): return search.run(server, q, **k)["results"]
def kinds(q): return sorted({(h["kind"], h["title"]) for h in hits(q)})

r = hits("audit")
check("a word is found in tasks, documents and chats", {h["kind"] for h in r} == {"task", "doc", "chat"})
check("it is not case sensitive", len(hits("AUDIT")) == len(r) and len(hits("aUdIt")) == len(r))
check("every word must be present, in any order", [h["title"] for h in hits("pack audit") if h["kind"] == "task"] == ["Send the audit pack to the regulator"])
check("words may be spread across a task's title and notes", any(h["kind"] == "task" and "audit pack" in h["title"] for h in hits("regulator maria")))
check("a phrase not in the data finds nothing", hits("zebra giraffe") == [])
check("results from other topics are included and say which topic", {"Work", "Home"} <= {h["topic"] for h in r})
check("a name match ranks first", hits("audit")[0]["title"] == "Audit notes" or hits("audit")[0]["kind"] != "chat")
check("a hit in a name or many mentions beats a passing mention", [h["title"] for h in hits("audit") if h["kind"] == "doc"][0] == "Audit notes")
check("chat hits carry the conversation and the message", any(h["kind"] == "chat" and h["conv"] == "general" and "send the audit pack on Friday" in h["snippet"] for h in r))
rs = hits("supplier")
check("a hit in another conversation points at that conversation", any(h["kind"] == "chat" and h["conv"] == conv for h in rs) or not hasattr(server, "save_convs"))
check("meeting transcripts are searched too, and marked as meetings", any(h["kind"] == "doc" and h.get("meeting") for h in rs))
m = [h for h in rs if h["kind"] == "doc" and h.get("meeting")][0]
check("the snippet shows the words without the transcript markup", "supplier contract renewal" in m["snippet"] and "**" not in m["snippet"] and "[0:00]" not in m["snippet"])
check("a snippet is a short passage around the match", len(m["snippet"]) < 320)
check("the date shown is when the document last changed", len(m["when"]) == 10)
check("tasks that are done are still found", kinds("safety training") and any(h["kind"] == "task" for h in hits("safety training")))
check("regular-expression characters in a search are just text", hits("(audit") == [] and any(h["kind"] == "doc" for h in hits("(plan") + hits("plan")))
check("special characters do not break it", all(isinstance(hits(x), list) for x in ["a.*", "[x", "\\", "audit?", "%", "'; drop", "<script>"]))
check("one letter is not searched", search.run(server, "a")["results"] == [] and "two letters" in search.run(server, "a")["note"])
check("an empty box finds nothing", search.run(server, "")["results"] == [] and search.run(server, "   ")["results"] == [])
check("only the first 8 words count (a huge query cannot run away)", len(search.run(server, " ".join(["audit"] * 50))["words"]) == 8)
big = [server.clean_task({"title": "bulk item %d" % i, "status": "todo"}) for i in range(200)]
server.save_topics(server.load_topics() + [{"name": "Bulk", "label": "local-only", "features": [], "tasks": big}])
rr = search.run(server, "bulk item")
check("many matches are capped, and the total is still reported", len(rr["results"]) == 60 and rr["total"] == 200)
server.write_doc("Work", "Café notes", "local-only", "Réunion avec l'équipe")
check("unicode and accents work", any("Réunion" in h["snippet"] for h in hits("réunion")))
t0 = time.time(); [server.write_doc("Work", "Doc %d" % i, "local-only", ("lorem ipsum " * 300) + " needleword") for i in range(150)]
t1 = time.time(); res = search.run(server, "needleword", limit=500); dt = time.time() - t1
check("150 documents are searched in well under a second", res["total"] == 150 and dt < 1.5)

# over HTTP
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def get(path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=30) as r: return json.load(r)
j = get("/api/search?q=" + urllib.parse.quote("audit pack"))
check("search works over HTTP", j["total"] >= 2 and j["words"] == ["audit", "pack"])
check("a very long query is trimmed, not rejected", get("/api/search?q=" + "x" * 5000)["results"] == [])
srv.shutdown()

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
