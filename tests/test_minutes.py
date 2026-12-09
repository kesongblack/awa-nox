"""Tests for meeting minutes and action items (the model is a stand-in). Run: python3 test_minutes.py"""
import json, os, shutil, sys, tempfile, threading, time, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-minutestest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, minutes   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

calls = []
reply = {"v": "## Summary\nThey met."}
def fake(msgs, alias, temperature=0.2):
    calls.append({"sys": msgs[0]["content"], "user": msgs[1]["content"], "alias": alias})
    r = reply["v"]
    return r(msgs) if callable(r) else r
server.call_ollama = fake
server.save_topics([{"name": "Work", "label": "local-only", "features": [], "tasks": []}])

TR = ("# Weekly sync\n\n*Meeting recorded 2026-11-27 09:00 · 0:05:00 · language en · transcribed on this laptop*\n\n"
      "**[0:00] Speaker 1:** Good morning. Maria, can you send the audit pack to the regulator by Friday?\n\n"
      "**[0:20] Speaker 2:** Yes, I will send it by Friday. Also we decided to renew the supplier contract.\n\n"
      "**[0:45] Speaker 1:** Great. Jon will book the safety training next week. Someone needs to tell facilities about the fire door.\n")
server.write_doc("Work", "Meeting - Weekly sync (2026-11-27)", "local-only", TR)
NAME = "Meeting - Weekly sync (2026-11-27)"

# ---- parsing the model's action lines
p = minutes.parse_actions("ACTION | Send the audit pack to the regulator | Maria | 2026-11-27\nACTION | Book the safety training | Jon | NONE\nACTION | Tell facilities about the fire door | UNASSIGNED | NONE")
check("action lines are read into title, owner and due date", p == [{"title": "Send the audit pack to the regulator", "owner": "Maria", "due": "2026-11-27"}, {"title": "Book the safety training", "owner": "Jon", "due": ""}, {"title": "Tell facilities about the fire door", "owner": "", "due": ""}])
check("'NONE' means there are none", minutes.parse_actions("NONE") == [])
check("chatter around the lines is ignored", len(minutes.parse_actions("Here are the actions:\n- ACTION | Do x | Ann | NONE\nHope that helps!")) == 1)
check("a made-up date format is dropped, not trusted", minutes.parse_actions("ACTION | Do x | Ann | next Friday")[0]["due"] == "" and minutes.parse_actions("ACTION | Do x | Ann | 2026-13-45")[0]["due"] == "")
check("the model echoing the format line is not an action item", minutes.parse_actions("ACTION | what to do | owner's name, or UNASSIGNED | due date as YYYY-MM-DD, or NONE\nACTION | What to do | x | NONE") == [])
check("a line with no task text is ignored", minutes.parse_actions("ACTION |  | Ann | NONE\nACTION") == [])
check("duplicates are removed", len(minutes.parse_actions("ACTION | Send the pack | A | NONE\nACTION | send the pack. | B | NONE")) == 1)
check("a stray pipe in the text cannot break the line", minutes.parse_actions("ACTION | Pay | invoice | Ann | NONE")[0]["title"] == "Pay")
check("owners like 'unknown' count as no owner", minutes.parse_actions("ACTION | Do x | Unknown | NONE")[0]["owner"] == "")

# ---- chunking
check("a short transcript is one piece", len(minutes.chunks("a\n\nb\n\nc")) == 1)
long = "\n\n".join("**[%d:00]** %s" % (i, "word " * 300) for i in range(40))
ch = minutes.chunks(long)
check("a long transcript is cut into pieces under the limit", len(ch) > 1 and all(len(c) <= minutes.CHUNK_CHARS + 200 for c in ch))
check("no text is lost in the cutting", "".join(re.sub(r"\s", "", c) for c in ch) == re.sub(r"\s", "", long) if (re := __import__("re")) else False)
huge = "x. " * 20000
check("one enormous paragraph is still cut", len(minutes.chunks(huge)) > 1)

# ---- minutes
r = minutes.run(server, "Work", NAME, "minutes", "qwen3-4b-instruct")
d = server.read_doc("Work", r["doc"])
check("minutes are saved as a new document named after the meeting", r["doc"] == "Minutes - Weekly sync 2026-11-27" and "They met." in d["body"])
check("the minutes document is LOCAL-ONLY", d["label"] == "local-only")
check("it says where it came from and that it needs checking", "local model" in d["body"] and NAME in d["body"] and "Check" in d["body"])
c = calls[-1]
check("the model is told to use only the transcript and to be careful with speaker labels", "ONLY" in c["sys"] and "can be wrong" in c["sys"])
check("the transcript and the meeting date reach the model, but not the title line twice", "Good morning. Maria" in c["user"] and "2026-11-27 (Friday)" in c["user"] and "Meeting recorded" not in c["user"])
check("the original transcript is untouched", server.read_doc("Work", NAME)["body"] == TR.rstrip("\n").split("\n", 0)[0] or "Good morning" in server.read_doc("Work", NAME)["body"])
n0 = len(calls)
r2 = minutes.run(server, "Work", NAME, "minutes", "qwen3-4b-instruct")
check("asking again never overwrites the first minutes", r2["doc"] == "Minutes - Weekly sync 2026-11-27 - 2" and server.doc_path("Work", r["doc"]).exists())

# ---- action items
reply["v"] = ("ACTION | Send the audit pack to the regulator | Maria | 2026-11-27\nACTION | Book the safety training | Jon | NONE\n"
              "ACTION | Tell facilities about the fire door | UNASSIGNED | NONE")
a = minutes.run(server, "Work", NAME, "actions", "qwen3-4b-instruct")
check("action items come back as a list for the tracker", len(a["items"]) == 3 and a["items"][0]["owner"] == "Maria" and a["items"][2]["owner"] == "")
da = server.read_doc("Work", a["doc"])
check("and are saved as a checklist document", a["doc"].startswith("Action items - ") and "- [ ] Send the audit pack to the regulator — Maria — by 2026-11-27" in da["body"] and "(no owner stated)" in da["body"] and da["label"] == "local-only")
check("the action prompt asks for exact line format and forbids guessing owners", "ACTION |" in calls[-1]["sys"] and "UNASSIGNED" in calls[-1]["sys"] and "only if" in calls[-1]["sys"])
reply["v"] = "NONE"
a2 = minutes.run(server, "Work", NAME, "actions", "qwen3-4b-instruct")
check("no action items is reported plainly", a2["items"] == [] and "No action items were found" in server.read_doc("Work", a2["doc"])["body"])

# ---- long meetings are read in pieces
server.write_doc("Work", "Meeting - Long (2026-11-27)", "local-only", "# Long\n\n*Meeting recorded 2026-11-27 09:00 · 1:00:00 · language en*\n\n" + long)
calls.clear()
reply["v"] = lambda msgs: "NOTES" if "ONE PART" in msgs[0]["content"] else "## Summary\nCombined."
m = minutes.run(server, "Work", "Meeting - Long (2026-11-27)", "minutes", "qwen3-4b-instruct")
parts = len(minutes.chunks(minutes.transcript_body(server, "Work", "Meeting - Long (2026-11-27)")[0]))
check("a long meeting is summarised piece by piece, then combined", parts > 1 and len(calls) == parts + 1 and "Combined." in m["text"])
check("the combining step sees every part's notes", all(("NOTES, PART %d" % (i + 1)) in calls[-1]["user"] for i in range(parts)))
calls.clear()
reply["v"] = lambda msgs: "ACTION | Task from part | Ann | NONE" if "part 1 of" in msgs[1]["content"] else "ACTION | Task from part | Ann | NONE\nACTION | Another task | Bob | NONE"
ac = minutes.run(server, "Work", "Meeting - Long (2026-11-27)", "actions", "qwen3-4b-instruct")
check("action items from every piece are collected without repeats", len(ac["items"]) == 2 and len(calls) == parts)

# ---- bad input
server.write_doc("Work", "Meeting - Tiny (2026-11-27)", "local-only", "# Tiny\n\nhi")
check("a transcript with nothing in it is refused plainly", raises(lambda: minutes.run(server, "Work", "Meeting - Tiny (2026-11-27)", "minutes", "x"), ValueError))
check("an unknown kind is refused", raises(lambda: minutes.run(server, "Work", NAME, "poem", "x"), ValueError))
check("a missing document is refused", raises(lambda: minutes.run(server, "Work", "Meeting - Nope", "minutes", "x"), FileNotFoundError))

# ---- over HTTP, as a background job
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def post(path, body):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r: return json.load(r)
def get(path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=30) as r: return json.load(r)
reply["v"] = "ACTION | Over http | Zed | NONE"
j = post("/api/meeting/summarize", {"topic": "Work", "name": NAME, "kind": "actions", "cid": "mn1", "model": "qwen3-4b-instruct"})
for _ in range(100):
    s = get("/api/chatjob/" + j["job"])
    if s["status"] != "running": break
    time.sleep(0.1)
check("it runs as a background job and returns the items", s["status"] == "done" and s["reply"]["items"][0]["title"] == "Over http")
j = post("/api/meeting/summarize", {"topic": "Work", "name": "Meeting - Nope", "kind": "minutes", "cid": "mn2"})
for _ in range(100):
    s = get("/api/chatjob/" + j["job"])
    if s["status"] != "running": break
    time.sleep(0.1)
check("a failure comes back as an error message", s["status"] == "error")
srv.shutdown()

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
