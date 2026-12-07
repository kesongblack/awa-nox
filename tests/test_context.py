"""Tests for what chat can see: files attached to the conversation and notes from the rest of the topic. Run: python3 test_context.py"""
import json, os, shutil, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-ctxtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import files, server, topiccontext as tc   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

files.init(work / "data")
fdir = work / "docs"; fdir.mkdir()
files.add_folder(str(fdir))
(fdir / "budget.txt").write_text("Budget memo.\nThe regulator report is due on 15 January. Contact Maria Santos for the figures.\nTravel costs were cut by 8 percent.", encoding="utf-8")
(fdir / "contract.txt").write_text("Supplier contract renewal terms. The renewal price went up by eight percent. Penalty clause applies after 30 days.", encoding="utf-8")
big = "Intro paragraph about the warehouse.\n" + ("filler sentence about nothing in particular. " * 400) + "\nThe fire door inspection must be completed by Priya before 12 December.\n" + ("more filler text. " * 400)
(fdir / "long.txt").write_text(big, encoding="utf-8")

server.save_topics([{"name": "Work", "label": "local-only", "features": [], "tasks": []}, {"name": "Other", "label": "local-only", "features": [], "tasks": []}])
server.save_convs("Work", [{"id": "sub1", "title": "Supplier sub-task", "task_id": ""}, {"id": "sub2", "title": "Audit sub-task", "task_id": ""}])
server.write_doc("Work", "Plan", "local-only", "# Plan\nThe pilot launches in March. The audit is scheduled for April and Jon owns the audit checklist.")
server.write_doc("Other", "Secret", "local-only", "The audit password is hunter2 and the audit is scheduled for May.")
server.append_chat("Work", "user", "📁 budget.txt: when is the regulator report due?", "sub1", attach={"kind": "file", "name": "budget.txt", "path": str(fdir / "budget.txt")})
server.append_chat("Work", "assistant", "It is due on 15 January.", "sub1")
server.append_chat("Work", "user", "📁 contract.txt: summarise", "sub2", attach={"kind": "file", "name": "contract.txt", "path": str(fdir / "contract.txt")})
server.append_chat("Work", "user", "Remember that Priya handles the fire door inspection", "sub2")
server.append_chat("Work", "assistant", "Noted: Priya handles the fire door inspection.", "sub2")

reads = []
real_read = files.read_file
files.read_file = lambda p, pages="": (reads.append(p), real_read(p, pages))[1]

check("keywords drop filler words and keep the useful ones", tc.keywords("What does the file say about the regulator deadline?") == ["regulator", "deadline"] or set(tc.keywords("What does the file say about the regulator deadline?")) >= {"regulator", "deadline"})
check("a vague question has few or no keywords", tc.keywords("what is in it?") == [])
atts = tc.attachments(server, "Work")
check("attachments are found in every conversation of the topic", {(a["name"], a["conv"]) for a in atts} == {("budget.txt", "sub1"), ("contract.txt", "sub2")})
check("each knows which conversation it belongs to", {a["conv_title"] for a in atts} == {"Supplier sub-task", "Audit sub-task"})
server.append_chat("Work", "assistant", "Saved.", "general", doc={"name": "Plan", "label": "local-only"})
check("a document card in a chat also counts as attached there", any(a["kind"] == "doc" and a["name"] == "Plan" and a["conv"] == "general" for a in tc.attachments(server, "Work")))

# ---- this conversation's own files
ctx = tc.build(server, "Work", "sub1", "what does it say about travel?")
check("the file attached to this conversation is given to the model with its text", "FILES AND DOCUMENTS ATTACHED" in ctx and "=== File: budget.txt ===" in ctx and "Travel costs were cut by 8 percent" in ctx)
ctx = tc.build(server, "Work", "sub1", "what is in it?")
check("even a vague question gets the attached file (the bug: Nox could not see it)", "regulator report is due on 15 January" in ctx)
check("another conversation's file is not given in full", "Penalty clause" not in ctx)
check("nothing from another topic is ever included", "hunter2" not in tc.build(server, "Work", "sub1", "what is the audit password and when is the audit?") and "hunter2" not in tc.build(server, "Work", "general", "audit password"))

# ---- the rest of the topic
ctx = tc.build(server, "Work", "sub1", "who owns the audit checklist?")
check("the topic's documents are searched for passages that match", "[from document “Plan”]" in ctx and "Jon owns the audit checklist" in ctx)
ctx = tc.build(server, "Work", "sub1", "who handles the fire door inspection?")
check("other sub-task chats are searched too, and named", "[from the chat “Audit sub-task”]" in ctx and "Priya handles the fire door" in ctx)
ctx = tc.build(server, "Work", "sub1", "what are the contract renewal terms?")
check("a file attached in another sub-task is opened when the question names it", "[from file “contract.txt”, attached in the chat “Audit sub-task”]" in ctx and "renewal price went up" in ctx)
ctx = tc.build(server, "Work", "sub1", "what about the penalty clause?")
check("but not when only the file's text (not its name) would match (opening is slow)", "Penalty clause" not in ctx)
ctx = tc.build(server, "Work", "sub1", "zebra giraffe quantum")
check("with no match, only the attached file is added", "OTHER NOTES" not in ctx and "budget.txt" in ctx)
check("the notes say how to use them", "say where a fact came from" in tc.build(server, "Work", "sub1", "audit checklist"))
check("a conversation's own messages are not repeated as notes (they are in its history)", "[from the chat “Supplier sub-task”]" not in tc.build(server, "Work", "sub1", "regulator report"))

# ---- size and robustness
server.append_chat("Work", "user", "📁 long.txt: what is it", "sub1", attach={"kind": "file", "name": "long.txt", "path": str(fdir / "long.txt")})
ctx = tc.build(server, "Work", "sub1", "when must the fire door inspection be completed?")
check("a long file is cut to its start plus the passages that match the question", "Priya before 12 December" in ctx and "only the start and the passages" in ctx and len(ctx) < tc.OWN_TOTAL + tc.OTHER_TOTAL + 1500)
ctx2 = tc.build(server, "Work", "sub1", "what is it?")
check("the total stays within budget however many files", len(ctx2) < tc.OWN_TOTAL + tc.OTHER_TOTAL + 1500)
(fdir / "budget.txt").unlink()
ctx3 = tc.build(server, "Work", "sub1", "anything on travel?")
check("a file that has been deleted or moved is skipped quietly", "Travel costs" not in ctx3)
(fdir / "budget.txt").write_text("Budget memo. New version: the regulator report is due on 1 February.", encoding="utf-8")
ctx4 = tc.build(server, "Work", "sub1", "what is in it?")
check("a changed file is read again", "due on 1 February" in ctx4 and "15 January" not in ctx4)
n = len(reads)
tc.build(server, "Work", "sub1", "what is in it?"); tc.build(server, "Work", "sub1", "and now?")
check("an unchanged file is not opened again for every message", len(reads) == n)

# ---- recorded by the question path, and used by the chat path
seen = []
server.call_ollama = lambda msgs, model, temperature=0.2: (seen.append(msgs), "ANSWER")[1]
server.ask_file("Work", "sub2", str(fdir / "contract.txt"), "What is the penalty?", "qwen3-4b-instruct")
line = [json.loads(l) for l in server.chat_path("Work", "sub2").read_text().splitlines() if "What is the penalty" in l][0]
check("asking about a file records which file the chat is about", line["attach"]["name"] == "contract.txt" and line["attach"]["kind"] == "file")
server.ask_doc("Work", "sub2", "Plan", "when is the pilot?", "qwen3-4b-instruct")
line = [json.loads(l) for l in server.chat_path("Work", "sub2").read_text().splitlines() if "when is the pilot" in l][0]
check("asking about a document records it too", line["attach"] == {"kind": "doc", "name": "Plan"})
seen.clear()
server.ask_hermes("Work", "And what is the renewal price rise?", "qwen3-4b-instruct", "sub2")
sysmsg = seen[-1][0]["content"]
check("a plain follow-up message in the same chat now sees the file's text", "renewal price went up by eight percent" in sysmsg and "contract.txt" in sysmsg)
check("the chat's normal instructions are still there", "work assistant" in sysmsg and "topic 'Work'" in sysmsg)
seen.clear()
server.ask_hermes("Work", "who handles the fire door inspection?", "qwen3-4b-instruct", "general")
check("the General chat can use what was said in a sub-task chat", "Priya handles the fire door" in seen[-1][0]["content"])
sub = [c for c in server.load_convs("Work")]
sc = server.save_convs("Work", sub + [{"id": "t1", "title": "Task chat", "task_id": "zz"}])
server.save_topics([{"name": "Work", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "Zed task", "id": "aaaaaa"})]}, {"name": "Other", "label": "local-only", "features": [], "tasks": []}])
server.save_convs("Work", sub + [{"id": "t1", "title": "Zed task", "task_id": "aaaaaa"}])
seen.clear()
server.ask_hermes("Work", "when is the pilot launching?", "qwen3-4b-instruct", "t1")
check("a sub-task's own chat, which was limited to that sub-task, now sees the topic's documents too", "Zed task" in seen[-1][0]["content"] and "pilot launches in March" in seen[-1][0]["content"])
# the cloud route never gets it
cloud_msgs = []
server.ask_hermes("Work", "And what is the renewal price rise?", "qwen3-4b-instruct", "sub2", lambda msgs: (cloud_msgs.append(msgs), "cloud answer")[1])
check("the cloud route never receives attached files or other chats' content", "renewal price went up" not in cloud_msgs[-1][0]["content"] and "OTHER NOTES" not in cloud_msgs[-1][0]["content"])

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
