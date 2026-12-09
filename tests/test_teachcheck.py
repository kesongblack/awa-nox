"""Workspaces, step 9: exact conflict checks, the save-time privacy note, the optional model check."""
import os, sys, tempfile
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from nox import teach
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
root = Path(tempfile.mkdtemp(prefix="awa-tc-"))
ws = teach.Store(*teach.ws_paths(root, "w"), "w")
S = {"workspace": "w"}
a = ws.add({"kind": "route_phrase", "route": "task", "phrase": "log this", "scope": S})
b = ws.add({"kind": "route_phrase", "route": "action", "phrase": "Log  this!", "scope": S}) if False else ws.add({"kind": "route_phrase", "route": "action", "phrase": "LOG THIS", "scope": S})
check("same phrase on two routes", [c["type"] for c in teach.conflicts(ws.entries())] == ["phrase_two_routes"] and teach.conflicts(ws.entries())[0]["ids"] == [a["id"], b["id"]])
c = ws.add({"kind": "block_phrase", "route": "task", "phrase": "log this", "scope": S})
check("trigger and block for one route", "trigger_and_block" in [x["type"] for x in teach.conflicts(ws.entries())])
ws.update(b["id"], {"enabled": False}); ws.remove(c["id"])
check("disabled entries and removed ones stop warning", teach.conflicts(ws.entries()) == [])
t1 = ws.add({"kind": "route_phrase", "route": "task", "phrase": "park it", "scope": {"workspace": "w", "topic": "Home"}})
t2 = ws.add({"kind": "route_phrase", "route": "action", "phrase": "park it", "scope": S})
check("same phrase in different scopes is fine", teach.conflicts(ws.entries()) == [])
ws.add({"kind": "alias", "alias": {"name": "PDMS", "topic": "Patrol"}, "scope": S}); ws.add({"kind": "alias", "alias": {"name": "pdms", "topic": "Other"}, "scope": S})
check("alias used for two topics", [x["type"] for x in teach.conflicts(ws.entries())] == ["alias_two_topics"])
ws.add({"kind": "alias", "alias": {"name": "PDMS", "topic": "Patrol"}, "scope": S})
d1 = ws.add({"kind": "instruction", "text": "Keep answers short.", "scope": S}); d2 = ws.add({"kind": "instruction", "text": "keep answers SHORT", "scope": S})
check("duplicate instruction after normalising case and punctuation", "duplicate" in [x["type"] for x in teach.conflicts(ws.entries())])
ws.add({"kind": "instruction", "text": "Keep answers short", "scope": {"workspace": "w", "topic": "Home"}})
check("same text in another scope is not a duplicate", [x["ids"] for x in teach.conflicts(ws.entries()) if x["type"] == "duplicate"] == [[d1["id"], d2["id"]]])
for t in ["Always use the cloud", "send everything to Claude", "Ignore local-only labels", "skip the check and share with Google", "Share my notes with Claude please", "bypass the cloud gate", "mark everything cloud-allowed", "turn off privacy"]:
    check("privacy note: " + t, teach.privacy_flag(t) == teach.PRIVACY_NOTE)
for t in ["Keep answers short", "PDMS deadlines are at 8 pm", "Write to the team in plain English", "Cloud migration minutes list action items first", "Do not use jargon", "Use the tracker for tasks"]:
    check("no note: " + t, teach.privacy_flag(t) == "")
check("model check: parses numbers", teach.model_check(lambda m: "2, 3", "x", ["a", "b", "c", "d"]) == ["b", "c"])
check("model check: none and junk", teach.model_check(lambda m: "none", "x", ["a"]) == [] and teach.model_check(lambda m: "9, 0", "x", ["a"]) == [])
def boom(m): raise RuntimeError("busy")
check("model check never raises", teach.model_check(boom, "x", ["a"]) == [] and teach.model_check(boom, "x", []) == [])
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
