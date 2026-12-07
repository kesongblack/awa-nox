"""Nox: task proposals (never added by her), language choice for Tagalog, push-to-talk helpers are in the UI."""
import datetime as dt
import json, sys, types

import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import noxtasks, stt, stt_worker

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


# ---- who wants a task ----
W = noxtasks.wants_task
for t in ["add a task to call Maria on Friday", "Remind me to send the report", "create a new task: finish the deck", "put this in my tracker", "log a reminder for the audit"]:
    check("wants: " + t, W(t))
for t in ["what is on my plate today?", "how do I write a task description", "hello"]:
    check("no: " + t, not W(t))
check("yes after offer", W("yes please", [{"role": "assistant", "content": "Want me to add that as a task in the tracker?"}]))
check("yes without offer", not W("yes please", [{"role": "assistant", "content": "The weather is fine."}]))
check("empty", not W(""))

# ---- cleaning the model's list ----
today = dt.date(2026, 11, 30)
topics = ["Alpha", "Beta"]
items = [{"title": "Call Maria", "topic": "beta", "due": "2026-12-04", "priority": "HIGH", "notes": "re: audit"},
         {"title": "Call Maria", "topic": "Beta"},                      # duplicate
         {"title": "x"},                                                # too short
         {"title": "Send report", "topic": "Nope", "due": "not-a-date", "priority": "urgent"},
         "junk", {"title": "Already there", "topic": "Alpha"}]
out = noxtasks.clean(items, topics, "Alpha", {"Alpha": {"already there"}}, today)
check("two kept", len(out) == 2)
check("topic matched case-insensitively", out[0]["topic"] == "Beta")
check("priority normalised", out[0]["priority"] == "high")
check("due kept", out[0]["due"] == "2026-12-04")
check("unknown topic -> default", out[1]["topic"] == "Alpha")
check("bad date dropped", out[1]["due"] == "")
check("bad priority dropped", out[1]["priority"] == "")
check("max five", len(noxtasks.clean([{"title": "Task number %d" % i} for i in range(12)], topics, "Alpha", {}, today)) == 5)

# ---- fallback when the model's answer cannot be read ----
check("json found inside prose", noxtasks._json_array('Sure!\n[{"title":"A task"}]\nDone') == [{"title": "A task"}])
check("json garbage", noxtasks._json_array("no list here") is None)
fb = noxtasks._fallback("Remind me to send the monthly report to Dana")
check("fallback remind", fb and fb[0]["title"].startswith("send the monthly report"))
check("fallback none", noxtasks._fallback("hello there") == [])


# ---- propose() with a stand-in server ----
class Srv(types.SimpleNamespace):
    pass


def make(reply):
    s = Srv()
    s.calls = []
    s.load_topics = lambda: [{"name": "Alpha", "tasks": [{"title": "Old one"}]}, {"name": "Beta", "tasks": []}, {"name": "Gone", "tasks": []}]
    s.topics_admin = types.SimpleNamespace(_meta=lambda srv: {"archived": ["Gone"]})

    def call(msgs, model, temp):
        s.calls.append(msgs)
        return reply
    s.call_ollama = call
    return s


s = make('[{"title": "Call Maria", "topic": "Beta", "due": "2026-12-04"}]')
r = noxtasks.propose(s, "add a task to call Maria on Friday", [], None, "Alpha")
check("proposal returned", len(r["proposals"]) == 1 and r["proposals"][0]["topic"] == "Beta")
check("archived topic not offered to the model", "Gone" not in s.calls[0][0]["content"])
check("last request given to the model", s.calls[0][-1]["content"].startswith("LAST REQUEST"))
s = make("[]")
r = noxtasks.propose(s, "what is on today?", [], None)
check("no intent -> model not even asked", r["proposals"] == [] and not s.calls)
s = make("I could not do that")
r = noxtasks.propose(s, "remind me to call Dana", [], None, "Beta")
check("unreadable answer -> fallback task", len(r["proposals"]) == 1 and r["proposals"][0]["topic"] == "Beta")
s = make('[{"title": "Old one", "topic": "Alpha"}]')
r = noxtasks.propose(s, "add a task: Old one", [], None, "Alpha")
check("already in tracker -> not proposed", r["proposals"] == [] and r["said"])

# ---- dates and priority come from the user's words, in code ----
mon = dt.date(2026, 11, 30)                       # a Monday
D = noxtasks.stated_due
check("friday -> Dec 4", D("by next Friday", mon) == "2026-12-04")
check("monday said on a monday -> a week on", D("on Monday", mon) == "2026-12-07")
check("tomorrow", D("do it tomorrow", mon) == "2026-12-01")
check("iso date", D("due 2027-01-15", mon) == "2027-01-15")
check("in 3 days", D("in 3 days", mon) == "2026-12-03")
check("next week -> coming Monday", D("sometime next week", mon) == "2026-12-07")
check("December 5", D("deadline December 5", mon) == "2026-12-05")
check("Dec 5th", D("due dec 5th", mon) == "2026-12-05")
check("5 January -> next year", D("by 5 January", mon) == "2027-01-05")
check("passed date rolls to next year", D("on november 2", mon) == "2027-11-02")
check("feb 30 invalid", D("feb 30", mon) == "")
s2 = make('[{"title": "Pay rent", "topic": "Beta", "due": "2026-12-15"}]')
r2 = noxtasks.propose(s2, "add a task to pay rent, due the fifteenth of next month, deadline", [], None, "Beta")
check("unparseable stated date keeps the model's", r2["proposals"][0]["due"] == "2026-12-15")
check("no date -> empty", D("call Maria about the invoice", mon) == "")
check("bad iso date ignored", D("on 2026-13-45", mon) == "")
check("priority high", noxtasks.stated_priority("this is urgent") == "high")
check("priority none by default", noxtasks.stated_priority("call Maria") == "")
s = make('[{"title": "Call Maria", "topic": "Beta", "due": "2026-12-03", "priority": "medium"}]')
r = noxtasks.propose(s, "remind me to call Maria", [], None, "Beta")
check("invented date and priority removed", r["proposals"][0]["due"] == "" and r["proposals"][0]["priority"] == "")

# ---- language choice: Tagalog must not be taken for Indonesian ----
check("default: English or Tagalog only", stt.resolve_language("") == ("", ["en", "tl"]))
check("any", stt.resolve_language("any") == ("", []))
check("fixed", stt.resolve_language("tl") == ("tl", []))
check("none treated as default", stt.resolve_language(None) == ("", ["en", "tl"]))
P = stt_worker.pick_language
check("Indonesian beats Tagalog in raw scores, but is ignored", P([("id", 0.55), ("tl", 0.30), ("en", 0.05)], ["en", "tl"]) == "tl")
check("English chosen", P([("en", 0.9), ("id", 0.05)], ["en", "tl"]) == "en")
check("none allowed scored", P([("id", 0.9)], ["en", "tl"]) is None)
check("empty probs", P([], ["en", "tl"]) is None)


check("date_mentions one", noxtasks.date_mentions("send it by Monday") == 1)
check("date_mentions two", noxtasks.date_mentions("call on Tuesday and send by December 9") == 2)
s = make('[{"title": "Book the training room", "topic": "Beta", "due": "2026-12-05"}, {"title": "Email the minutes", "topic": "Beta", "due": "2026-12-05"}]')
r = noxtasks.propose(s, "Add tasks: book the training room and email the minutes by Monday", [], None, "Alpha")
check("several tasks, one date word: the date is computed from the user's word (next Monday), not the model's", {p["due"] for p in r["proposals"]} == {noxtasks.stated_due("by Monday", dt.date.today())})
s = make('[{"title": "Book the training room", "topic": "Beta", "due": "2026-12-05"}, {"title": "Email the minutes", "topic": "Beta", "due": "2026-12-06"}]')
r = noxtasks.propose(s, "Add tasks: book the training room on Tuesday and email the minutes by Friday", [], None, "Alpha")
check("several tasks, several dates: none guessed", {p["due"] for p in r["proposals"]} == {""})

# ---- noticing a task in ordinary chat (no trigger words) ----
import tempfile
from nox import files as _files
from pathlib import Path as _P
_files.init(tempfile.mkdtemp(prefix="awa-noxauto-"))
AC = noxtasks.auto_candidate
for t in ["I need to call Maria tomorrow about the invoice", "Don't let me forget the audit report on Friday", "The deadline for the filing is December 15 and I have to prepare the draft",
          "Action items: send the minutes to Dana by Friday, book the room"]:
    check("candidate: " + t[:30], AC(t))
for t in ["how do I write a task description for the team?", "hello there my friend", "ok thanks", "What is due this week and what do I have to do about it?", "ok", "The weather is fine today and the office is quiet"]:
    check("not a candidate: " + t[:30], not AC(t))
check("grounded: from the user's words", noxtasks.grounded("Call Maria about the invoice", "I need to call Maria tomorrow about the invoice"))
check("not grounded: invented", not noxtasks.grounded("Renew the passport application", "I need to call Maria tomorrow about the invoice"))
s = make('[{"title": "Call Maria", "topic": "Beta", "due": "2026-12-04"}, {"title": "Renew the passport application", "topic": "Beta"}]')
r = noxtasks.propose(s, "I need to call Maria tomorrow about the invoice", [], None, "Alpha", True)
check("auto: found, invented one dropped", len(r["proposals"]) == 1 and r["proposals"][0]["title"] == "Call Maria" and r.get("auto"))
check("auto: the tomorrow date comes from the user's words, not the model", r["proposals"][0]["due"] == (dt.date.today() + dt.timedelta(days=1)).isoformat())
s = make("[]")
r = noxtasks.propose(s, "I need to think about lunch, maybe pasta", [], None, "Alpha", True)
check("auto: nothing found -> silent", r["proposals"] == [] and r["said"] == "")
s = make("[]")
r = noxtasks.propose(s, "what is on today", [], None, "Alpha", True)
check("auto: a question never reaches the model", not s.calls and r["proposals"] == [])
s = make('[{"title": "Old one", "topic": "Alpha"}]')
r = noxtasks.propose(s, "I need to finish Old one today", [], None, "Alpha", True)
check("auto: a task already in the tracker is not offered twice", r["proposals"] == [])
(_files.DATA).mkdir(exist_ok=True)
(_files.DATA / "settings.json").write_text('{"auto_tasks": false}')
s = make('[{"title": "Call Maria", "topic": "Beta"}]')
r = noxtasks.propose(s, "I need to call Maria tomorrow about the invoice", [], None, "Alpha", True)
check("the Settings switch turns it off (model not asked)", r["proposals"] == [] and not s.calls)
(_files.DATA / "settings.json").write_text("{}")
s = make('[{"title": "Call Maria", "topic": "Beta"}]')
r = noxtasks.propose(s, "add a task to call Maria", [], None, "Alpha", False)
check("explicit requests are unaffected by the switch", len(r["proposals"]) == 1)

print("nox: %d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
