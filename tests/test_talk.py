"""Tests for the hands-free voice chat back end: sentences stream out as they complete, history is saved, local model only.
Run: python3 test_talk.py"""
import os, sys, tempfile, json, threading, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-talktest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server, files, persona, topics_admin   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

# --- sentence splitting
s, rest = server.split_sentences("Hello there. How are")
check("a complete sentence is split off, the unfinished part waits", s == ["Hello there."] and rest == "How are")
s, rest = server.split_sentences("One. Two! Three? four")
check("splits on . ! ? followed by a space", s == ["One.", "Two!", "Three?"] and rest == "four")
s, rest = server.split_sentences("It costs 3.5 euros today")
check("a decimal point is not a sentence end", s == [] and rest == "It costs 3.5 euros today")
s, rest = server.split_sentences("First line\nSecond line\nthird")
check("a line break ends a sentence", s == ["First line", "Second line"] and rest == "third")
s, rest = server.split_sentences("Wait... what? ok")
check("an ellipsis and a question mark", s == ["Wait...", "what?"] and rest == "ok")

# --- what may reach the voice
c = server.speech_clean("**Bold** [bracket] (paren) `code` # head 😀 see https://x.org/a ok")
check("markdown, brackets, emoji and links never reach the speech text", not any(ch in c for ch in "*[]()`#😀") and "http" not in c and "Bold" in c and "bracket" in c)
check("whitespace is tidy", server.speech_clean("a   b \n c") == "a b c")

# --- the stream
def task(title, due):
    return {"title": title, "kind": "", "status": "todo", "priority": "high", "estimate": "", "due": due, "repeat": "", "label": "", "doc": "", "notes": "", "id": title[:4]}
server.save_topics([{"name": "Alpha", "label": "local-only", "tasks": [task("Send invoices", "2020-01-01")]},
                    {"name": "Hidden", "label": "local-only", "tasks": [task("Archived secret task", "2020-01-01")]}])
topics_admin.set_archived(server, "Hidden", True)
seen = []
def fake_stream(msgs, model, temp=0.5):
    seen.append(msgs)
    for piece in ["Do the inv", "oices first. They are **over", "due**. Then [breathe]", ". Done"]:
        yield piece
server.call_ollama_stream = fake_stream

_s = files.load_settings(); _s["shared_history"] = False; files.save_settings(_s)    # the first checks are for Talk with its OWN history (the setting turned off)
events = list(server.talk_stream("what should I do first?"))
sent = [e["sentence"] for e in events if "sentence" in e]
check("sentences come out one by one", sent == ["Do the invoices first.", "They are overdue.", "Then breathe.", "Done"])
check("the last event is done with the joined reply", events[-1].get("done") is True and events[-1]["reply"] == "Do the invoices first. They are overdue. Then breathe. Done")
check("timings are reported", events[-1]["ms"]["first_sentence"] is not None and events[-1]["ms"]["total"] >= events[-1]["ms"]["first_sentence"])
h = server.quick_history(40, server.TALK_DIR())
check("voice question and reply are saved in the Talk history", server.quick_history() == [] and not (server.QUICK_DIR() / "chat.jsonl").exists())
check("question and reply are saved in the Talk history", [m["role"] for m in h] == ["user", "assistant"] and h[0]["content"] == "what should I do first?" and h[1]["content"].startswith("Do the invoices"))
sysmsg = seen[-1][0]["content"]
check("the prompt has the tasks, the persona and the spoken style", "Send invoices" in sysmsg and "Your name is Nox" in sysmsg and "spoken conversation" in sysmsg and "no markdown" in sysmsg)
check("archived topics are left out", "Archived secret task" not in sysmsg)
list(server.talk_stream("and then?"))
check("earlier Talk messages are sent as history", any(m["content"] == "what should I do first?" for m in seen[-1]))

# --- an interruption keeps what was said
def slow_stream(msgs, model, temp=0.5):
    yield "First sentence. "
    yield "Second sentence. "
    yield "Third sentence. "
server.call_ollama_stream = slow_stream
g = server.talk_stream("interrupt me")
first = next(g)
g.close()
h = server.quick_history(40, server.TALK_DIR())
check("an aborted turn saves the part that was said, marked as cut off", h[-1]["role"] == "assistant" and h[-1]["content"].startswith("First sentence.") and h[-1]["content"].endswith("…") and "Third" not in h[-1]["content"])

# --- errors become an event, not a crash
def broken(msgs, model, temp=0.5):
    raise RuntimeError("The local model (Ollama) isn't answering (x).")
    yield ""
server.call_ollama_stream = broken
ev = list(server.talk_stream("hi"))
check("a model error is reported as an error event", ev[-1].get("error", "").startswith("The local model"))

# --- repeated phrases are dropped in the voice too
def repeat(msgs, model, temp=0.5):
    yield "Screw it, just go. Then rest."
server.call_ollama_stream = repeat
server.quick_clear()
list(server.talk_stream("hi"))      # first use stays
ev = list(server.talk_stream("hi again"))
check("an overused phrase is dropped from the spoken reply", ev[0]["sentence"] == "Just go.")

# --- no cloud path, local model only
src = Path(HERE, "nox", "server.py").read_text(encoding="utf-8")
body = src[src.index("def call_ollama_stream"):src.index("def quick_clear")]
check("the talk code never uses the cloud", "cloud" not in body.lower().replace("never", "") and "claude" not in body.lower())

# --- over HTTP: streamed lines
server.call_ollama_stream = fake_stream
from nox import web
httpd = web.Server(("127.0.0.1", 0), server.H)
if True:
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    r = urllib.request.Request("http://127.0.0.1:%d/api/talk" % port, data=json.dumps({"text": "hello"}).encode(), headers={"Content-Type": "application/json"})
    lines = [json.loads(l) for l in urllib.request.urlopen(r, timeout=20).read().decode().splitlines() if l.strip()]
    check("/api/talk streams one JSON line per sentence, then done", [("sentence" in l) for l in lines[:-1]] == [True] * (len(lines) - 1) and lines[-1].get("done") is True)
    httpd.shutdown()
# --- a new voice conversation is saved as its own thread, apart from the typed chat
saved = server.quick_clear(server.TALK_DIR())
check("clearing Talk saves it as a Talk thread and empties the Talk history", saved and server.quick_history(40, server.TALK_DIR()) == [] and (server.TALK_DIR() / "threads" / (saved + ".jsonl")).exists())

# --- one shared history (the default): typing and talking are one conversation, voice messages are marked
_s["shared_history"] = True; files.save_settings(_s)
check("shared history is the default setting when not set", (lambda d: (d.pop("shared_history", None), files.save_settings(d), files.load_settings().get("shared_history", True))[2])(files.load_settings()) is True)
check("with it on, Talk uses the typed chat's folder", server.TALK_DIR() == server.QUICK_DIR())
server.quick_clear(server.QUICK_DIR())
server.call_ollama = lambda msgs, model=None, temp=0.5: "Typed answer."
server.ask_quick("typed question")
seen.clear()
list(server.talk_stream("spoken question"))
h = server.quick_history(40)
check("typed and spoken turns are one history in order", [m["content"] for m in h][:3] == ["typed question", "Typed answer.", "spoken question"] and len(h) == 4)
check("only the spoken turns are marked as voice", [bool(m.get("voice")) for m in h] == [False, False, True, True])
check("the voice model call sees the typed turns", any("typed question" in m["content"] for m in seen[-1]))
st = server.quick_history(40, server.TALK_DIR())
check("the Talk history reads the same messages", st == h)
saved = server.quick_clear(server.TALK_DIR())
check("a new conversation from Talk saves one thread holding both kinds", saved and any(t["id"] == saved and t["count"] == 4 for t in server.quick_threads()) and [bool(m.get("voice")) for m in server.quick_thread(saved)] == [False, False, True, True])

print("\n%d passed, %d failed" % (ok, fail)); sys.exit(1 if fail else 0)
