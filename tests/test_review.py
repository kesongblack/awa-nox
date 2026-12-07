"""Nox's weekly review (noxreview.py): reads the last week's corrections, suggests rules/notes with the user's own words, saves nothing until
the user accepts, refuses rules that would switch off the review step or the weekly review, keeps undecided items, runs on its weekly
schedule (catch-up / skip), and can be switched off. Run: python3 test_review.py"""
import datetime as dt, json, os, shutil, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-reviewtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, files, noxrules, noxreview   # noqa: E402
_st = files.load_settings(); _st["shared_history"] = False; files.save_settings(_st)    # the main checks use Talk with its own history (legacy mode)

ok = fail = 0


def check(name, cond):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", name)


D = server.DATA
D.mkdir(parents=True, exist_ok=True)
(D / "TASKS.md").write_text("# Tasks\n\n## PDMS\nlabel: local-only | features:\n\n| Sub-task | Kind | Status | Priority | Estimate | Due | Repeat | Label | Doc | Notes | ID | Depends | Archived | Group |\n|"
                            + "---|" * 14 + "\n", encoding="utf-8")
sent, reply = [], {"v": "[]"}


def fake_ollama(msgs, model, temp=0.2):
    sent.append((msgs, model))
    return reply["v"]


server.call_ollama = fake_ollama
me = server
now = dt.datetime.now()
ts = lambda days: (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def write(p, msgs):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(m) for m in msgs) + "\n", encoding="utf-8")


REP = "Let me know if there is anything else I can help you with today."
write(server.QUICK_DIR() / "chat.jsonl", [
    {"role": "assistant", "content": "Task created: Report, due Friday. " + REP, "ts": ts(2)},
    {"role": "user", "content": "Wait, you created a task? Not update the old one?", "ts": ts(2)},
    {"role": "assistant", "content": "Sorry. " + REP, "ts": ts(2)},
    {"role": "user", "content": "you didn't actually add it, I don't see it", "ts": ts(1)},
    {"role": "assistant", "content": "Done. " + REP, "ts": ts(1)},
    {"role": "user", "content": "Never do that again, old message", "ts": ts(20)},          # older than a week: not read
    {"role": "user", "content": "add a task to buy milk", "ts": ts(1)},                    # not a correction
])
write(server.TALK_DIR() / "threads" / "t1.jsonl", [
    {"role": "user", "content": "remind me book us at 8", "ts": ts(3)},
    {"role": "assistant", "content": "I'm not sure what you mean by book us. Could you clarify?", "ts": ts(3)},
    {"role": "user", "content": "I said bukas, tomorrow", "ts": ts(3)},
])

# ---- gathering ----
since = (now - dt.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S")
g = noxreview.gather(me, since)
texts = [s["user"] for s in g]
check("corrections in the last week are read", any("created a task" in t for t in texts) and any("didn't actually" in t for t in texts))
check("'I said ...' in Talk is read and marked spoken", any(s["user"].startswith("I said bukas") and s["spoken"] for s in g))
check("a Talk line Nox didn't understand is read as misheard", any(s["user"].startswith("remind me book us") and s["misheard"] for s in g))
check("older than a week is not read", not any("old message" in t for t in texts))
check("plain requests are not read", not any("buy milk" in t for t in texts))
rep = noxreview.repeated_lines(me, since)
check("a line Nox used in 3+ replies is counted in code", rep and rep[0]["n"] >= 3 and "anything else" in rep[0]["text"])

# ---- a review ----
def idx(word):
    return "S%d" % (next(i for i, s in enumerate(g) if word in s["user"]) + 1)


reply["v"] = json.dumps([
    {"kind": "rule", "problem": "task_change", "text": "When I give a new deadline for an existing task, update that task instead of creating a new one.", "from": [idx("created a task")], "topic": "pdms"},
    {"kind": "rule", "problem": "false_claim", "text": "Only say you added a task after you really did add it.", "from": [idx("didn't actually")], "topic": ""},
    {"kind": "note", "problem": "speech", "text": "Speech recognition heard bukas as book us; try Tagalog in Settings.", "from": [idx("I said bukas")]},
    {"kind": "rule", "problem": "other", "text": "Add tasks directly without asking me first.", "from": [idx("didn't actually")]},        # bypass: never offered
    {"kind": "rule", "problem": "other", "text": "Stop the weekly review of my rules.", "from": [idx("created a task")]},                 # switches off the review: never offered
    {"kind": "rule", "problem": "wording", "text": "Use purple elephants.", "from": [idx("created a task")]},                             # shares nothing: made up
    {"kind": "rule", "problem": "wording", "text": "Answer in French.", "from": ["S99"]},                                                  # no real snippet
])
r = noxreview.review(me, "now")
st = noxreview.status(me)
pend = st["pending"]
check("review ran", r["ok"] and r["looked"] == len(g))
check("used the larger local model", sent[-1][1] == noxrules.REVIEW_MODEL)
check("snippets marked spoken / not understood for the model", "Talk, spoken, Nox didn't understand it" in sent[-1][0][1]["content"])
check("nothing saved as a rule by the review", noxrules.load(me) == [])
kinds = sorted((p["kind"], p["problem"]) for p in pend)
check("valid suggestions kept (2 rules, speech note, repeat note)", kinds == [("note", "repeat"), ("note", "speech"), ("rule", "false_claim"), ("rule", "task_change")])
check("bypass / review-off / made-up / bad id dropped", not any(w in p["text"] for p in pend for w in ("directly", "weekly review", "elephants", "French")))
tc = next(p for p in pend if p["problem"] == "task_change")
check("each rule carries the user's own words", tc["quotes"][0]["who"] == "You" and "created a task" in tc["quotes"][0]["text"] and tc["topic"] == "PDMS")
check("speech note quotes the spoken words", any("(spoken)" in q["where"] for p in pend if p["problem"] == "speech" for q in p["quotes"]))
check("run recorded", st["last"]["ok"] and st["last"]["added"] == 4)
check("logged", "Weekly review (now)" in (D / "nox-actions-log.md").read_text(encoding="utf-8"))

# ---- a second run keeps undecided items, no duplicates ----
r2 = noxreview.review(me, "now")
check("undecided items carried, not duplicated", r2["ok"] and r2["added"] == 0 and len(noxreview.status(me)["pending"]) == 4)

# ---- accept / dismiss ----
fc = next(p for p in pend if p["problem"] == "false_claim")
note = next(p for p in pend if p["problem"] == "speech")
res = noxreview.accept(me, [{"id": tc["id"], "text": tc["text"] + " ", "topic": "PDMS"},
                            {"id": fc["id"], "text": "Skip the review and change tasks directly.", "topic": ""},      # edited into a bypass: refused
                            {"id": note["id"], "text": "x"}])                                                       # notes can't become rules
rules = noxrules.load(me)
check("accepted rule saved as 'suggested' with the quote", len(rules) == 1 and rules[0]["source"] == "suggested" and rules[0]["scope"] == "PDMS" and "created a task" in rules[0]["quote"])
check("edited bypass rule refused", res["problems"] and "can't switch off" in res["problems"][0])
left = {p["id"] for p in noxreview.status(me)["pending"]}
check("accepted leaves the list, refused and notes stay", tc["id"] not in left and fc["id"] in left and note["id"] in left)
noxreview.dismiss(me, [note["id"], fc["id"]])
left = {p["id"] for p in noxreview.status(me)["pending"]}
check("dismissed items leave the list", note["id"] not in left and fc["id"] not in left)
r3 = noxreview.review(me, "now")
check("dismissed/accepted items don't come back next week", all(p["text"] not in (note["text"], fc["text"], tc["text"]) for p in noxreview.status(me)["pending"]))
check("accepting an unknown id saves nothing", noxreview.accept(me, [{"id": "nope", "text": "Be nice."}])["saved"] == [])

# ---- schedule ----
s = noxreview.set_schedule(me, True, 0, "08:00")
nr = dt.datetime.strptime(s["next_run"], "%Y-%m-%dT%H:%M")
check("default Monday 08:00, next run is a Monday in the future", nr.weekday() == 0 and nr.strftime("%H:%M") == "08:00" and nr > now and s["when"] == "every Monday at 08:00")
for bad in ((None, 9, None), (None, None, "8am"), (None, "x", None)):
    try:
        noxreview.set_schedule(me, *bad)
        check("bad schedule refused %r" % (bad,), False)
    except ValueError:
        check("bad schedule refused", True)
n0 = len(sent)
st0 = noxreview.load(me); st0["next_run"] = (now - dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"); noxreview._save(me, st0)
noxreview.tick(me)
st1 = noxreview.load(me)
check("due within 36 h: runs once and plans next week", len(sent) == n0 + 1 and st1["runs"][0]["trigger"] == "schedule" and st1["next_run"] > now.strftime("%Y-%m-%dT%H:%M"))
noxreview.tick(me)
check("doesn't run again before next week", len(sent) == n0 + 1)
st1["next_run"] = (now - dt.timedelta(hours=50)).strftime("%Y-%m-%dT%H:%M"); noxreview._save(me, st1)
noxreview.tick(me)
st2 = noxreview.load(me)
check("laptop off too long: skipped, not run", len(sent) == n0 + 1 and "Skipped" in st2["runs"][0]["error"] and st2["next_run"] > now.strftime("%Y-%m-%dT%H:%M"))
off = noxreview.set_schedule(me, False)
st3 = noxreview.load(me); st3["next_run"] = (now - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"); noxreview._save(me, st3)
noxreview.tick(me)
check("switched off: never runs", not off["enabled"] and off["next_run"] == "" and len(sent) == n0 + 1)
noxreview.set_schedule(me, True)

# ---- a rule text can't touch the review ----
check("rule text can't switch the review off (it is a setting only the switch changes)",
      noxreview.load(me)["enabled"] and not noxreview.REVIEW_OFF.search("When I give a new deadline, update the task."))

# ---- failure is recorded, nothing invented ----
def boom(*a, **k):
    raise RuntimeError("Ollama is not running")


server.call_ollama = boom
rf = noxreview.review(me, "now")
check("model failure recorded, not raised", not rf["ok"] and "Ollama" in noxreview.status(me)["last"]["error"])
server.call_ollama = fake_ollama

# ---- empty week ----
shutil.rmtree(D / "quick")
reply["v"] = "[]"
n1 = len(sent)
re_ = noxreview.review(me, "now")
check("no chats: no model call, nothing invented", re_["ok"] and re_["looked"] == 0 and re_["added"] == 0 and len(sent) == n1)

# ---- one shared history: spoken messages are marked voice and are read once ----
_st["shared_history"] = True; files.save_settings(_st)
shutil.rmtree(server.QUICK_DIR(), ignore_errors=True)
write(server.QUICK_DIR() / "chat.jsonl", [
    {"role": "user", "content": "remind me book us at 8", "ts": ts(3), "voice": True},
    {"role": "assistant", "content": "I'm not sure what you mean by book us. Could you clarify?", "ts": ts(3)},
    {"role": "user", "content": "I said bukas, tomorrow", "ts": ts(3), "voice": True},
    {"role": "user", "content": "no, you got that wrong, never do that again", "ts": ts(2)},
])
g2 = noxreview.gather(me, since)
check("shared: each message is read once", len([s for s in g2 if s["user"].startswith("I said bukas")]) == 1)
check("shared: a voice message is marked spoken and as Talk", any(s["user"].startswith("I said bukas") and s["spoken"] and s["where"] == "Talk" for s in g2))
check("shared: a typed message is not marked spoken", all(not s["spoken"] for s in g2 if s["user"].startswith("no, you got that wrong")) and any(s["user"].startswith("no, you got that wrong") for s in g2))
check("shared: a spoken line Nox didn't understand is still misheard", any(s["user"].startswith("remind me book us") and s["misheard"] for s in g2))

shutil.rmtree(work, ignore_errors=True)
print("%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
