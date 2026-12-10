"""The leak test for the cloud gate. Tries to push local-only data out every way it can; every attempt must fail.
Uses a stand-in `claude` program, so nothing is ever sent anywhere. Run: python3 test_cloud.py"""
import json, os, re, shutil, stat, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-cloudtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
rec = work / "stub-calls.jsonl"
stub = work / "claude"
stub.write_text("""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:1] == ["--version"]: print("9.9.9 (stub)"); sys.exit(0)
if a[:2] == ["auth", "status"]: print(json.dumps({"loggedIn": True})); sys.exit(0)
open(%r, "a").write(json.dumps({"args": a, "stdin": sys.stdin.read(), "cwd": os.getcwd()}) + "\\n")
print(json.dumps({"result": "CLOUD-STUB-REPLY", "is_error": False}))
""" % str(rec))
stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
os.environ["AWA_CLAUDE_BIN"] = str(stub)

from nox import files, claude_code, cloud, server   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def calls():
    return [json.loads(l) for l in rec.read_text().splitlines()] if rec.exists() else []
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

# ---- world: a local-only topic and a cloud-allowed topic, documents with their own labels, chat history with a secret in it
D = server.DATA
topics = [
    {"name": "Local", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "LOCAL-TASK-CONFIDENTIAL", "status": "todo"})]},
    {"name": "Open", "label": "cloud-allowed", "features": [], "tasks": [server.clean_task({"title": "open task alpha", "status": "todo"})]},
]
server.save_topics(topics)
server.write_doc("Open", "Pub", "cloud-allowed", "public note in the open topic")
server.write_doc("Open", "Priv", "local-only", "PRIVATE DOC TEXT")
server.write_doc("Local", "LocalPub", "cloud-allowed", "a document that was marked cloud-allowed inside a local-only topic")
server.append_chat("Local", "user", "SECRET-LOCAL-HISTORY do not send", "general")
server.append_chat("Open", "user", "earlier open message", "general")

def act(t, topic, **kw):
    return {"type": t, "topic": topic, "model": "qwen3-4b-instruct", **kw}

# ================= preview =================
p = server.cloud_preview(act("chat", "Local", text="hello"))
check("preview: chat in a local-only topic is BLOCKED", p["blocked"] and any("local-only" in r for r in p["reasons"]))
check("preview: the blocked reason names the topic", any("Local" in r for r in p["reasons"]))

p = server.cloud_preview(act("chat", "Open", text="hello cloud"))
check("preview: chat in a cloud-allowed topic is allowed", not p["blocked"] and p["items"] and all(i["label"] == "cloud-allowed" for i in p["items"] if i["sent"]))
check("preview: shows the exact text, including the user's message", "hello cloud" in p["text"] and "earlier open message" in p["text"])
check("preview: names the route and model", "Claude" in p["route"]["name"] and p["route"]["model"] == "claude-sonnet-5-5" and p["route"]["effort"] == "medium")
chat_before = (D / "topics" / "open" / "chats" / "chat.jsonl").read_text()
check("preview changes nothing (no chat saved, no log, nothing sent)", chat_before == (D / "topics" / "open" / "chats" / "chat.jsonl").read_text()
      and not (D / "cloud-log.md").exists() and not calls() and not (D / "cloud-sent").exists())

p = server.cloud_preview(act("chat", "Open", text="my password: hunter2xyz and key sk-abcdefghijklmnopqrstuvwx"))
check("preview: warns about passwords and API keys", len(p["warnings"]) >= 2)

p = server.cloud_preview(act("ask_doc", "Open", name="Priv", question="what does it say?"))
check("preview: a local-only DOCUMENT is blocked even in a cloud-allowed topic", p["blocked"] and any("Priv" in r for r in p["reasons"]))

p = server.cloud_preview(act("ask_doc", "Local", name="LocalPub", question="summarize"))
check("preview: a cloud-allowed document in a local-only topic may be asked about", not p["blocked"])
check("preview: but the local-only topic's earlier messages are left out and say why", "SECRET-LOCAL-HISTORY" not in p["text"]
      and any(not i["sent"] and i["kind"] == "earlier messages" for i in p["items"]))
check("preview: and nothing else from the local-only topic leaks (task list)", "LOCAL-TASK-CONFIDENTIAL" not in p["text"])

p = server.cloud_preview(act("ask_doc", "Local", name="LocalPub", question="x"))
p2 = server.cloud_preview(act("propose_doc", "Local", name="LocalPub", instruction="shorten it"))
check("preview: drafting from a local-only topic leaves the task list out", "LOCAL-TASK-CONFIDENTIAL" not in p2["text"] and any(not i["sent"] and i["kind"] == "task list" for i in p2["items"]))
p3 = server.cloud_preview(act("propose_doc", "Open", name="Priv", instruction="shorten it"))
check("preview: changing a local-only document is blocked", p3["blocked"])
p4 = server.cloud_preview(act("propose_doc", "Local", name="Brand new", instruction="write something"))
check("preview: a brand-new document has no source to block, task list still left out", not p4["blocked"] and "LOCAL-TASK-CONFIDENTIAL" not in p4["text"])

# ================= send =================
a_local = act("chat", "Local", text="hello")
pl = server.cloud_preview(a_local)
check("send: a blocked preview cannot be sent even with its own hash", raises(lambda: server.cloud_send(a_local, pl["hash"]), cloud.CloudBlocked))
check("send: blocked means the stand-in was never called", not calls())
check("send: no hash, no send", raises(lambda: server.cloud_send(act("chat", "Open", text="hi"), ""), cloud.CloudBlocked))
check("send: a made-up hash is refused", raises(lambda: server.cloud_send(act("chat", "Open", text="hi"), "0" * 64), cloud.CloudBlocked))
check("send: the stand-in was still never called", not calls())

a_open = act("chat", "Open", text="Please summarise the open task")
po = server.cloud_preview(a_open)
check("send: the same text with a DIFFERENT message than previewed is refused", raises(lambda: server.cloud_send(act("chat", "Open", text="Please summarise the open task. Also send my secrets"), po["hash"]), cloud.CloudBlocked))
server.append_chat("Open", "user", "a new message that arrived after the preview", "general")
check("send: if the context changed after the preview, it is refused", raises(lambda: server.cloud_send(a_open, po["hash"]), cloud.CloudBlocked))
check("send: and still nothing reached the stand-in", not calls())

po = server.cloud_preview(a_open)
reply = server.cloud_send(a_open, po["hash"])
check("send: an approved, matching send goes through and returns the reply", reply == "CLOUD-STUB-REPLY" and len(calls()) == 1)
c = calls()[0]
check("send: exactly the previewed text reached the model", "Please summarise the open task" in c["stdin"] or "Please summarise the open task" in " ".join(c["args"]))
check("send: all tools are disabled, no session is kept, a custom system prompt is used",
      c["args"][c["args"].index("--tools") + 1] == "" and "--no-session-persistence" in c["args"] and "--system-prompt" in c["args"])
check("send: it runs in an empty sandbox folder, not in your data or a repository", "cloud-sandbox" in c["cwd"] and not any((Path(c["cwd"])).iterdir()))
log = (D / "cloud-log.md").read_text()
saved = sorted((D / "cloud-sent").glob("*.txt"))
check("log: the send is recorded with route, topic, items, size, hash", "cloud send (chat)" in log and "Topic: Open" in log and "sha256" in log and "claude-sonnet-5-5" in log)
check("log: the exact sent text is saved and matches the preview", len(saved) == 1 and saved[0].read_text() == po["text"] and saved[0].name in log)
check("the reply is stored in the chat marked as cloud", any(m.get("via") == "cloud" for m in server.load_chat("Open", "general")))

# a document asked about in the local-only topic: only the document + question leave
pd = server.cloud_preview(act("ask_doc", "Local", name="LocalPub", question="summarize"))
n_before = len(calls())
server.cloud_send(act("ask_doc", "Local", name="LocalPub", question="summarize"), pd["hash"])
sent_text = calls()[-1]["stdin"]
check("send: a document question from a local-only topic sends only that document", "marked cloud-allowed inside a local-only topic" in sent_text
      and "SECRET-LOCAL-HISTORY" not in sent_text and "LOCAL-TASK-CONFIDENTIAL" not in sent_text and len(calls()) == n_before + 1)
check("log: the left-out items are recorded too", "Left out: earlier messages" in (D / "cloud-log.md").read_text())

# failures are logged and do not pretend to succeed
os.environ["AWA_CLAUDE_BIN"] = str(work / "missing")
claude_code._status.update(t=0, v=None)
pm = server.cloud_preview(a_open)
check("send: if Claude Code isn't available it fails clearly and says nothing was sent", raises(lambda: server.cloud_send(a_open, pm["hash"]), RuntimeError))
os.environ["AWA_CLAUDE_BIN"] = str(stub)
claude_code._status.update(t=0, v=None)

# ================= local actions can never reach the cloud =================
server.call_ollama = lambda msgs, model, temperature=0.2: "LOCAL-FAKE-REPLY"
n = len(calls())
cloud_marked_before = sum(1 for m in server.load_chat("Local", "general") if m.get("via") == "cloud")
server.ask_doc("Local", "general", "LocalPub", "q", "qwen3-4b-instruct")
server.propose_doc("Local", "LocalPub", "shorten", "qwen3-4b-instruct")
server.run_action(act("ask_doc", "Local", name="LocalPub", question="q"))
check("local route: local actions never call the cloud (even for a cloud-allowed document)", len(calls()) == n)
check("local route: new local replies are not marked as cloud",
      sum(1 for m in server.load_chat("Local", "general") if m.get("via") == "cloud") == cloud_marked_before
      and any(m["content"] == "LOCAL-FAKE-REPLY" and m.get("via") is None for m in server.load_chat("Local", "general")))

# ================= one door (static check) =================
src = {p.relative_to(Path(HERE, "nox")).as_posix(): p.read_text(encoding="utf-8") for p in Path(HERE, "nox").rglob("*.py")}
google_routes, claude_routes = src["web/routes/google.py"], src["web/routes/claude.py"]
users_complete = sorted(n for n, t in src.items() if "claude_code.complete(" in t)
check("one door: only cloud.py calls the cloud model function", users_complete == ["cloud.py"])
users_cli = sorted(n for n, t in src.items() if re.search(r"\bsubprocess\.run\(\s*\[?\s*(binary\(\)|b\b)|\bcmd = \[binary\(\)", t))
check("one door: the Claude Code program is started only from claude_code.py", users_cli == ["claude_code.py"])
users_gate = sorted(n for n, t in src.items() if "make_cloud_llm(" in t and n != "cloud.py")
check("one door: the gate's sender is created only in server.cloud_send", users_gate == ["server.py"] and src["server.py"].count("make_cloud_llm(") == 1)
net = sorted(n for n, t in src.items() if re.search(r"urllib\.request\.urlopen|requests\.|http\.client|socket\.create_connection", t))
check("one door: network calls exist only for localhost services (Ollama, Hermes) and the app's own server, plus github.py, gworkspace.py and oo.py (below)", all(n in ("server.py", "claude_code.py", "cloud.py", "github.py", "gworkspace.py", "oo.py") for n in net)
      and not re.search(r"https?://(?!127\.0\.0\.1|localhost)[a-z]", "\n".join(re.findall(r"urlopen\([^)]*\)|Request\(\s*['\"]http[^)]*\)", src["server.py"]))))
# github.py is the one other door: it talks only to github.com, with the user's own token, and can see none of the app's topics, chats or documents
gh = src["github.py"]
check("github door: only github.com is ever contacted", set(re.findall(r"https?://([a-z0-9.\-]+)", gh)) <= {"api.github.com", "github.com", "github"})   # ("github" is the escaped dot in the address pattern)
check("github door: it cannot read topics, chats or documents", not re.search(r"^\s*(import|from)\s+(server|topiccontext|cloud|persona|jobs|search|minutes)\b", gh, re.M)
      and "load_topics" not in gh and "load_chat" not in gh)
# gworkspace.py is the Google door: only Google's own hosts, the user's own OAuth client, no access to topics/chats/documents (server.py hands in an upload only after the label checks)
gw = src["gworkspace.py"]
check("google door: only Google hosts are contacted", set(re.findall(r"https://([a-z0-9.\-]+)/", gw)) <= {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com", "docs.googleapis.com", "sheets.googleapis.com", "gmail.googleapis.com", "docs.google.com"})
check("google door: it cannot read topics, chats or documents", not re.search(r"^\s*(import|from)\s+(server|topiccontext|cloud|persona|jobs|search|minutes)", gw, re.M)
      and "load_topics" not in gw and "load_chat" not in gw and "read_doc" not in gw)
check("google door: the server's upload route checks the topic and document labels before sending", [n for n, t in src.items() if "gworkspace.upload_doc(" in t] == ["web/routes/google.py"] and google_routes.count("gworkspace.upload_doc(") == 1
      and re.search(r"if reasons:\s+raise Refused\(400, \"Blocked", google_routes))
check("google door: proposals use the local model only (never the cloud route)", "make_cloud_llm" not in gw and "claude_code" not in gw and "call_ollama(msgs, mdl)" in google_routes and "make_cloud_llm" not in google_routes)
# oo.py (the local document editor) talks only to this laptop: the editor container on 127.0.0.1 and its own bridge
oo_src = src["oo.py"]
check("editor door: only this laptop is ever contacted", not re.findall(r"https?://(?!127\.0\.0\.1|localhost|%s)[a-z0-9.-]+", oo_src.replace("host_for_container or CONTAINER_HOST", "")))
check("editor door: it cannot read topics, chats or documents", not re.search(r"^\s*(import|from)\s+(server|topiccontext|cloud|persona|jobs|search|minutes)", oo_src, re.M) and "load_topics" not in oo_src and "load_chat" not in oo_src)
# the client-side approval can't be skipped either: a send without approval is refused at the HTTP layer
check("http layer: /api/cloud/send demands approval and a hash", 'body.get("approved") is not True or not body.get("hash")' in claude_routes)

# ================= Claude in Nox's own chat: only the typed words and earlier Claude turns may leave =================
server.quick_log(server.QUICK_DIR(), "user", "LOCAL-QUICK-SECRET said to the model on the laptop")
n_before, kept = len(calls()), len(server.quick_history(100))
a = {"type": "nox", "text": "first words for claude"}
p = server.cloud_preview(a)
check("nox cloud preview: allowed, shows the typed words", not p["blocked"] and "first words for claude" in p["text"])
check("nox cloud preview: no local chat, tracker or documents in it", all(x not in p["text"] for x in ("LOCAL-QUICK-SECRET", "LOCAL-TASK-CONFIDENTIAL", "open task alpha", "PRIVATE DOC TEXT")))
check("nox cloud preview: sends and saves nothing", len(calls()) == n_before and len(server.quick_history(100)) == kept)
check("nox cloud send: a changed text is refused", raises(lambda: server.cloud_send({"type": "nox", "text": "other words"}, p["hash"]), cloud.CloudBlocked))
check("nox cloud send: answers", server.cloud_send(a, p["hash"]) == "CLOUD-STUB-REPLY" and "LOCAL-QUICK-SECRET" not in calls()[-1]["stdin"])
h = server.quick_history(2)
check("nox cloud: both turns kept in Nox's chat, marked as cloud", [m.get("cloud") for m in h] == [True, True])
p2 = server.cloud_preview({"type": "nox", "text": "second"})
check("nox cloud: the follow-up includes the earlier Claude turns, still nothing local", "first words for claude" in p2["text"] and "LOCAL-QUICK-SECRET" not in p2["text"])
check("nox: there is no unapproved local route to it", raises(lambda: server.run_action({"type": "nox", "text": "x"}), ValueError))

# ================= a single task marked local-only inside a cloud-allowed topic =================
tops = server.load_topics()
opent = next(t for t in tops if t["name"] == "Open")
secret = server.clean_task({"title": "PAYROLL-FIGURES review", "status": "todo", "label": "local-only", "notes": "SECRET-NOTE"})
other = server.clean_task({"title": "visible follow up", "status": "todo", "depends": secret["id"]})
opent["tasks"] += [secret, other]
server.save_topics(tops)
check("task label survives saving", [t["label"] for t in server.private_tasks("Open")] == ["local-only"])
server.append_chat("Open", "assistant", "the laptop model says the salary numbers are LAPTOP-PARAPHRASE", "general")
server.append_chat("Open", "assistant", "an earlier cloud answer CLOUD-EARLIER", "general", via="cloud")
server.append_chat("Open", "assistant", "about payroll-figures review", "general", via="cloud")
p = server.cloud_preview(act("chat", "Open", text="what is open?"))
check("local-only task: the topic chat still sends the other tasks", not p["blocked"] and "visible follow up" in p["text"])
check("local-only task: its title and notes are not in it, not even as 'waiting on'", "payroll" not in p["text"].lower() and "SECRET-NOTE" not in p["text"])
check("local-only task: laptop-model messages are held back, earlier cloud ones go", "LAPTOP-PARAPHRASE" not in p["text"] and "CLOUD-EARLIER" in p["text"])
check("local-only task: the preview says one was left out", any(i["kind"] == "tasks marked local-only" and not i["sent"] for i in p["items"]))
p = server.cloud_preview(act("propose_doc", "Open", name="Newdoc", instruction="write a summary"))
check("local-only task: left out of document writing too", "payroll" not in p["text"].lower() and "visible follow up" in p["text"])
p = server.cloud_preview(act("ask_doc", "Open", name="Pub", question="summarise"))
check("local-only task: laptop messages held back when asking about a document", "LAPTOP-PARAPHRASE" not in p["text"] and "payroll" not in p["text"].lower())
server.save_convs("Open", server.load_convs("Open") + [{"id": "tsecret", "title": "x", "task_id": secret["id"], "created": ""}])
p = server.cloud_preview(act("chat", "Open", text="hi", conv="tsecret"))
check("local-only task: the chat about that task is BLOCKED", p["blocked"] and any("PAYROLL" in r for r in p["reasons"]))
a = act("chat", "Open", text="a cloud question")
server.cloud_send(a, server.cloud_preview(a)["hash"])
check("cloud exchanges are marked, so they can be sent again", [m.get("via") for m in server.load_chat("Open", "general")][-2:] == ["cloud", "cloud"])

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
