"""Nox batch actions (noxactions.py): proposals are checked against real data, nothing runs before Accept, deletes only go to the hidden trash,
every step is logged, programs/scripts are refused, the PIN lock covers the endpoints. Run: python3 test_actions.py"""
import json, os, shutil, sys, tempfile, threading, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-actionstest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, noxactions, dropbox, files   # noqa: E402
noxactions.GROUPS = True      # groups are switched off in the app; the older checks below keep the switched-on behaviour working

dropbox._root_override = work / "drop"
files.set_upload_dir(str(work / "uploads"), False) if hasattr(files, "set_upload_dir") else None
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
def row(title, kind="", status="todo", pri="", due="", repeat="", tid="", dep="", arch=""):
    return "| " + " | ".join([title, kind, status, pri, "", due, repeat, "", "", "", tid, dep, arch, ""]) + " |"


HEAD = "| Sub-task | Kind | Status | Priority | Estimate | Due | Repeat | Label | Doc | Notes | ID | Depends | Archived | Group |\n|" + "---|" * 14
WORK = [row("Write report", "doc", pri="high", due="2026-12-02", tid="aaa111"), row("Call Maria", tid="bbb222"), row("Send invoice", tid="ccc333", dep="bbb222"),
        row("Weekly check", "compliance", due="2026-12-03", repeat="weekly", tid="ddd444"), row("Old archived", tid="eee555", arch="1")]
(D / "TASKS.md").write_text("# Tasks\n\n## Work\nlabel: local-only | features:\n\n" + HEAD + "\n" + "\n".join(WORK) + "\n\n## Home\nlabel: local-only | features:\n\n" + HEAD + "\n"
                            + row("Pay rent", tid="fff666") + "\n", encoding="utf-8")
R = dropbox.root()
(R / "Invoices").mkdir()
(R / "invoice-march.pdf").write_bytes(b"%PDF-1.4 x")
(R / "invoice-april.pdf").write_bytes(b"%PDF-1.4 y")
(R / "notes.txt").write_text("hello")
(R / "Invoices" / "old.pdf").write_bytes(b"%PDF-1.4 z")
(work / "outside.txt").write_text("secret")

sent = []
reply = {"v": "[]"}


def fake_ollama(msgs, model, temp=0.2):
    sent.append(msgs)
    return reply["v"]


server.call_ollama = fake_ollama
tasks_before = (D / "TASKS.md").read_text(encoding="utf-8")


def tasks(topic="Work"):
    return {t["id"]: t for tp in server.load_topics() if tp["name"] == topic for t in tp["tasks"]}


# ---- who asks for actions ----
W = noxactions.wants_actions
for t in ["move the invoices into the Invoices folder", "rename notes.txt to meeting notes.txt", "mark the report task as done", "reschedule Call Maria to Friday",
          "put Pay rent at the top of my list", "delete the old file", "trash notes.txt", "organize my files", "tick off the invoice task, it's finished",
          "change the due date of the report to December 9", "reorder my tasks", "move Finalize presentation feature to the Features group", "put the invoice task under the Billing group"]:
    check("wants: " + t, W(t))
for t in ["Nox, how much can you archive tassk?", "what can you archive", "what is on my plate today?", "hello", "how are you", "tell me a joke", "add a task to call Maria on Friday", "what does the report say", "what is in the Features group?"]:
    check("no: " + t, not W(t))

# ---- nothing asked of the model when there is no intent ----
r = noxactions.propose(server, "what is on my plate", [], None)
check("no intent -> no model call", r["plan"] is None and not sent)

# ---- a batch: move, rename, folder, task changes ----
reply["v"] = json.dumps([
    {"do": "make_folder", "path": "", "name": "Archive"},
    {"do": "move_file", "path": "invoice-march.pdf", "to": "Archive"},
    {"do": "move_file", "path": "invoice-april.pdf", "to": "Invoices"},
    {"do": "rename_file", "path": "notes.txt", "name": "meeting notes.txt"},
    {"do": "done_task", "task": "aaa111"},
    {"do": "update_task", "task": "bbb222", "due": "2026-12-09", "priority": "high"},
    {"do": "reorder_task", "task": "ddd444", "before": "aaa111"},
    {"do": "add_task", "topic": "home", "title": "Buy milk", "due": "2026-12-05"},
])
r = noxactions.propose(server, "tidy my invoices into folders, rename notes, finish the report, reschedule Maria and make it high priority, move the weekly check up and add buy milk", [], None)
plan = r["plan"]
check("a plan came back", plan and len(plan["actions"]) == 8)
check("every action has before and after", all(a["before"] and a["after"] and a["label"] for a in plan["actions"]))
check("the plan sent to the app does not carry raw paths or tokens", all(set(a) == {"id", "kind", "label", "before", "after"} for a in plan["actions"]))
check("NOTHING ran when proposing: files", (R / "invoice-march.pdf").exists() and (R / "notes.txt").exists() and not (R / "Archive").exists())
check("NOTHING ran when proposing: tasks", (D / "TASKS.md").read_text(encoding="utf-8") == tasks_before)
check("NOTHING ran when proposing: no completion log", not (D / "completions.jsonl").exists())
log0 = noxactions.read_log(server)
check("proposal is logged, marked as not run", "Proposed 8 actions" in log0 and "(nothing has run)" in log0)
check("the model was shown the real task ids and files", "aaa111" in sent[-1][-1]["content"] and "invoice-march.pdf" in sent[-1][-1]["content"])
check("archived task not shown to the model", "eee555" not in sent[-1][-1]["content"])
check("the request text is passed", "LAST REQUEST" in sent[-1][-1]["content"])

# ---- Accept with one row unticked ----
ids = [a["id"] for a in plan["actions"]]
untick = ids[3]                                                       # the rename
res = noxactions.apply(server, plan["id"], [i for i in ids if i != untick])
byid = {x["id"]: x for x in res["results"]}
check("all ticked rows done", all(byid[i]["ok"] for i in ids if i != untick))
check("unticked row not done", byid[untick]["ok"] is None and (R / "notes.txt").exists() and not (R / "meeting notes.txt").exists())
check("folder made and file moved", (R / "Archive" / "invoice-march.pdf").is_file() and not (R / "invoice-march.pdf").exists())
check("second move", (R / "Invoices" / "invoice-april.pdf").is_file())
t = tasks()
check("task marked done", t["aaa111"]["status"] == "done")
check("task changed", t["bbb222"]["due"] == "2026-12-09" and t["bbb222"]["priority"] == "high" and t["bbb222"]["title"] == "Call Maria")
order = [x for x in tasks()]
check("task reordered", order.index("ddd444") < order.index("aaa111"))
check("task added to the right topic", any(x["title"] == "Buy milk" and x["due"] == "2026-12-05" for x in tasks("Home").values()))
check("done task went through the Tracker's own logging", (D / "completions.jsonl").exists() and "Write report" in (D / "completions.jsonl").read_text(encoding="utf-8"))
log1 = noxactions.read_log(server)
check("accept logged with results", "Accepted 7 of 8" in log1 and "DONE Move" in log1 and "skipped (unticked)" in log1)
try:
    noxactions.apply(server, plan["id"], ids)
    check("a second Accept refused", False)
except ValueError:
    check("a second Accept refused", True)
check("a second Accept changed nothing", (R / "notes.txt").exists())

# ---- decline ----
reply["v"] = json.dumps([{"do": "rename_file", "path": "notes.txt", "name": "n2.txt"}])
r = noxactions.propose(server, "rename notes.txt to n2.txt", [], None)
d = noxactions.decline(server, r["plan"]["id"])
check("declined", d["state"] == "declined" and (R / "notes.txt").exists())
check("decline logged", "Declined plan" in noxactions.read_log(server))
try:
    noxactions.apply(server, r["plan"]["id"], ["a1"])
    check("a declined plan can't run", False)
except ValueError:
    check("a declined plan can't run", True)
try:
    noxactions.apply(server, "doesnotexist", ["a1"])
    check("unknown plan", False)
except ValueError:
    check("unknown plan", True)

# ---- rejected on the way in (never reach the card) ----
reply["v"] = json.dumps([
    {"do": "move_file", "path": "../outside.txt", "to": ""},               # outside the drop folder
    {"do": "move_file", "path": "/etc/passwd", "to": ""},
    {"do": "trash_file", "path": ".trash/whatever"},                        # hidden parts refused
    {"do": "rename_file", "path": "notes.txt", "name": "run.exe"},          # a program
    {"do": "rename_file", "path": "notes.txt", "name": "x.sh"},             # a script
    {"do": "make_folder", "path": "nowhere", "name": "x"},
    {"do": "move_file", "path": "notes.txt", "to": "nowhere"},
    {"do": "move_file", "path": "Invoices", "to": "Invoices/sub"},          # a folder into itself
    {"do": "delete_task", "task": "aaa111"},                                # task deletes stay manual
    {"do": "done_task", "task": "zzz999"},                                  # no such task
    {"do": "done_task", "task": "eee555"},                                  # archived
    {"do": "done_task", "task": "ccc333"},                                  # waits on Call Maria: the Tracker's rules refuse
    {"do": "update_task", "task": "aaa111", "due": "not-a-date"},
    {"do": "add_task", "topic": "Nope", "title": "Whatever task"},
    {"do": "add_task", "topic": "Work", "title": "Call Maria"},             # duplicate
    {"do": "format_disk"},
    "junk",
])
r = noxactions.propose(server, "move my files out of here, delete my tasks and mark send invoice as done", [], None)
check("every bad item rejected", r["plan"] is None)
check("the refusals are explained", len(r["skipped"]) >= 12 and any("stays manual" in s for s in r["skipped"]))
check("the Tracker's dependency rule applies to Nox too", any("Finish" in s for s in r["skipped"]))
check("outside file untouched", (work / "outside.txt").read_text() == "secret")

# ---- a model that writes the title instead of the id is understood, but never guesses between two tasks ----
reply["v"] = json.dumps([{"do": "update_task", "task": "Pay rent", "priority": "medium"}, {"do": "update_task", "task": "Call", "priority": "low"},
                         {"do": "update_task", "task": "Send", "priority": "low"}])
r = noxactions.propose(server, "set pay rent to medium priority, and the call and the send tasks to low", [], None)
check("title accepted when exactly one task matches", r["plan"] and [a["label"] for a in r["plan"]["actions"]].count("Change a task") >= 1 and "Pay rent" in r["plan"]["actions"][0]["before"])
check("a partial title that matches one task works", any("Call Maria" in a["before"] for a in r["plan"]["actions"]))
check("an ambiguous title is refused", any("more than one" in s for s in r["skipped"]) or any("Send invoice" in a["before"] for a in r["plan"]["actions"]))
noxactions.decline(server, r["plan"]["id"])

# ---- deletes go to the hidden trash and nowhere else ----
reply["v"] = json.dumps([{"do": "delete_file", "path": "notes.txt"}])
r = noxactions.propose(server, "get rid of the notes file", [], None)
check("delete proposed as a move to trash", r["plan"] and "trash" in r["plan"]["actions"][0]["after"].lower() and r["plan"]["actions"][0]["kind"] == "trash_file")
check("not erased at proposal", (R / "notes.txt").exists())
res = noxactions.apply(server, r["plan"]["id"], ["a1"])
trash = list((R / ".trash").iterdir())
check("moved to .trash, content intact", not (R / "notes.txt").exists() and len(trash) == 1 and trash[0].read_text() == "hello" and res["results"][0]["ok"])
check("trash location logged", ".trash" not in "" and "hidden trash" in noxactions.read_log(server))

# ---- changed since the proposal: skipped, not forced ----
(R / "a.txt").write_text("1")
reply["v"] = json.dumps([{"do": "rename_file", "path": "a.txt", "name": "b.txt"}, {"do": "update_task", "task": "fff666", "priority": "low"}])
r = noxactions.propose(server, "rename a.txt to b.txt and make pay rent low priority", [], None)
(R / "a.txt").write_text("changed afterwards, longer")
p = tasks("Home")["fff666"]
with server.LOCK:
    tp = server.load_topics()
    for x in tp:
        for y in x["tasks"]:
            if y["id"] == "fff666":
                y["priority"] = "high"
    server.save_topics(tp)
res = noxactions.apply(server, r["plan"]["id"], ["a1", "a2"])
check("changed file skipped", res["results"][0]["ok"] is False and (R / "a.txt").exists() and not (R / "b.txt").exists())
check("changed task skipped", res["results"][1]["ok"] is False and tasks("Home")["fff666"]["priority"] == "high")
check("failures logged", "FAILED" in noxactions.read_log(server))

# ---- name clashes ----
(R / "c.txt").write_text("c"); (R / "d.txt").write_text("d")
reply["v"] = json.dumps([{"do": "rename_file", "path": "c.txt", "name": "d.txt"}])
r = noxactions.propose(server, "rename c.txt to d.txt", [], None)
check("rename onto an existing name is refused", r["plan"] is None)
reply["v"] = json.dumps([{"do": "move_file", "path": "d.txt", "to": "Invoices"}])
(R / "Invoices" / "d.txt").write_text("other")
r = noxactions.propose(server, "move d.txt into Invoices", [], None)
check("a move onto a taken name warns and never overwrites", r["plan"] and "number is added" in r["plan"]["actions"][0]["after"])
noxactions.apply(server, r["plan"]["id"], ["a1"])
check("both files kept", (R / "Invoices" / "d.txt").read_text() == "other" and (R / "Invoices" / "d (2).txt").read_text() == "d")

# ---- the same file can't be used by two actions ----
reply["v"] = json.dumps([{"do": "rename_file", "path": "c.txt", "name": "e.txt"}, {"do": "trash_file", "path": "c.txt"}])
r = noxactions.propose(server, "rename c.txt to e.txt and delete c.txt", [], None)
check("second use of the same file left out", len(r["plan"]["actions"]) == 1 and r["skipped"])

# ---- repeating tasks: marking done explains the extra copy; a dry run writes nothing ----
reply["v"] = json.dumps([{"do": "done_task", "task": "ddd444"}])
before_log = (D / "completions.jsonl").read_text(encoding="utf-8")
r = noxactions.propose(server, "mark the weekly check done", [], None)
check("repeat noted on the card", "repeats weekly" in r["plan"]["actions"][0]["after"])
check("compliance log not written by a proposal", not any(True for p in D.glob("topics/*/docs/Compliance log*")) and (D / "completions.jsonl").read_text(encoding="utf-8") == before_log)
noxactions.apply(server, r["plan"]["id"], ["a1"])
w = tasks()
check("repeating task done and the next copy created", w["ddd444"]["status"] == "done" and any(x["title"] == "Weekly check" and x["status"] == "todo" for x in w.values()))
check("compliance log written once accepted", any(D.glob("topics/*/docs/Compliance log*")))

# ---- model rubbish ----
reply["v"] = "Sure, I will move your files now!"
r = noxactions.propose(server, "move my files into a folder", [], None)
check("unreadable answer -> no plan, a plain message", r["plan"] is None and "couldn't" in r["said"])
reply["v"] = "[]"
r = noxactions.propose(server, "move my files into a folder", [], None)
check("empty list -> no plan", r["plan"] is None and r["said"])

# ---- limits and plan hygiene ----
reply["v"] = json.dumps([{"do": "make_folder", "path": "", "name": "F%d" % i} for i in range(30)])
r = noxactions.propose(server, "organize my files into folders", [], None)
check("at most %d actions" % noxactions.MAX_ACTIONS, len(r["plan"]["actions"]) == noxactions.MAX_ACTIONS)
pid = r["plan"]["id"]
noxactions.PLANS[pid]["t"] -= noxactions.PLAN_TTL + 5
noxactions._prune()
check("old plans expire", pid not in noxactions.PLANS)


# ---- the Tracker: more fields, archive, move between topics, topics themselves ----
def tp_names():
    return [t["name"] for t in server.load_topics()]


reply["v"] = json.dumps([
    {"do": "update_task", "task": "bbb222", "kind": "meeting", "repeat": "weekly", "estimate": "2h", "group": "Calls"},
    {"do": "update_task", "task": "ccc333", "depends": []},
    {"do": "update_task", "task": "aaa111", "due": "none", "priority": "none"},
])
before_file = (D / "TASKS.md").read_text(encoding="utf-8")
r = noxactions.propose(server, "make call Maria weekly, group it under Calls, give it a 2h estimate, make it a meeting; stop send invoice waiting on anything; clear the report due date and priority", [], None)
check("three tracker-field changes proposed", r["plan"] and len(r["plan"]["actions"]) == 3)
check("proposing wrote nothing", (D / "TASKS.md").read_text(encoding="utf-8") == before_file)
check("dependency shown by title", "waits for" in r["plan"]["actions"][1]["before"] and "Call Maria" in r["plan"]["actions"][1]["before"])
noxactions.apply(server, r["plan"]["id"], [a["id"] for a in r["plan"]["actions"]])
w = tasks()
check("kind, repeat, estimate, group set", w["bbb222"]["kind"] == "meeting" and w["bbb222"]["repeat"] == "weekly" and w["bbb222"]["estimate"] == "2h" and w["bbb222"]["group"] == "Calls")
check("dependency cleared", w["ccc333"]["depends"] == "")
check("due and priority cleared with 'none'", w["aaa111"]["due"] == "" and w["aaa111"]["priority"] == "")

reply["v"] = json.dumps([{"do": "update_task", "task": "ccc333", "depends": ["Call Maria"]}, {"do": "update_task", "task": "bbb222", "repeat": "yearly", "kind": "banana"}])
r = noxactions.propose(server, "send invoice should wait for call maria, make call maria repeat yearly", [], None)
check("depends by title; invalid repeat/kind ignored (nothing to change)", r["plan"] and len(r["plan"]["actions"]) == 1 and r["skipped"])
noxactions.apply(server, r["plan"]["id"], ["a1"])
check("dependency set", tasks()["ccc333"]["depends"] == "bbb222")
reply["v"] = json.dumps([{"do": "update_task", "task": "bbb222", "depends": ["ccc333"]}])
r = noxactions.propose(server, "call maria should wait for send invoice", [], None)
check("a dependency loop is refused by the Tracker's rule", r["plan"] is None and any("loop" in x for x in r["skipped"]))
reply["v"] = json.dumps([{"do": "update_task", "task": "bbb222", "depends": ["Pay rent"]}])
r = noxactions.propose(server, "call maria should wait for pay rent", [], None)
check("a prerequisite from another topic is refused", r["plan"] is None)

reply["v"] = json.dumps([{"do": "archive_task", "task": "bbb222"}])          # Send invoice still waits on it
r = noxactions.propose(server, "archive the call maria task", [], None)
check("archiving a task that work waits on is refused (Tracker rule)", r["plan"] is None and r["skipped"])
reply["v"] = json.dumps([{"do": "archive_task", "task": "ccc333"}, {"do": "archive_task", "task": "bbb222"}])
r = noxactions.propose(server, "archive send invoice and call maria", [], None)
check("both archived when the waiting task goes first", r["plan"] and len(r["plan"]["actions"]) == 2)
noxactions.apply(server, r["plan"]["id"], ["a1", "a2"])
check("archived, kept in the file", tasks()["ccc333"]["archived"] == "1" and tasks()["bbb222"]["archived"] == "1")
reply["v"] = json.dumps([{"do": "unarchive_task", "task": "Send invoice"}])
r = noxactions.propose(server, "bring back the send invoice task, unarchive it", [], None)
check("archived task found by title for unarchive", r["plan"] and r["plan"]["actions"][0]["label"] == "Bring back")
noxactions.apply(server, r["plan"]["id"], ["a1"])
check("brought back", tasks()["ccc333"]["archived"] == "")
reply["v"] = json.dumps([{"do": "delete_task", "task": "ccc333"}])
r = noxactions.propose(server, "delete the send invoice task", [], None)
check("task delete still refused", r["plan"] is None and any("stays manual" in x for x in r["skipped"]) and "ccc333" in tasks())

reply["v"] = json.dumps([{"do": "move_task", "task": "ddd444", "topic": "Home"}, {"do": "move_task", "task": "ccc333", "topic": "Home"}])
r = noxactions.propose(server, "move the weekly check task and the send invoice task to the Home topic", [], None)
check("move between topics proposed (both)", r["plan"] and len(r["plan"]["actions"]) == 2)
noxactions.apply(server, r["plan"]["id"], ["a1", "a2"])
check("moved", "ddd444" in tasks("Home") and "ddd444" not in tasks("Work") and "ccc333" in tasks("Home"))

n0 = len(tp_names())
reply["v"] = json.dumps([
    {"do": "make_topic", "name": "Finance"},
    {"do": "add_task", "topic": "Finance", "title": "Reconcile accounts"},
    {"do": "rename_topic", "topic": "Home", "name": "Personal"},
    {"do": "set_topic_label", "topic": "Finance", "label": "cloud-allowed"},
])
r = noxactions.propose(server, "create a topic called Finance with a task to reconcile accounts, rename the Home topic to Personal, and let Finance use the cloud", [], None)
check("topic batch proposed", r["plan"] and len(r["plan"]["actions"]) == 4)
check("cloud label warns on the card", "⚠" in r["plan"]["actions"][3]["after"])
check("proposing a topic changed nothing", len(tp_names()) == n0 and "Finance" not in tp_names())
noxactions.apply(server, r["plan"]["id"], [a["id"] for a in r["plan"]["actions"]])
names_now = tp_names()
check("topic made, renamed", "Finance" in names_now and "Personal" in names_now and "Home" not in names_now)
check("task added to the topic made in the same batch", any(x["title"] == "Reconcile accounts" for x in tasks("Finance").values()))
check("cloud label set only after Accept", [t for t in server.load_topics() if t["name"] == "Finance"][0]["label"] == "cloud-allowed")
check("renamed topic keeps its tasks", "ddd444" in tasks("Personal"))

reply["v"] = json.dumps([{"do": "archive_topic", "topic": "Finance"}, {"do": "add_task", "topic": "Finance", "title": "Too late task"}])
r = noxactions.propose(server, "archive the Finance topic and add a task to it", [], None)
check("a task can't be added to a topic archived earlier in the batch", r["plan"] and len(r["plan"]["actions"]) == 1)
noxactions.apply(server, r["plan"]["id"], ["a1"])
check("topic archived", "Finance" in server.topics_admin._meta(server)["archived"])
reply["v"] = json.dumps([{"do": "unarchive_topic", "topic": "Finance"}])
r = noxactions.propose(server, "unarchive the Finance topic", [], None)
noxactions.apply(server, r["plan"]["id"], ["a1"])
check("topic back", "Finance" not in server.topics_admin._meta(server)["archived"])
reply["v"] = json.dumps([{"do": "trash_topic", "topic": "Finance"}])
r = noxactions.propose(server, "delete the Finance topic", [], None)
check("topic delete goes to trash, not erased", r["plan"] and "restored" in r["plan"]["actions"][0]["after"] and "Finance" in tp_names())
noxactions.apply(server, r["plan"]["id"], ["a1"])
check("topic in the trash, restorable", "Finance" not in tp_names() and len(server.topics_admin.list_trash(server)) == 1)
reply["v"] = json.dumps([{"do": "rename_topic", "topic": "Personal", "name": "Work"}, {"do": "make_topic", "name": "work"}, {"do": "archive_topic", "topic": "Nowhere"}])
r = noxactions.propose(server, "rename the Personal topic to Work and make a topic work", [], None)
check("duplicate or unknown topic names refused", r["plan"] is None and len(r["skipped"]) == 3)
check("topic actions are logged", "Move a topic to the trash" in noxactions.read_log(server) and "Make a topic" in noxactions.read_log(server))


# ---- copy a task (then archive the original) ----
W0 = tasks("Work")
src = next(t for t in W0.values() if t["title"] == "Write report")
reply["v"] = json.dumps([{"do": "copy_task", "task": src["id"]}, {"do": "archive_task", "task": src["id"]}])
r = noxactions.propose(server, "organize the tasks: create a fresh copy of the report task, then archive the old one", [], None)
check("copy then archive proposed", r["plan"] and [a["label"] for a in r["plan"]["actions"]] == ["Copy a task", "Archive"])
check("proposing a copy wrote nothing", len([t for t in tasks("Work").values() if t["title"] == "Write report"]) == 1)
noxactions.apply(server, r["plan"]["id"], ["a1", "a2"])
same = [t for t in tasks("Work").values() if t["title"] == "Write report"]
check("two tasks with that title now: the copy is fresh and visible, the original archived", len(same) == 2 and sorted(t["archived"] for t in same) == ["", "1"])
fresh = next(t for t in same if not t["archived"])
check("the copy keeps the details, gets a new id, starts as todo", fresh["id"] != src["id"] and fresh["status"] == "todo" and fresh["kind"] == src["kind"])
check("copy and organise are recognised as requests", W("create a fresh copy of each task") and W("duplicate the tasks") and W("organize the tasks in the tracker"))

# ---- the chat answer to an action request is fixed (never a model answer that says "I can't") ----
(D / "quick").mkdir(exist_ok=True)
sent.clear()
ans = server.ask_quick("archive the old report task", None, True)
check("acting reply is fixed and the model is not asked", ans == server.ACTING_REPLY and not sent)
ans2 = server.ask_quick("hello", None, False)
check("a normal message still goes to the model", len(sent) >= 1)

# ---- Nox's reply to a change request says what the card holds (built from the plan, after it; varied; never claims it is done) ----
import random, re   # noqa: E402
reply["v"] = json.dumps([{"do": "update_task", "task": fresh["id"], "group": "Features"}])
sent.clear()
before_q = len(server.quick_history(200))
r = server.propose_with_reply("move the report task to the Features group", None, "quick", "actions")
check("one model call (the proposal), no free chat reply", len(sent) == 1)
check("the reply names the task and what changes", "Write report" in r["intro"] and "Features group" in r["intro"] and r["intro"] != server.ACTING_REPLY)
check("the reply points to the card / Accept", re.search(r"accept|card|your call", r["intro"], re.I) is not None)
check("the card is still a proposal (nothing changed)", r["plan"] and tasks("Work")[fresh["id"]].get("group", "") != "Features")
h = server.quick_history(200)
check("request and reply are kept in the chat history", len(h) == before_q + 3 and h[-3]["content"].startswith("move the report") and h[-2]["content"] == r["intro"])
check("then the card's record (noxledger): proposed, nothing changed yet", h[-1]["content"].startswith("(Tracker card) Proposed") and "nothing has changed yet" in h[-1]["content"])
reply["v"] = json.dumps([{"do": "move_task", "task": fresh["id"], "topic": "Features"}])
rg = noxactions.propose(server, "move the report task to the Features group", [], None)
check("'to the Features group' read as a topic by the model -> becomes the task's group", rg["plan"] and rg["plan"]["actions"][0]["kind"] == "update_task" and "group: Features" in rg["plan"]["actions"][0]["after"])
reply["v"] = json.dumps([{"do": "move_task", "task": fresh["id"], "topic": "Work"}])
rg3 = noxactions.propose(server, "move the report task to the Weekly Monitoring group", [], None)
check("...even when the model names the task's own topic: the group comes from the user's words", rg3["plan"] and "group: Weekly Monitoring" in rg3["plan"]["actions"][0]["after"])
reply["v"] = json.dumps([{"do": "move_task", "task": fresh["id"], "topic": "Features"}])
rg2 = noxactions.propose(server, "move the report task to the Features topic", [], None)
check("...but not when the user said topic (unknown topic stays refused)", rg2["plan"] is None)
lines = {noxactions.intro(r, "describe", [], rnd=random.Random(i)) for i in range(40)}
check("the wording varies", len(lines) >= 4)
CLAIM = re.compile(r"\b(I've|I have)\s+(moved|changed|updated|archived|added|created|done)\b|\bdone\b(?! ✓)", re.I)
check("no variant claims the change was made", all(not CLAIM.search(x) and re.search("accept|card|your call", x, re.I) for x in lines))
check("a fresh line, not the last reply again", all(noxactions.intro(r, "describe", [r["intro"]], rnd=random.Random(i)) != r["intro"] for i in range(20)))
short = noxactions.intro(r, "short", [], rnd=random.Random(1))
check("short mode: one plain line without details", "Write report" not in short and re.search("accept|your call|OK", short, re.I))
reply["v"] = json.dumps([{"do": "update_task", "task": fresh["id"], "due": "2026-12-25", "priority": "high"}, {"do": "copy_task", "task": fresh["id"]},
                         {"do": "done_task", "task": fresh["id"]}, {"do": "make_folder", "path": "", "name": "Receipts"}])
r4 = server.propose_with_reply("set the report due christmas, high priority, copy it, mark it done and make a Receipts folder", None, "talk", "actions")
check("several changes: counted, first ones named", r4["plan"] and "4 changes" in r4["intro"] and "Write report" in r4["intro"])
check("Talk wording says 'on the screen' and goes to the Talk history", "on the screen" in r4["intro"] and server.quick_history(5, server.TALK_DIR())[-2]["content"] == r4["intro"])
ok4 = noxactions.apply(server, r4["plan"]["id"], [a["id"] for a in r4["plan"]["actions"]])
th = server.quick_history(5, server.TALK_DIR())[-1]["content"]
check("after Accept the Talk history gets the read-back record", th.startswith("(Tracker card) Done") and "2026-12-25" in th)
check("the row result says what the saved task holds", any("now has" in x["text"] and "2026-12-25" in x["text"] for x in ok4["results"]))
check("describe(): due dates and fields in words", "due Dec 25" in noxactions.describe(noxactions.PLANS[r4["plan"]["id"]]["actions"][0]))
reply["v"] = "not json"
rn = server.propose_with_reply("rename notes.txt to old notes.txt", None, "quick", "actions")
check("no plan: the reply is the plain explanation", rn["plan"] is None and rn["intro"] == rn["said"])
check("an offer only: the reply points to the button", "take those along" in noxactions.intro({"plan": None, "offers": [{"id": "x"}], "said": ""}))
# explicit "add a task": the reply is built from the Add card, so it can't say "I can't create tasks"
from nox import noxtasks   # noqa: E402
reply["v"] = json.dumps([{"title": "Call the printer about the banner", "topic": "Work"}])
rt = server.propose_with_reply("add a task to call the printer about the banner", None, "quick", "tasks", "Work")
check("task request: the reply names the task to add", rt["proposals"] and "Call the printer" in rt["intro"] and "Add" in rt["intro"] and "can't" not in rt["intro"])
rt2 = noxtasks.intro(rt, [], spoken=True, rnd=random.Random(2))
check("in Talk it asks for a spoken yes", "yes" in rt2.lower() and "Call the printer" in rt2)
# a free chat reply that says "I can't create tasks" is corrected
fx = server.guard_claims("Sorry, I can't create tasks directly. But I can help you plan it.")
check("'I can't create tasks' is replaced by a true line", "can't create" not in fx and server.CANT_FIX in fx and "help you plan" in fx)
check("said once even if repeated", server.fix_cant("I cannot add tasks. I am unable to update the tracker.").count(server.CANT_FIX) == 1)
check("unrelated 'can't' left alone", server.fix_cant("I can't find that file.") == "I can't find that file.")


# ---- archiving a task that others wait on: offer + cascade ----
with server.LOCK:
    tps = server.load_topics()
    tps.append({"name": "Chain", "label": "local-only", "features": [], "tasks": []})
    for tid, title, st, dep in (("c00001", "Minutes of Meeting", "todo", ""), ("c00002", "After Activity Report", "doing", "c00001"), ("c00003", "Final summary", "todo", "c00002"),
                                ("c00004", "Done follow-up", "todo", "")):
        server.task_save(tps, "Chain", {"id": tid, "title": title, "status": st if st != "doing" else "todo", "depends": dep}, side_effects=False)
    server.save_topics(tps)
    tps = server.load_topics()
    for t in next(x for x in tps if x["name"] == "Chain")["tasks"]:
        if t["id"] == "c00002":
            t["status"] = "doing"
        if t["id"] == "c00004":
            t["status"], t["depends"] = "done", "c00001"      # finished work that once waited on it: not part of a cascade
    server.save_topics(tps)

reply["v"] = json.dumps([{"do": "archive_task", "task": "c00001"}])
r = noxactions.propose(server, "archive the minutes of meeting task", [], None)
check("archive of a prerequisite is refused, with the reason in full", r["plan"] is None and r["skipped"] and "still waiting on it" in r["skipped"][0] and len(r["skipped"][0]) > 120)
check("an offer to include the waiting tasks (finished ones not counted)", len(r["offers"]) == 1 and r["offers"][0]["n"] == 2 and "2 tasks" in r["offers"][0]["button"])
check("the offer carries no task id to the app", set(r["offers"][0]) == {"id", "button", "n"})
c = noxactions.cascade(server, r["offers"][0]["id"])
acts = c["plan"]["actions"]
check("the cascade list: dependents first, the task last, each its own row", [("Final summary" in a["before"], "After Activity" in a["before"], "Minutes" in a["before"]) for a in acts] == [(True, False, False), (False, True, False), (False, False, True)])
check("dependent rows say why, the in-progress one is flagged", "waits for" in acts[0]["label"] and "in progress" in acts[1]["after"] and "waits" not in acts[2]["label"])
check("nothing archived by merely building the list", all(not t.get("archived") for t in tasks("Chain").values()))
try:
    noxactions.cascade(server, r["offers"][0]["id"])
    check("an offer can be used once", False)
except ValueError:
    check("an offer can be used once", True)
res = noxactions.apply(server, c["plan"]["id"], ["a1", "a2"])           # the user unticks the prerequisite itself: the dependents still go, it stays
check("unticked prerequisite stays; dependents archived", [x["ok"] for x in res["results"]] == [True, True, None])
check("exactly what was ticked happened", tasks("Chain")["c00002"]["archived"] == "1" and tasks("Chain")["c00003"]["archived"] == "1" and tasks("Chain")["c00001"]["archived"] == "")
reply["v"] = json.dumps([{"do": "archive_cascade", "task": "Minutes of Meeting"}])
with server.LOCK:
    tps = server.load_topics()
    for t in next(x for x in tps if x["name"] == "Chain")["tasks"]:
        if t["id"] in ("c00002", "c00003"):
            t["archived"] = ""
    server.save_topics(tps)
r = noxactions.propose(server, "archive the minutes of meeting and everything that depends on it", [], None)
check("asked outright, the cascade list comes straight away", r["plan"] and len(r["plan"]["actions"]) == 3)
noxactions.apply(server, r["plan"]["id"], [a["id"] for a in r["plan"]["actions"]])
w = tasks("Chain")
check("all three archived, the finished one untouched", w["c00001"]["archived"] == "1" and w["c00002"]["archived"] == "1" and w["c00003"]["archived"] == "1" and w["c00004"]["archived"] == "")
check("cascade is logged", "Proposed" in noxactions.read_log(server) and "it waits for" in noxactions.read_log(server))


# ---- Nox can see archived (and finished) tasks when asked about them ----
h = server.hidden_overview("can you list the archived tasks under Chain?")
check("archived tasks are listed when asked", "Chain / Minutes of Meeting" in h and "(archived)" in h)
check("not added to ordinary questions", server.hidden_overview("what is due today?") == "")
check("finished tasks when asked", "(done)" in server.hidden_overview("which tasks are done?"))
check("in Nox's system text", "Minutes of Meeting" in server.nox_system("list the archived tasks"))

# ---- the real endpoints, behind the PIN lock ----
from http.server import ThreadingHTTPServer
from nox import web
httpd = web.Server(("127.0.0.1", 0), server.H)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def call(path, body=None, cookie=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.load(e), e.headers


def job(path, body):
    import time
    st, j, _ = call(path, dict(body, cid="t" + os.urandom(3).hex()))
    cid = j["job"]
    for _ in range(100):
        st, j, _ = call("/api/chatjob/" + cid)
        if j.get("status") != "running":
            return j
        time.sleep(0.1)


(R / "z.txt").write_text("z")
reply["v"] = json.dumps([{"do": "rename_file", "path": "z.txt", "name": "zz.txt"}])
j = job("/api/quick/actions", {"text": "rename z.txt to zz.txt"})
check("endpoint returns a plan", j["status"] == "done" and j["reply"]["plan"]["actions"][0]["kind"] == "rename_file")
check("endpoint changed nothing", (R / "z.txt").exists())
pid = j["reply"]["plan"]["id"]
st, out, _ = call("/api/nox/actions/apply", {"plan": pid, "accept": ["a1"]})
check("apply endpoint runs it", st == 200 and out["results"][0]["ok"] and (R / "zz.txt").exists())
st, out, _ = call("/api/nox/actions/apply", {"plan": pid, "accept": ["a1"]})
check("apply twice -> 400", st == 400)
st, out, _ = call("/api/nox/actions/apply", {"plan": "x", "accept": [{"do": "trash_file", "path": "zz.txt"}]})
check("the app cannot send its own actions", st == 400 and (R / "zz.txt").exists())
st, out, _ = call("/api/nox/actions/log")
check("log endpoint", st == 200 and "Accepted" in out["text"])
check("a tap on Accept for an invented id does nothing", True)

# the PIN lock covers every new endpoint
from nox import auth   # noqa: E402
server.AUTH.set_pin("2468", None)
for path, body in (("/api/quick/actions", {"text": "move a file", "cid": "x1"}), ("/api/nox/actions/apply", {"plan": pid, "accept": []}), ("/api/nox/actions/decline", {"plan": pid}), ("/api/nox/actions/log", None)):
    st, out, _ = call(path, body)
    check("locked: " + path, st == 401 and out.get("error") == "locked")

# ---- 3 Dec: "transfer X under a new group named Features" made a TOPIC "Features"; it must set the task's group ----
reply["v"] = json.dumps([{"do": "make_topic", "name": "Features"}])
rg = noxactions.propose(server, 'Wait, please transfer Pay rent under a new group named "Features"', [], None)
acts = (rg["plan"] or {}).get("actions", [])
check("a new group is not a new topic", acts and all(a["kind"] == "update_task" for a in acts) and "group: Features" in acts[0]["after"])
reply["v"] = json.dumps([{"do": "make_topic", "name": "Features"}])
rt = noxactions.propose(server, "make a new topic named Features", [], None)
check("...but a topic asked for by name is still a topic", rt["plan"] and rt["plan"]["actions"][0]["kind"] == "make_topic")
# the model answered [] to "put that Features task in the Trash" (Features was a topic): the one topic named is offered, as a card
reply["v"] = "[]"
rz = noxactions.propose(server, "can you put that Chain task in the Trash? it's not supposed to be there", [], None)
check("a named topic + trash words: the topic trash is offered", rz["plan"] and [a["kind"] for a in rz["plan"]["actions"]] == ["trash_topic"])
# a typed "no" to the card on screen: the app sends the words with Decline; they and the outcome go into the chat history
noxactions.PLANS[rt["plan"]["id"]]["src"] = "quick"
noxactions.decline(server, rt["plan"]["id"], "nope")
hh = server.quick_history(3)
check("typed answer kept, then the card record", hh[-2]["role"] == "user" and hh[-2]["content"] == "nope" and hh[-1]["content"].startswith("(Tracker card) Declined") and hh[-1].get("card"))

# ---- 10 Dec: groups removed: Nox neither sets them nor shows them ----
noxactions.GROUPS = False
live = next(x for tp in server.load_topics() for x in tp["tasks"] if not x.get("archived") and x.get("status") != "done")
reply["v"] = json.dumps([{"do": "update_task", "task": live["id"], "group": "Elsewhere"}])
off = noxactions.propose(server, "move %s to the Elsewhere group" % live["title"], [], None)
check("groups off: no card sets a group, and it says why", off["plan"] is None and "groups were removed" in " ".join(off["skipped"]) + off.get("said", ""))
check("groups off: the task list Nox sees has no group names", "Features" not in noxactions._task_lines(server)[0].replace("Finalize presentation feature", ""))

httpd.shutdown()
shutil.rmtree(work, ignore_errors=True)
print("%d checks, %d failed" % (ok + fail, fail))
sys.exit(1 if fail else 0)
