"""Nox's rules (noxrules.py) and the fixes from the 3 Dec chat (fake "Task created" replies, deadline changes not recognised, a question about
what Nox did taken as a request, a repeated closing line). Run: python3 test_rules.py"""
import json, os, shutil, sys, tempfile, threading, time, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-rulestest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, noxrules, noxactions, noxtasks, persona, dropbox   # noqa: E402

dropbox._root_override = work / "drop"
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
HEAD = "| Sub-task | Kind | Status | Priority | Estimate | Due | Repeat | Label | Doc | Notes | ID | Depends | Archived | Group |\n|" + "---|" * 14


def row(title, due="", tid=""):
    return "| " + " | ".join([title, "", "todo", "", "", due, "", "", "", "", tid, "", "", ""]) + " |"


(D / "TASKS.md").write_text("# Tasks\n\n## PDMS\nlabel: local-only | features:\n\n" + HEAD + "\n" + row("Finalize presentation", "2026-12-02", "p00001") + "\n"
                            + row("Finalize testing procedures", "2026-12-02", "p00002") + "\n\n## Home\nlabel: local-only | features:\n\n" + HEAD + "\n" + row("Pay rent", tid="h00001") + "\n",
                            encoding="utf-8")
sent, reply = [], {"v": "[]"}


last_model = {"v": None}


def fake_ollama(msgs, model, temp=0.2):
    sent.append(msgs)
    last_model["v"] = model
    return reply["v"]


server.call_ollama = fake_ollama
me = server

# ---- the rules store ----
check("no rules at first", noxrules.load(me) == [])
check("with no rules, Nox is told not to invent any", "Never claim that a rule" in noxrules.prompt_block(me, "hello"))
r1 = noxrules.add(me, "  When I give a new deadline, change the existing task's due date instead of making a new task. ")
r2 = noxrules.add(me, "PDMS deadlines are at 8 pm unless I say otherwise.", "pdms")
check("rule saved, trimmed, topic name matched case-insensitively", r1["text"].startswith("When I give") and r2["scope"] == "PDMS" and len(noxrules.load(me)) == 2)
for bad, sc, why in (("", "", "empty"), ("x" * 301, "", "too long"), ("A rule", "Nope", "unknown topic"),
                     ("when i give a new deadline change the existing task's due date instead of making a new task", "", "duplicate")):
    try:
        noxrules.add(me, bad, sc)
        check("refused: " + why, False)
    except ValueError:
        check("refused: " + why, True)
b = noxrules.prompt_block(me, "what is due today?")
check("an everywhere rule is always in the prompt", "change the existing task's due date" in b)
check("a topic rule is left out when the topic is not in play", "8 pm" not in b)
check("a topic rule is in when the message names the topic", "8 pm" in noxrules.prompt_block(me, "move the pdms deadlines"))
check("a topic rule is in inside that topic's chat", "8 pm" in noxrules.prompt_block(me, "hi", "PDMS"))
check("the prompt says these are the only rules", "never invent" in b)
check("nox_system carries the rules", "change the existing task's due date" in server.nox_system("hello"))

# many rules: only the ones that fit, within the size cap
for i in range(25):
    noxrules.add(me, "Rule number %d about topic%d things only." % (i, i))
rs = noxrules.relevant(me, "tell me about topic7 things")
check("capped at %d rules" % noxrules.PROMPT_CAP, len(rs) <= noxrules.PROMPT_CAP)
check("the rule sharing words with the message wins a place", any("topic7" in r["text"] for r in rs))
for r in noxrules.load(me):
    if r["text"].startswith("Rule number"):
        noxrules.remove(me, r["id"])
check("removed", len(noxrules.load(me)) == 2)
u = noxrules.update(me, r2["id"], "PDMS deadlines are at 8 pm.", "PDMS")
check("edited", noxrules.load(me)[1]["text"] == "PDMS deadlines are at 8 pm.")
log = noxactions.read_log(me, 400)
check("adds, edits and removals are logged", "Rule added" in log and "Rule changed" in log and "Rule removed" in log)

# the proposals get the rules too
reply["v"] = json.dumps([{"do": "update_task", "task": "p00001", "due": "2026-12-08"}])
r = noxactions.propose(me, "They gave an extension until tonight at 8 for the PDMS tasks, can you revise it?", [], None)
check("the action proposal is told the user's rules", "STANDING RULES" in sent[-1][-1]["content"] and "8 pm" in sent[-1][-1]["content"])
check("a deadline extension is recognised as a change request", r["plan"] is not None)
check("the due date is the one the user said (tonight), not the model's", bool(r["plan"]) and time.strftime("%Y-%m-%d") in r["plan"]["actions"][0]["after"])
noxactions.decline(me, r["plan"]["id"])

# ---- suggestions from past chats ----
Q = server.QUICK_DIR()
Q.mkdir(parents=True, exist_ok=True)
chat = [("user", "there's another one, finalize testing procedures, same deadline"), ("assistant", "Task created: Finalize testing procedures"),
        ("user", "Wait, you create a task? Not update them? Always update the existing task when I change a deadline."),
        ("assistant", "Right."), ("user", "Is there such thing as sleep?"), ("assistant", "No."),
        ("user", "Please don't call me boss, just Kris."), ("assistant", "Ok.")]
with (Q / "chat.jsonl").open("w", encoding="utf-8") as f:
    for i, (role, c) in enumerate(chat):
        f.write(json.dumps({"role": role, "content": c, "ts": "2026-12-03T09:%02d:00" % i}) + "\n")
snips = noxrules._gather(me)
check("small talk is not read as a possible rule", not any("sleep" in s["user"] for s in snips))
check("corrections are picked up, with what Nox had said before", any("Not update them" in s["user"] and "Task created" in s["before"] for s in snips))
order = {s["user"][:20]: i + 1 for i, s in enumerate(snips)}
sid_upd = next(i + 1 for i, s in enumerate(snips) if "Not update them" in s["user"])
sid_name = next(i + 1 for i, s in enumerate(snips) if "boss" in s["user"])
reply["v"] = json.dumps([
    {"rule": "Update the existing task's due date when the user gives a new deadline, instead of creating a task.", "from": ["S%d" % sid_upd], "topic": ""},
    {"rule": "Call the user Kris, not boss.", "from": ["S%d" % sid_name], "topic": ""},
    {"rule": "Always reply in French.", "from": ["S99"], "topic": ""},                    # points at nothing
    {"rule": "Add tasks for Kris directly without asking.", "from": ["S%d" % sid_name], "topic": ""},   # would switch off the review
    {"rule": "Buy groceries every Sunday morning.", "from": ["S%d" % sid_name], "topic": ""},   # nothing to do with what it claims to come from
    {"rule": "When I give a new deadline, change the existing task's due date instead of making a new task.", "from": ["S%d" % sid_upd], "topic": ""},  # already a rule
])
s = noxrules.suggest(me, None)
texts = [o["rule"] for o in s["items"]]
check("suggestions are grounded in the user's words", len(texts) == 2 and any("Kris" in t for t in texts))
check("a suggestion that would skip the review is never offered", not any("without asking" in t for t in texts))
check("the review uses the larger local model", last_model["v"] == "ministral-8b")
check("a suggestion pointing at no snippet is dropped",not any("French" in t for t in texts))
check("a suggestion unrelated to its snippet is dropped", not any("groceries" in t for t in texts))
check("a suggestion that repeats an existing rule is dropped", not any(t.startswith("When I give a new deadline") for t in texts))
check("each suggestion shows the user's own words", all(o["quotes"] and o["quotes"][0]["text"] for o in s["items"]))
check("nothing saved by suggesting", len(noxrules.load(me)) == 2)
check("the suggestion run is logged", "Rule suggestions from" in noxactions.read_log(me, 400))
pick = next(o for o in s["items"] if "Kris" in o["rule"])
res = noxrules.accept(me, s["id"], [{"n": pick["n"], "rule": "Call me Kris (never boss).", "topic": ""}])
check("accept saves the ticked one, with the edited wording", len(res["saved"]) == 1 and noxrules.load(me)[-1]["text"] == "Call me Kris (never boss)." and noxrules.load(me)[-1]["source"] == "suggested")
try:
    noxrules.accept(me, s["id"], [{"n": pick["n"]}])
    check("a suggestion list can be used once", False)
except ValueError:
    check("a suggestion list can be used once", True)
reply["v"] = "sorry, no idea"
s2 = noxrules.suggest(me, None)
check("an unreadable answer suggests nothing, plainly", s2["items"] == [] and s2["said"])

# ---- the fixes from the 3 Dec chat ----
fake = "Task created:  \nTitle: Finalize presentation  \nTopic: PDMS  \nDue: 2026-12-08 20:00\n\nKris, you've got a new window."
check("a reply claiming 'Task created' is replaced", server.guard_claims(fake) == server.NO_CLAIM_REPLY)
check("'I've updated the tasks' is replaced", server.guard_claims("Done. I've updated the deadlines of all three.") == server.NO_CLAIM_REPLY)
check("an ordinary answer is kept", server.guard_claims("You have four tasks overdue.") == "You have four tasks overdue.")
check("talking about the user's own work is kept", server.guard_claims("You created three tasks yesterday.") == "You created three tasks yesterday.")
reply["v"] = fake
check("the quick chat never shows a fake change", "Nothing has changed" in server.ask_quick("Can you revise them to 8 pm?"))
check("a question about what Nox did is not a task request", not noxtasks.wants_task("Wait, you create a task? Not update them?"))
check("... nor a change request", not noxactions.wants_actions("Wait, you create a task? Not update them?"))
check("a real task request still is", noxtasks.wants_task("add a task to call Ana tomorrow"))
for t in ("Wipe them out. Kidding. I'm already doomed, but they allow another extension until tonight at 8. Can you revise it?",
          "move the PDMS deadlines to Friday", "change the due date of the presentation to tomorrow", "can you update them"):
    check("deadline change recognised: " + t[:40], noxactions.wants_actions(t))
check("a question about deadlines is not a change", not noxactions.wants_actions("what deadlines do I have?"))
recent = ["You have four tasks overdue.\n\nLol? You're still typing. That's the only thing that matters."]
out = persona.drop_repeated_ending("Fine, it's 8 pm tonight now.\n\nKris, you're still typing. That's the only thing that matters.", recent)
check("a repeated closing line is dropped", out == "Fine, it's 8 pm tonight now.")
check("a new closing line stays", persona.drop_repeated_ending("Done.\n\nCoffee won't fix this one.", recent).endswith("Coffee won't fix this one."))
check("a one-paragraph reply is never emptied", persona.drop_repeated_ending("You're still typing. That's the only thing that matters.", recent) != "")

# ---- bringing archived tasks back (3 Dec: the model couldn't see them, invented ids, and changed the overdue tasks instead) ----
with server.LOCK:
    tps = server.load_topics()
    for t in next(x for x in tps if x["name"] == "PDMS")["tasks"]:
        if t["id"] == "p00002":
            t["archived"], t["priority"], t["repeat"] = "1", "high", ""
    server.save_topics(tps)
msg = "Thanks! Hmm, how about reviving these archived tasks?\n- Finalize testing procedures\n\nSet the deadline to be tomorrow @ 5 PM, and repeat them weekly"
check("reviving archived tasks is recognised", noxactions.wants_actions(msg))
reply["v"] = json.dumps([{"do": "update_task", "task": "p00002", "due": "2026-12-25", "priority": "none", "repeat": "weekly"},
                         {"do": "unarchive_task", "task": "p00002"}, {"do": "unarchive_task", "task": "zz9999"}, {"do": "unarchive_task", "task": "zz9998"}])
r = noxactions.propose(me, msg, [], None)
check("the model is shown the archived tasks", "ARCHIVED TASKS" in sent[-1][-1]["content"] and "p00002" in sent[-1][-1]["content"])
acts = r["plan"]["actions"] if r["plan"] else []
check("bring back comes first, then the change", [a["kind"] for a in acts] == ["unarchive_task", "update_task"])
import datetime as _dt
tom = (_dt.date.today() + _dt.timedelta(days=1)).isoformat()
check("the change has the user's date and repeat", acts and tom in acts[1]["after"] and "weekly" in acts[1]["after"])
check("a priority the user never mentioned is not cleared", acts and "priority" not in acts[1]["after"])
check("unknown ids are named, and the same note is not repeated", any("zz9999" in s for s in r["skipped"]) and len(r["skipped"]) == len(set(r["skipped"])))
noxactions.decline(me, r["plan"]["id"])

# ---- endpoints, behind the PIN lock ----
from http.server import ThreadingHTTPServer   # noqa: E402
from nox import web
httpd = web.Server(("127.0.0.1", 0), server.H)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def call(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


st, j = call("/api/nox/rules")
check("list endpoint", st == 200 and len(j["rules"]) == 3)
st, j = call("/api/nox/rules/add", {"text": "Keep replies under three sentences.", "scope": ""})
check("add endpoint", st == 200 and j["rule"]["id"])
rid = j["rule"]["id"]
st, j = call("/api/nox/rules/add", {"text": "", "scope": ""})
check("add endpoint refuses an empty rule", st == 400 and j["error"])
st, j = call("/api/nox/rules/update", {"id": rid, "text": "Keep replies short."})
check("update endpoint", st == 200 and j["rule"]["text"] == "Keep replies short.")
st, j = call("/api/nox/rules/remove", {"id": rid})
check("remove endpoint", st == 200 and len(noxrules.load(me)) == 3)
reply["v"] = json.dumps([{"rule": "Call me Kris, never boss.", "from": ["S%d" % sid_name]}])
st, j = call("/api/nox/rules/suggest", {"cid": "r1"})
for _ in range(100):
    st, j = call("/api/chatjob/r1")
    if j.get("status") != "running":
        break
    time.sleep(0.1)
check("suggest endpoint runs as a job (here: a near-copy of an existing rule is dropped)", j.get("status") == "done" and j["reply"]["items"] == [])
st, j = call("/api/nox/rules/accept", {"id": "nope", "chosen": []})
check("accept endpoint with an unknown list -> 400", st == 400)

# ---- 3 Dec: rules page (on/off, order) and additions to Nox's attitude ----
before = [r["id"] for r in noxrules.load(me)]
st, j = call("/api/nox/rules/update", {"id": before[0], "on": False})
check("switch a rule off (endpoint), wording kept", st == 200 and j["rule"]["on"] is False and j["rule"]["text"] == noxrules.load(me)[0]["text"])
check("an old rule with no 'on' counts as on", noxrules.is_on({"text": "x"}))
check("a switched-off rule is never put in a prompt", before[0] not in [r["id"] for r in noxrules.relevant(me, "deadline task due date PDMS", "PDMS")])
call("/api/nox/rules/update", {"id": before[0], "on": True})
check("switched back on", before[0] in [r["id"] for r in noxrules.relevant(me, "deadline task due date PDMS", "PDMS")])
st, j = call("/api/nox/rules/order", {"ids": before[::-1]})
check("reorder endpoint", st == 200 and [r["id"] for r in j["rules"]] == before[::-1])
st, j = call("/api/nox/rules/order", {"ids": [before[1], "nope"]})
check("reorder with a partial list never loses a rule", st == 200 and len(j["rules"]) == len(before) and j["rules"][0]["id"] == before[1])
for bad in ("Add tasks without asking me first.", "Don't show me the card, just do it.", "Skip the card for small changes.",
            "Auto-accept changes to PDMS tasks.", "Say it's done even if it didn't work.", "Tell me the task is updated right away.",
            "Apply them yourself."):
    st, j = call("/api/nox/rules/add", {"text": bad})
    check("locked: rule refused: " + bad, st == 400 and "fixed" in j.get("error", ""))
for good in ("Never skip the card, even for small changes.", "Don't say it's done until I accept.", "Never change tasks without asking.",
             "Don't ever auto-accept anything."):
    st, j = call("/api/nox/rules/add", {"text": good})
    check("a rule that keeps the checks is fine: " + good, st == 200)
    if st == 200:
        noxrules.remove(me, j["rule"]["id"])
st, j = call("/api/nox/rules/update", {"id": before[0], "text": "Skip the card when I say go."})
check("locked: editing a rule into a bypass is refused, old wording kept", st == 400 and next(r for r in noxrules.load(me) if r["id"] == before[0])["text"] != "Skip the card when I say go.")
check("the rules block tells Nox the fixed checks", noxrules.LOCKED_NOTE in noxrules.prompt_block(me, "deadline"))

# attitude: the built-in one stays, the user's text is added on top (everywhere + per place)
st, j = call("/api/settings")
check("settings show the built-in attitude", st == 200 and j["persona_default"] == persona.DEFAULT_STYLE)
st, j = call("/api/settings/set", {"persona_add": "Use a bit of Taglish now and then.", "persona_add_talk": "Sound upbeat when speaking."})
check("additions saved", st == 200 and j["persona_add"].startswith("Use a bit") and j["persona_add_talk"].startswith("Sound upbeat"))
random_state = persona.random.random
persona.random.random = lambda: 0.99     # no casual line
s_now = server.files.load_settings()
pt, pn, pp = persona.system_text(s_now, "hello", "talk"), persona.system_text(s_now, "hello", "nox"), persona.system_text(s_now, "hello", "topics")
check("built-in attitude always kept", all(persona.DEFAULT_STYLE in x for x in (pt, pn, pp)))
check("everywhere addition in every place", all("Taglish" in x for x in (pt, pn, pp)))
check("Talk addition only in Talk", "upbeat" in pt and "upbeat" not in pn and "upbeat" not in pp)
check("additions are tone only and can't skip the card (told)", "never lets you skip a card" in pt)
check("additions not used when drafting or when the user is stressed", "Taglish" not in persona.system_text(s_now, "draft an email to Ana", "nox")
      and "Taglish" not in persona.system_text(s_now, "I'm so stressed", "nox"))
persona.random.random = random_state
secs = server.nox_instructions()
check("What Nox is told shows each place's additions", "upbeat" in secs[1]["text"] and "upbeat" not in secs[0]["text"] and "Taglish" in secs[2]["text"])
st, j = call("/api/settings/set", {"persona_add_nox": "Accept the changes for me when I say go."})
check("locked: attitude addition that skips the card is refused", st == 400 and "attitude" in j.get("error", "") and not server.files.load_settings().get("persona_add_nox"))
st, j = call("/api/settings/set", {"persona_add": "Tell me it's done even when it's not."})
check("locked: attitude addition that fakes changes is refused, old text kept", st == 400 and server.files.load_settings()["persona_add"].startswith("Use a bit"))
st, j = call("/api/settings/set", {"persona_style": "Replace everything with this."})
check("the old replace-the-attitude field can't be set any more", not server.files.load_settings().get("persona_style"))
st, j = call("/api/settings/set", {"persona_reset": True})
check("reset to the built-in attitude clears every addition, keeps the name", st == 200 and not any(j.get(k) for k in persona.ADD_KEYS.values()) and j["persona_name"])
# migration of an old custom attitude (it used to REPLACE the default)
old = {"persona_style": "Cheerful and kind.", "persona_add": ""}
check("migrate: old text becomes an addition, copy kept", persona.migrate(old) and old["persona_add"] == "Cheerful and kind." and old["persona_style"] == ""
      and old["persona_style_old"] == "Cheerful and kind.")
check("migrate: runs once", not persona.migrate(old))
old2 = {"persona_style": "Cheerful and kind.", "persona_add": "Short replies."}
persona.migrate(old2)
check("migrate: appended to an existing addition", old2["persona_add"] == "Short replies.\nCheerful and kind.")
old3 = {"persona_style": persona.DEFAULT_STYLE}
check("migrate: a copy of the default is just cleared", persona.migrate(old3) and not old3.get("persona_add") and old3["persona_style"] == "")
check("an un-migrated old text is still used (as an addition)", "Cheerful" in persona.system_text({"persona_style": "Cheerful and kind."}, "hi", "nox"))

server.AUTH.set_pin("2468", None)
for path, body in (("/api/nox/rules", None), ("/api/nox/rules/add", {"text": "x"}), ("/api/nox/rules/remove", {"id": "x"}), ("/api/nox/rules/suggest", {"cid": "z"}),
                   ("/api/nox/rules/accept", {"id": "x"}), ("/api/nox/rules/order", {"ids": []})):
    st, j = call(path, body)
    check("locked: " + path, st == 401 and j.get("error") == "locked")

# ---- 3 Dec: rules per place ("separate the rules for each tab") and the read-only "What Nox is told" ----
for r in noxrules.load(me):
    noxrules.remove(me, r["id"])
rt = noxrules.add(me, "Keep spoken answers to one sentence.", where="talk")
rn = noxrules.add(me, "Use bullet lists for summaries.", where="nox")
ra = noxrules.add(me, "Call me Kris.")
talk_rules = [r["id"] for r in noxrules.relevant(me, "hello", "", "talk")]
check("a Talk rule is used in Talk, not in the typed chat", rt["id"] in talk_rules and rn["id"] not in talk_rules and ra["id"] in talk_rules)
check("typed chat gets its own and the everywhere rules", [r["id"] for r in noxrules.relevant(me, "hello", "", "nox")] == [rn["id"], ra["id"]])
check("topic chats get only everywhere rules here", [r["id"] for r in noxrules.relevant(me, "hello", "", "topics")] == [ra["id"]])
check("proposals (no place) see every rule", len(noxrules.relevant(me, "hello")) == 3)
check("the Talk prompt carries the Talk rule", "one sentence" in server.nox_system("hello", "talk") and "one sentence" not in server.nox_system("hello", "nox"))
noxrules.update(me, rt["id"], where="")
check("a rule's place can be changed to everywhere", rt["id"] in [r["id"] for r in noxrules.relevant(me, "hello", "", "nox")])
try:
    noxrules.add(me, "Something else entirely here.", where="kitchen")
    check("an unknown place is refused", False)
except ValueError:
    check("an unknown place is refused", True)
secs = server.nox_instructions()
check("What Nox is told: every place and the fixed checks", [s["id"] for s in secs] == ["nox", "talk", "topics", "changes", "tasks", "safety"]
      and "review card" in secs[0]["text"] and "spoken conversation" in secs[1]["text"] and "JSON array" in secs[3]["text"] and "{" not in secs[3]["title"])

httpd.shutdown()
shutil.rmtree(work, ignore_errors=True)
print("%d checks, %d failed" % (ok + fail, fail))
sys.exit(1 if fail else 0)
