"""Tests for the quick chat (the floating button): local only, its own history, tasks from all active topics, clear = move to trash.
Run: python3 test_quick.py"""
import os, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-quicktest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, files, persona, topics_admin   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

seen = []
server.call_ollama = lambda msgs, model=None, temp=0.2: (seen.append(msgs), "quick reply")[1]
def task(title, due, status="todo", pri="high"):
    return {"title": title, "kind": "", "status": status, "priority": pri, "estimate": "", "due": due, "repeat": "", "label": "", "doc": "", "notes": "", "id": title[:4]}
server.save_topics([
    {"name": "Alpha", "label": "local-only", "tasks": [task("Send invoices", "2020-01-01"), task("Old finished thing", "2020-01-01", "done")]},
    {"name": "Beta", "label": "local-only", "tasks": [task("Prepare audit pack", "2099-01-01")]},
    {"name": "Hidden", "label": "local-only", "tasks": [task("Archived secret task", "2020-01-01")]},
])
topics_admin.set_archived(server, "Hidden", True)
topics_before = server.load_topics()
def _raises(f):
    try: f(); return False
    except ValueError: return True

check("no history to begin with", server.quick_history() == [])
r = server.ask_quick("what is due?")
check("the reply is returned", r == "quick reply")
h = server.quick_history()
check("question and reply are saved in the quick history", [m["role"] for m in h] == ["user", "assistant"] and h[1]["content"] == "quick reply")
sysmsg = seen[-1][0]["content"]
check("the prompt lists tasks from both active topics", "Send invoices" in sysmsg and "Prepare audit pack" in sysmsg and "Alpha" in sysmsg and "Beta" in sysmsg)
check("archived topics and finished tasks are left out", "Archived secret task" not in sysmsg and "Old finished thing" not in sysmsg)
check("overdue comes before later tasks and today's date is given", sysmsg.index("Send invoices") < sysmsg.index("Prepare audit pack") and "Today is " in sysmsg)
check("the persona is included", "Your name is Nox" in sysmsg)
server.ask_quick("I am stressed")
check("history is sent on the next message", any(m["content"] == "what is due?" for m in seen[-1]))
check("persona mode applies (stressed = no jokes)", "The user is stressed" in seen[-1][0]["content"])
check("no topic was created or changed", server.load_topics() == topics_before and not (work / "data" / "topics" / "quick").exists())
src = Path(HERE, "nox", "server.py").read_text(encoding="utf-8")
body = src[src.index("def ask_quick"):src.index("def quick_clear")]
check("the cloud is never used by the quick chat", "cloud" not in body and "llm" not in body)
tid = server.quick_clear()
check("clear saves the chat as its own thread and starts a new one", tid and server.quick_history() == [] and len(list((work / "data" / "quick" / "threads").glob("*.jsonl"))) == 1 and not (work / "data" / "quick" / ".trash").exists())
th = server.quick_threads()
check("the saved thread is listed with a title from the first question", len(th) == 1 and th[0]["id"] == tid and th[0]["title"] == "what is due?" and th[0]["count"] == 4)
check("a saved thread can be read", [m["role"] for m in server.quick_thread(tid)] == ["user", "assistant", "user", "assistant"])
check("clearing nothing is harmless", server.quick_clear() is None)
server.ask_quick("a new question")
check("the new thread starts empty of old messages", [m["content"] for m in server.quick_history()][0] == "a new question")
check("continuing a saved thread saves the current one first", server.quick_continue(tid) is True and server.quick_history()[0]["content"] == "what is due?" and len(server.quick_threads()) == 1 and server.quick_threads()[0]["title"] == "a new question")
check("a bad or unknown thread id is refused", all(_raises(lambda x=x: server.quick_thread(x)) for x in ("", "../../etc/passwd", "nope")))
server.quick_clear()
server.ask_quick("third chat")
th = server.quick_threads()
check("threads are listed newest first", len(th) == 2 and th[0]["id"] > th[1]["id"])
old = th[1]["id"]
check("delete moves a saved thread to .trash, not erasing it", server.quick_delete(old) is True and len(server.quick_threads()) == 1 and len(list((work / "data" / "quick" / ".trash").glob("thread-*.jsonl"))) == 1)
check("a deleted thread cannot be opened", _raises(lambda: server.quick_continue(old)))
check("a bad model falls back to the default", server.ask_quick("hi", "no-such-model") == "quick reply")
print("\n%d passed, %d failed" % (ok, fail)); sys.exit(1 if fail else 0)
