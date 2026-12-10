#!/usr/bin/env python3
"""AWA Stage 1 backend: static PWA + tracker (TASKS.md) + chat via Hermes.

The web server and its routes are in nox/web/ (FastAPI); this file holds what the routes do.
Binds to 127.0.0.1; reach it over `tailscale serve`.
The Hermes API key stays on this machine and is never sent to the browser.
"""
import json, os, re, secrets, shutil, subprocess, sys, threading, time, urllib.request, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
from . import files  # noqa: E402  (settings, allowed folders, editing existing files)
from . import claude_history as cc  # noqa: E402  (Stage 3: Claude Code conversations, read-only)
from . import repo as repomod  # noqa: E402  (questions about a code repository, read-only)
from . import claude_code  # noqa: E402  (Claude Code: the read-only repo question route)
from . import routing  # noqa: E402  (the user's own routing words)
from . import chatcontext  # noqa: E402  (keeps the main Nox chat small for the local model)
from . import cloud  # noqa: E402  (Stage 4: the one door for ordinary chat and document work to leave the laptop)
from . import stt  # noqa: E402  (Stage 5/6: local Whisper speech-to-text)
from . import auth  # noqa: E402  (the app PIN)
from . import noxledger  # noqa: E402  (what really happened to Nox's change cards: written into her chat history, checked before she claims a change)
from . import recpass  # noqa: E402  (a recording keeps going while the app is locked)
from . import passkey  # noqa: E402  (sign in with a passkey: fingerprint, face or screen lock)
from . import dio  # noqa: E402  (diagrams: the model describes, AWA lays out and writes a draw.io file)
from . import oo  # noqa: E402  (ONLYOFFICE editor running on this laptop: real layout editing)
from . import preview  # noqa: E402  (Office change previews and PDF export, through the real Office apps)
from . import filing  # noqa: E402  (new documents also go into Files/<workspace>/<topic>/<meeting>)
from . import filelib  # noqa: E402  (the Files page: recent files, read-only)
from . import dropbox  # noqa: E402  (the Files tab: one drop folder, nothing outside it)
from . import github  # noqa: E402  (read-only clones of GitHub repositories into the projects folder)
from . import gworkspace  # noqa: E402  (Google Drive, Docs, Sheets and Calendar: read first, changes only as proposals you accept)
from . import noxtasks  # noqa: E402  (Nox proposes tasks; you confirm)
from . import noxactions  # noqa: E402  (Nox proposes a batch of file/task actions; nothing runs until you tap Accept)
from . import noxrules  # noqa: E402  (the user's standing rules for Nox, and suggestions from past chats)
from . import noxreview  # noqa: E402  (the weekly review of Nox's chats: suggestions wait until the user accepts or dismisses them)
from . import topiccontext  # noqa: E402  (what chat can see: attached files and the rest of the topic)
from . import taskrules  # noqa: E402  (order and prerequisites of tasks)
from . import topics_admin  # noqa: E402  (rename, archive and trash topics)
from . import search  # noqa: E402  (one search box for tasks, documents and chats)
from . import minutes  # noqa: E402  (meeting minutes and action items, local)
from . import persona  # noqa: E402  (the assistant's personality, local chat only)
from . import jobs  # noqa: E402  (scheduled jobs: reports written on a schedule by the local model)
from . import speakers  # noqa: E402  (Stage 5: who said what, local)
from . import live  # noqa: E402  (Stage 5: live transcription while a meeting is being recorded)
from . import teach  # noqa: E402  (Teach Nox: rules, routing phrases and shortcut names in one store)
from . import retention
from . import venting  # noqa: E402  (the venting chat: local model only, its own folder, shared by every workspace)
from . import wsstore  # noqa: E402  (the list of workspaces)
from . import workspace  # noqa: E402  (the one place that knows where a workspace keeps its data)
WS = workspace.workspace_ctx  # WS() = the paths of the current workspace (step 1: always the one existing data folder)
DATA = Path(os.environ.get("AWA_DATA", Path.home() / "AWA-data"))
files.init(DATA)
AUTH = auth.Auth(DATA)
COOKIE = "awa_session"
PORT = int(os.environ.get("AWA_PORT", "8780"))
HERMES_URL = os.environ.get("HERMES_URL", "http://127.0.0.1:8642")
HERMES_ENV = Path.home() / ".hermes" / ".env"

COLS = ["Sub-task", "Kind", "Status", "Priority", "Estimate", "Due", "Repeat", "Label", "Doc", "Notes", "ID", "Depends", "Archived", "Group"]
FIELDS = ["title", "kind", "status", "priority", "estimate", "due", "repeat", "label", "doc", "notes", "id", "depends", "archived", "group"]
STATUS = ["todo", "doing", "waiting", "done"]
PRIORITY = ["high", "medium", "low", ""]
KIND = ["dev", "meeting", "doc", "compliance", ""]
LOCK = threading.Lock()


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "topic"


def hermes_key():
    try:
        for line in HERMES_ENV.read_text().splitlines():
            if line.startswith("API_SERVER_KEY="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


# ---------- TASKS.md ----------
def esc(v):
    return str(v or "").replace("|", "\\|").replace("\n", " ").strip()


def unesc(v):
    return v.replace("\\|", "|").strip()


def split_row(line):
    parts = re.split(r"(?<!\\)\|", line.strip())
    if parts and parts[0].strip() == "":
        parts = parts[1:]
    if parts and parts[-1].strip() == "":
        parts = parts[:-1]
    return [unesc(p) for p in parts]


def parse_tasks(text):
    topics, cur = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = {"name": line[3:].strip(), "label": "local-only", "features": [], "tasks": []}
            topics.append(cur)
        elif cur is not None and line.lower().startswith("label:"):
            m = re.match(r"label:\s*([^|]*)(?:\|\s*features:\s*(.*))?", line, re.I)
            if m:
                cur["label"] = (m.group(1).strip() or "local-only")
                cur["features"] = [f.strip() for f in (m.group(2) or "").split(",") if f.strip()]
        elif cur is not None and line.startswith("|"):
            cells = split_row(line)
            if not cells or cells[0] == "Sub-task" or set("".join(cells)) <= set("-: "):
                continue
            cells += [""] * (len(FIELDS) - len(cells))
            t = dict(zip(FIELDS, cells[: len(FIELDS)]))
            if not t["id"]:
                t["id"] = secrets.token_hex(3)
            cur["tasks"].append(t)
    return topics


def render_tasks(topics):
    out = ["# Tasks", ""]
    for tp in topics:
        out.append(f"## {tp['name']}")
        feats = ", ".join(tp.get("features", []))
        out.append(f"label: {tp.get('label') or 'local-only'} | features: {feats}")
        out.append("")
        out.append("| " + " | ".join(COLS) + " |")
        out.append("|" + "|".join(["---"] * len(COLS)) + "|")
        for t in tp["tasks"]:
            out.append("| " + " | ".join(esc(t.get(f, "")) for f in FIELDS) + " |")
        out.append("")
    return "\n".join(out)


def load_topics():
    p = WS().tasks_file()
    if not p.exists():
        return []
    return parse_tasks(p.read_text(encoding="utf-8"))


def save_topics(topics):
    w = WS()
    w.data.mkdir(parents=True, exist_ok=True)
    p = w.tasks_file()
    if p.exists():
        w.tasks_prev().write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = w.tasks_tmp()
    tmp.write_text(render_tasks(topics), encoding="utf-8")
    os.replace(tmp, p)
    for tp in topics:
        w.chats_dir(slug(tp["name"])).mkdir(parents=True, exist_ok=True)


def clean_task(t):
    out = {f: str(t.get(f, "") or "").strip() for f in FIELDS}
    if out["status"] not in STATUS:
        out["status"] = "todo"
    if out["priority"] not in PRIORITY:
        out["priority"] = ""
    if out["kind"] not in KIND:
        out["kind"] = ""
    if not out["id"]:
        out["id"] = secrets.token_hex(3)
    out["group"] = re.sub(r"\s+", " ", re.sub(r"[|\n\r]", " ", out["group"])).strip()[:40]     # a label to gather tasks under one heading
    out["archived"] = "1" if out["archived"] in ("1", "true", "True", "yes") else ""     # an archived task is hidden but kept
    out["depends"] = ",".join(dict.fromkeys(i for i in re.split(r"[,\s]+", out["depends"]) if re.fullmatch(r"[0-9a-f]{3,12}", i)))   # ids of tasks that must be done first
    return out


def task_save(topics, topic_name, raw, side_effects=True):
    """Create or update one task in `topics` (the list is changed in place; the caller saves it). The ONE place the rules live, so the Tracker
    and Nox's accepted actions behave the same: prerequisites/loops, completion log, compliance log, and the next copy of a repeating task."""
    tp = next(t for t in topics if t["name"] == topic_name)
    t = clean_task(raw)
    old = next((x for x in tp["tasks"] if x["id"] == t["id"]), None)
    taskrules.check_update(tp, old, t)     # prerequisites and loops (raises a plain-language error)
    if old is None:
        tp["tasks"].append(t)
        return t
    became_done = old["status"] != "done" and t["status"] == "done"
    old.update(t)
    if became_done and side_effects:       # (side_effects=False: a dry run on a scratch copy, which must write nothing)
        completions_log(topic_name, t)
    if became_done and side_effects and (t["repeat"] or t["kind"] == "compliance"):
        compliance_log(topic_name, t)   # an audit trail: when each recurring/compliance task was completed
    if became_done and t["repeat"]:
        nd = next_due(t["due"], t["repeat"])
        if nd:
            nt = dict(t, id=secrets.token_hex(3), status="todo", due=nd)
            tp["tasks"].append(nt)
    return t


def next_due(due, repeat):
    import datetime as dt
    try:
        d = dt.date.fromisoformat(due)
    except ValueError:
        d = dt.date.today()
    step = {"daily": 1, "weekly": 7, "monthly": 30}.get(repeat.lower())
    if not step:
        return None
    d += dt.timedelta(days=step)
    while d < dt.date.today():  # missed days do not pile up
        d += dt.timedelta(days=step)
    return d.isoformat()


# ---------- Hermes ----------
def hermes_ok():
    try:
        with urllib.request.urlopen(HERMES_URL + "/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_hermes():
    if hermes_ok():
        return True
    subprocess.Popen(["hermes", "gateway", "run", "--quiet"], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(40):
        time.sleep(1)
        if hermes_ok():
            return True
    return False


# Each topic has a "general" conversation (chats/chat.jsonl) plus any number of others, for example one per
# task (chats/chat-<id>.jsonl). Keeping them apart keeps each conversation short and focused, which is
# faster on a small local model and gives better answers than one long mixed chat.
GENERAL = "general"


def chats_dir(topic):
    d = WS().chats_dir(slug(topic))
    d.mkdir(parents=True, exist_ok=True)
    return d


def conv_id(conv):
    c = re.sub(r"[^a-z0-9]", "", str(conv or "").lower())[:16]
    return c or GENERAL


def chat_path(topic, conv=None):
    c = conv_id(conv)
    return chats_dir(topic) / ("chat.jsonl" if c == GENERAL else "chat-%s.jsonl" % c)


def load_convs(topic):
    p = chats_dir(topic) / "convs.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save_convs(topic, convs):
    p = chats_dir(topic) / "convs.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(convs, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def list_convs(topic):
    out = []
    for c in [{"id": GENERAL, "title": "General", "task_id": ""}] + load_convs(topic):
        p = chat_path(topic, c["id"])
        n, last = 0, ""
        if p.exists():
            lines = [l for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
            n = len(lines)
            if lines:
                try:
                    last = json.loads(lines[-1]).get("ts", "")
                except ValueError:
                    pass
        out.append({**c, "count": n, "last": last or c.get("created", "")})
    return out


def load_chat(topic, conv=None):
    p = chat_path(topic, conv)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def append_chat(topic, role, content, conv=None, **extra):
    if cloud.is_dry():  # a preview must never change anything
        return
    with chat_path(topic, conv).open("a", encoding="utf-8") as f:
        f.write(json.dumps({"role": role, "content": content, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **extra}) + "\n")


# Local models offered in the app. The key is a Hermes api_server model_route alias (config.yaml).
MODELS = [
    {"id": "qwen3-4b-instruct", "label": "Qwen3 4B (fast)", "where": "local", "ollama": "qwen3:4b-instruct"},
    {"id": "ministral-8b", "label": "Ministral 8B (slower)", "where": "local", "ollama": "ministral-3:8b-instruct-2512-q4_K_M", "vision": True},
]
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")


# How much the local model can read at once. The default size keeps the whole model on the graphics card, which makes it about
# 15 times faster than the 64K size we used for Hermes (at 64K only half of it fits on the card). Longer prompts get a bigger window.
NUM_CTX = int(os.environ.get("AWA_NUM_CTX", "16384"))
CTX_STEPS = (16384, 24576, 32768)


def ctx_for(msgs):
    """The smallest window that holds the prompt (estimated generously) plus room for the answer."""
    need = sum(len(m["content"]) for m in msgs) / 3.0 + 1200
    for c in CTX_STEPS:
        if c >= NUM_CTX and need <= c:
            return c
    raise RuntimeError("That is too much text for the local model to read at once. Try a shorter document or a narrower question.")


def call_ollama(msgs, model_alias, temperature=0.2):
    """Plain text-in, text-out call to the local model: no agent, no tools, cannot touch files.
    Used for chat, document questions and drafting, and scheduled jobs."""
    m = next((x for x in MODELS if x["id"] == model_alias), MODELS[0])
    req = urllib.request.Request(
        OLLAMA_URL + "/api/chat",
        data=json.dumps({"model": m["ollama"], "messages": msgs, "stream": False, "options": {"num_ctx": ctx_for(msgs), "temperature": temperature}}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.load(r)["message"]["content"]
    except urllib.error.HTTPError as e:
        raise RuntimeError("Model error %s: %s" % (e.code, e.read()[:300].decode("utf-8", "replace")))
    except urllib.error.URLError as e:
        raise RuntimeError("The local model isn't answering (%s). Is Ollama running in Ubuntu?" % str(e.reason)[:80])


def call_ollama_vision(question, jpeg_bytes, model_alias="ministral-8b"):
    """Asks the local vision model about one picture. The model is only kept loaded for 30 seconds afterwards, so the chat model gets the graphics card back."""
    import base64
    m = next((x for x in MODELS if x["id"] == model_alias), None)
    if m is None or not m.get("vision"):
        raise RuntimeError("That model can't look at pictures. Choose Ministral 8B.")
    req = urllib.request.Request(
        OLLAMA_URL + "/api/chat",
        data=json.dumps({"model": m["ollama"], "stream": False, "keep_alive": "30s", "options": {"num_ctx": 8192, "temperature": 0.2},
                         "messages": [{"role": "system", "content": "You describe and answer questions about a picture the user shows you. Say only what you can actually see; if something is unclear, say so. Be concise."},
                                      {"role": "user", "content": question, "images": [base64.b64encode(jpeg_bytes).decode("ascii")]}]}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.load(r)["message"]["content"]
    except urllib.error.HTTPError as e:
        raise RuntimeError("Model error %s: %s" % (e.code, e.read()[:300].decode("utf-8", "replace")))
    except urllib.error.URLError as e:
        raise RuntimeError("The local model isn't answering (%s)." % str(e.reason)[:80])


def ask_image(topic, conv, path, question, model="ministral-8b"):
    """A question about a picture, answered by the local vision model (nothing leaves the laptop, whatever the Cloud switch says)."""
    import tempfile
    from . import docreader
    rp = files.inside_roots(path)
    if not docreader.is_image(rp):
        raise ValueError("That isn't a picture.")
    tmp = Path(tempfile.mkdtemp(prefix="awa-vision-", dir=str(DATA)))
    try:
        docreader.thumbnail(rp, tmp / "p.jpg")
        append_chat(topic, "user", "🖼 %s (looked at by the local vision model): %s" % (rp.name, question), conv)
        reply = call_ollama_vision(question, (tmp / "p.jpg").read_bytes(), "ministral-8b").strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    reply += "\n\n(Described by the local vision model. It can misread details, so check anything important.)"
    append_chat(topic, "assistant", reply, conv)
    return reply


def topic_label(topic):
    tp = next((t for t in load_topics() if t["name"] == topic), None)
    return (tp or {}).get("label") or "local-only"


# ---- tasks marked local-only: never part of anything sent to the cloud, even from a cloud-allowed topic ----
def private_tasks(topic):
    tp = next((t for t in load_topics() if t["name"] == topic), None)
    return [t for t in (tp or {}).get("tasks", []) if t.get("label") == "local-only"]


def cloud_safe_history(topic, msgs):
    """Earlier chat messages that may go to the cloud. While a topic has a local-only task, the model on the laptop may have talked about it,
    so only the messages that were themselves exchanged with the cloud are sent, and none that name such a task."""
    private = private_tasks(topic)
    if not private:
        return msgs
    names = [t["title"].lower() for t in private if t.get("title")]
    return [m for m in msgs if m.get("via") in ("cloud", "claude-code") and not any(n in str(m.get("content", "")).lower() for n in names)]


def ask_hermes(topic, text, model=None, conv=None, llm=None):
    """Main chat. llm=None: the local model, called directly (Hermes is no longer in this path). llm=function: the cloud route, which only the gate in cloud.py provides."""
    model = model if model in {m["id"] for m in MODELS} else MODELS[0]["id"]
    tp = next((t for t in load_topics() if t["name"] == topic), None)
    if tp is None:
        raise ValueError("unknown topic")
    if llm:
        cloud.note("topic chat (messages and task list)", topic, tp.get("label"))
    meta = next((c for c in load_convs(topic) if c["id"] == conv_id(conv)), None)
    task = next((t for t in tp["tasks"] if meta and meta.get("task_id") and t["id"] == meta["task_id"]), None)
    private = {t["id"] for t in private_tasks(topic)} if llm else set()      # left out of the cloud route only
    if llm and task and task["id"] in private:
        cloud.note("task", task["title"], "local-only")                          # a chat about that task: the whole send is refused
    elif llm and private:
        cloud.note("tasks marked local-only", "%d in this topic" % len(private), "local-only", sent=False, why="marked local-only")
    if task:  # a conversation about one task only sees that task: small, focused context
        det = "; ".join(f"{k}: {task[k]}" for k in ("status", "priority", "estimate", "due", "repeat", "doc", "notes") if task.get(k))
        system = (f"You are the user's work assistant. This conversation is about one task, '{task['title']}', "
                  f"in the topic '{topic}'. Details: {det or 'none'}. Be concise and practical.")
    else:
        def waits(t):
            names = [b["title"] for b in taskrules.blockers(tp, t) if b["id"] not in private]
            return " [waiting on: " + ", ".join(names) + "]" if names else ""
        tasks = "\n".join(f"- [{t['status']}] {t['title']} (due {t['due'] or 'n/a'}, {t['priority'] or 'no'} priority)" + waits(t)
                          for t in tp["tasks"] if not t.get("archived") and t["id"] not in private) or "(no tasks yet)"
        system = (f"You are the user's work assistant, helping with the topic '{topic}'. "
                  f"Be concise and practical. Current tasks:\n{tasks}")
    if not llm:      # the files attached to this chat, and what the topic's other documents and chats say about the question (local model only)
        try:
            shared = topiccontext.build(sys.modules[__name__], topic, conv, text)
        except Exception:
            shared = ""
        if shared:
            system += "\n\n" + shared
    if not llm:  # the user's standing rules (everywhere, and this topic's): local chat only
        system += noxrules.prompt_block(sys.modules[__name__], text, topic, "topics")
    if not llm:  # personality: local chat only, never the cloud route, documents or reports
        extra = persona.system_text(files.load_settings(), text, "topics")
        if extra:
            system = system + "\n\n" + extra + " Never let the personality make an answer less accurate or less useful. Do not mention earlier messages unless the user's message needs them."
    earlier = load_chat(topic, conv)
    if llm:
        earlier = cloud_safe_history(topic, earlier)
    history = [{"role": m["role"], "content": m["content"]} for m in earlier][-20:]
    msgs = [{"role": "system", "content": system}] + history + [{"role": "user", "content": text}]
    append_chat(topic, "user", text, conv, **({"via": "cloud"} if llm else {}))  # saved at once, so a slow or failed reply never loses the question
    reply = llm(msgs) if llm else call_ollama(msgs, model, 0.5)
    if not llm and extra:
        reply = persona.clean_reply(reply, text, [m["content"] for m in history if m["role"] == "assistant"])
    if not llm:
        reply = guard_claims(reply)
    append_chat(topic, "assistant", reply, conv, **({"via": "cloud"} if llm else {}))
    return reply


# ---- Quick chat: Nox's own chat. No topic needed; the local model (Claude only through the cloud gate, see ask_quick_cloud); its own history file. ----
QUICK_DIR = lambda: WS().quick_dir()
def TALK_DIR():
    """Voice conversations (the Talk screen) use the SAME history as the typed quick chat (setting shared_history, on by default), so one conversation
    carries across typing and talking; messages spoken by voice are marked. Off: Talk keeps its own history, apart from the typed chat."""
    return QUICK_DIR() if files.load_settings().get("shared_history", True) else WS().quick_dir() / "talk"



def quick_history(n=40, d=None):
    p = (d or QUICK_DIR()) / "chat.jsonl"
    if not p.exists():
        return []
    out = []
    for l in p.read_text(encoding="utf-8").splitlines():
        try:
            m = json.loads(l)
            out.append(dict({"role": m["role"], "content": m["content"], "ts": m.get("ts", "")}, **({"card": True} if m.get("card") else {}), **({"voice": True} if m.get("voice") else {}), **({"cloud": True} if m.get("cloud") else {})))
        except (ValueError, KeyError):
            pass
    return out[-n:]


def quick_overview(today=None, cap=40):
    """Open tasks across the active topics, overdue and due-today first: small, so the local model keeps up."""
    today = today or time.strftime("%Y-%m-%d")
    arch = set(topics_admin._meta(sys.modules[__name__])["archived"])
    rows = []
    for tp in load_topics():
        if tp["name"] in arch:
            continue
        for t in tp["tasks"]:
            if t.get("status") != "done" and not t.get("archived"):
                rows.append((t.get("due") or "9999-99-99", tp["name"], t))
    rows.sort(key=lambda r: (r[0], r[1]))
    def when(d):
        return " (OVERDUE)" if d and d < today else " (TODAY)" if d == today else ""
    def line(tp, t):
        bits = ["- %s / %s%s [%s] due %s%s, %s priority" % (tp, ("%s / " % t["group"]) if noxactions._group(t) else "", t["title"], t["status"],
                                                          t.get("due") or "n/a", when(t.get("due")), t.get("priority") or "no")]
        if t.get("repeat"):
            bits.append("repeats %s" % t["repeat"])
        if t.get("kind"):
            bits.append("type %s" % t["kind"])
        if t.get("notes"):
            bits.append("notes: %s" % re.sub(r"\s+", " ", t["notes"])[:160])
        if t.get("doc"):
            bits.append("document: %s" % t["doc"])
        return "; ".join(bits)
    lines = [line(tp, t) for _, tp, t in rows[:cap]]
    more = len(rows) - cap
    return "Today is %s. %sOpen tasks (topic / task; earliest due first):\n%s%s" % (today, calendar_line(today), "\n".join(lines) or "(none)", "\n(+%d more)" % more if more > 0 else "") + recurring_overview(today)


def calendar_line(today):
    """"Today is Monday. Coming days: Tue 2026-12-01, ..." so the small model never has to work out what 'next Friday' is."""
    import datetime
    try:
        d = datetime.date.fromisoformat(today)
    except ValueError:
        return ""
    days = ", ".join((d + datetime.timedelta(days=i)).strftime("%a %Y-%m-%d") for i in range(1, 8))
    return "(%s.) The next seven days are: %s. A weekday name means the first such day in that list. " % (d.strftime("%A"), days)


def recurring_overview(today, cap=15):
    """Repeating and compliance items with their next due date and when they were last completed (so "when is the next report due?" has an answer)."""
    last = {}
    try:
        for l in WS().completions().read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            last[(r["topic"], r["title"])] = r["ts"][:10]
    except (OSError, ValueError, KeyError):
        pass
    arch = set(topics_admin._meta(sys.modules[__name__])["archived"])
    rows = []
    for tp in load_topics():
        if tp["name"] in arch:
            continue
        for t in tp["tasks"]:
            if (t.get("repeat") or t.get("kind") == "compliance") and t.get("status") != "done" and not t.get("archived"):
                rows.append("- %s / %s: %s; next due %s; last completed %s" % (tp["name"], t["title"], ("repeats " + t["repeat"]) if t.get("repeat") else "compliance item (no repeat set)",
                                                                              t.get("due") or "n/a", last.get((tp["name"], t["title"]), "not recorded")))
    return ("\nRecurring and compliance items:\n" + "\n".join(rows[:cap])) if rows else ""


NOX_RULES = ("\nBe concise and practical. In this Tracker a topic holds tasks directly: there are no groups or sub-tasks (if the user says \"sub-task\" they "
             "mean a task). The user calls topics by their short names (the letters in brackets). If a task is in the lists above, it exists: never say you "
             "can't find it; if you are unsure which one is meant, ask which of the listed ones.Changes to the tracker and to files are made through a review card the app shows next to your reply: when the user asks you to add or create a task, or to move, rename, delete, complete, reschedule or reorder "
             "tasks or files, say you will put the changes up for them to review and accept. Never say you can't add or change tasks (you can, through that card), and never say it is already done. "
             "Never write 'Task created', 'Task updated' or anything else that claims a change was made, and never list made-up tasks with new dates. "
             "When asked what you can do: add tasks; change a task's title, due date, priority, status, notes, type, repeat, estimate or prerequisites; mark done; "
             "archive or bring back tasks; reorder tasks; move a task to another topic; make, rename, archive or trash topics and change a topic's cloud label; "
             "and move, rename, make folders for, or trash files in the Files folder. You cannot delete tasks for good. Every change is shown for the user to accept first. Use the lists above and any passages below to answer questions about tasks, deadlines and reports; if they do not "
             "contain the answer, say you could not find it instead of guessing. Lines in the conversation that start with '(Tracker card)' are the app's record of each card: "
             "only a '(Tracker card) Done' line means the Tracker changed, and only as that line says. Never say a task was changed, updated, moved or set unless such a line says so; "
             "never show a list of tasks with new dates that no Done line backs; if the user wants a correction, say you will put a new card up.")


def hidden_overview(text, cap=40):
    """Archived (and, when asked, finished) tasks are left out of the normal overview to keep it small. When the question is about them, they are added,
    per topic, so "which tasks are archived under PDMS?" has an answer."""
    t = (text or "").lower()
    want_arch = bool(re.search(r"\b(archiv\w*|hidden|put away)\b", t))
    want_done = bool(re.search(r"\b(done|finished|completed|closed|ticked)\b", t))
    if not (want_arch or want_done):
        return ""
    arch_topics = set(topics_admin._meta(sys.modules[__name__])["archived"])
    out = []
    for tp in load_topics():
        rows = []
        for x in tp["tasks"]:
            if want_arch and x.get("archived"):
                rows.append("- %s / %s [%s] (archived)" % (tp["name"], x["title"], x["status"]))
            elif want_done and x.get("status") == "done" and not x.get("archived"):
                rows.append("- %s / %s (done)" % (tp["name"], x["title"]))
        if rows:
            out.append(("(topic archived) " if tp["name"] in arch_topics else "") + "\n".join(rows))
    lines = "\n".join(out).splitlines()
    more = len(lines) - cap
    head = "\nArchived tasks (hidden in the Tracker but kept)" if want_arch and not want_done else "\nArchived and finished tasks" if want_arch else "\nFinished tasks"
    return "%s:\n%s%s" % (head, "\n".join(lines[:cap]) or "(none)", "\n(+%d more)" % more if more > 0 else "")


def named_overview(text, cap=8, recent=()):
    """The tasks the message names, looked up in CODE (any wording that shares a distinctive title word), with topic, group and state, archived
    and finished ones too. 3 Dec: asked about "the Finalize presentation feature task under Weekly Monitoring of the PDMS", the 4B model said
    it couldn't find it although it was in the list (the list had no groups then, and the user said "PDMS" for the full topic name)."""
    arch_topics = set(topics_admin._meta(sys.modules[__name__])["archived"])
    alltasks = [(tp["name"], x) for tp in load_topics() for x in tp["tasks"]]
    skip = noxactions._names(sys.modules[__name__])
    hits = noxledger.named_tasks(text, [x for _, x in alltasks], skip)
    for prev in ([] if hits else recent):      # "It should still be under PDMS": the task the user named just before
        hits = noxledger.named_tasks(prev, [x for _, x in alltasks], skip)
        if hits:
            break
    rows = []
    for tp, x in alltasks:
        if x["id"] in hits:
            state = ", ".join(s for s in [x.get("status") or "todo", "archived" if x.get("archived") else "", "topic archived" if tp in arch_topics else "",
                                          ("due " + x["due"]) if x.get("due") else ""] if s)
            where = (", group “%s”" % x["group"]) if noxactions._group(x) else ""
            rows.append("- “%s”: topic “%s”%s (%s)" % (x["title"], tp, where, state))
    if not rows or len(rows) > cap:
        return ""
    return ("\nTasks the message names (looked up in the Tracker; they exist exactly as listed here, even if the user words them differently, calls "
            "a task a \"sub-task\", or uses a topic's short name such as the letters in brackets; never say you can't find them):\n" + "\n".join(rows))


def nox_system(text, where="nox"):
    """What Nox knows when answering: today's date, the tracker (with repeats, types, notes), recurring items, and the passages from the
    documents, attached files and chats of every topic that match the question."""
    try:
        recent = [m["content"] for m in quick_history(8, TALK_DIR() if where == "talk" else QUICK_DIR()) if m["role"] == "user"][::-1][:2]
    except Exception:
        recent = []
    system = ("You are the user's work assistant. " + quick_overview() + hidden_overview(text) + named_overview(text, recent=recent) + NOX_RULES
              + noxrules.prompt_block(sys.modules[__name__], text, "", where))
    try:
        shared = topiccontext.build_global(sys.modules[__name__], text)
    except Exception:
        shared = ""
    return system + ("\n\n" + shared if shared else "")


def nox_instructions():
    """Read-only view of Nox's built-in instructions, per place, for Settings. The parts filled in for each message (tasks, documents, your rules)
    are shown as [placeholders]. Nothing here can be edited: changing them is a code change, and the safety checks live in code, not in these texts."""
    import collections
    from . import noxtasks
    today = time.strftime("%Y-%m-%d")
    wd = time.strftime("%A")
    topics = ", ".join(t["name"] for t in load_topics())
    fill = lambda tpl, **kw: tpl.format_map(collections.defaultdict(lambda: "…", dict(today=today, weekday=wd, topics=topics, default="(the current topic)", **kw)))
    st = files.load_settings()

    def pers(where):
        p = persona.system_text(st, "", where)
        return (p + " Never let the personality make an answer less accurate or less useful.") if p else "(personality switched off in Settings)"
    base = ("You are the user's work assistant. [The open tasks, overdue and due today first; recurring items; archived or finished tasks when asked]"
            + NOX_RULES + "\n[Your rules that fit the message: Everywhere rules plus the ones for this place and topic]"
            + "\n\n[Passages from your documents, files and chats that match the message]\n\n")
    return [
        {"id": "nox", "title": "Nox chat (typed)", "text": base + pers("nox"),
         "note": "Then the last 12 messages of the chat, with the app's card records added as notes Nox can't imitate."},
        {"id": "talk", "title": "Talk (voice)", "text": base + pers("talk") + TALK_STYLE, "note": "Same as the typed chat, plus the spoken style at the end."},
        {"id": "topics", "title": "Topic chats", "text": ("You are the user's work assistant, helping with the topic '[topic]'. Be concise and practical. Current tasks:\n[the topic's tasks]"
                                                       "\n\n[Files attached to the chat and passages from the topic]\n[Your rules for Everywhere, Topic chats and this topic]\n\n" + pers("topics")),
         "note": "A chat about one task only sees that task."},
        {"id": "changes", "title": "Change cards (what to change in tasks, topics, files)", "text": fill(noxactions.PROMPT, cap=noxactions.MAX_ACTIONS),
         "note": "The answer is only a list. Every item is checked against the real Tracker and files, rebuilt from them, and shown on a card; nothing runs until you accept."},
        {"id": "tasks", "title": "New-task cards", "text": fill(noxtasks.PROMPT) + "\n\n--- noticing tasks in ordinary chat ---\n" + fill(noxtasks.AUTO_PROMPT, cap=noxtasks.AUTO_MAX),
         "note": "Dates and priority are worked out in code from your own words, not taken from the model."},
        {"id": "safety", "title": "Fixed checks (in code, not instructions; no rule can change them)", "text": "\n".join([
            "- Nothing in the Tracker or the Files folder changes until you tap Accept on a card (or type a plain yes to the card on screen in the typed chat).",
            "- Tasks are never deleted by Nox; files only go to the Files folder's hidden trash; topics only to the topic trash (restorable).",
            "- A reply that claims a change the Tracker doesn't show, or says Nox can't change the Tracker, is replaced with the truth.",
            "- After Accept, every changed task is read back from the saved Tracker and the card says what it now holds.",
            "- Local-only topics and documents never go to the cloud; the cloud route needs its own preview and approval.",
            "- A suggested rule that would skip the review is never offered.",
            "- A rule or an addition to Nox's attitude that asks her to skip the card or Accept, or to say a change happened when it didn't, is refused when you save it."]), "note": ""},
    ]


DIAGRAM_PROMPT = ("You turn a description into a diagram. Reply with ONLY one JSON object, nothing else, in this form:\n"
                  '{"title": "short title", "direction": "TB" or "LR", "nodes": [{"id": "a", "label": "short text", "shape": "start|end|process|decision|data|document"}], '
                  '"edges": [{"from": "a", "to": "b", "label": "optional, e.g. yes or no"}], "lanes": [{"name": "who does it", "nodes": ["a"]}]}\n'
                  "Rules: ids are short letters or words without spaces. A decision has two or more arrows leaving it, each labelled (yes/no or the choice). "
                  "Use lanes ONLY when the description says who does each step; put every node in exactly one lane. Keep labels under 6 words. "
                  "Use only steps and people the description mentions; do not invent any. At most 25 nodes.")


def make_diagram(topic, conv, name, description, model=None):
    """Asks the local model for a description of the diagram, then writes a draw.io file into the topic's folder and records it in the chat."""
    model = model if model in {m["id"] for m in MODELS} else MODELS[0]["id"]
    name = safe_name(name or "Diagram")[:60] or "Diagram"
    raw = call_ollama([{"role": "system", "content": DIAGRAM_PROMPT}, {"role": "user", "content": description}], model, 0.2)
    spec = dio.clean_spec(dio.parse_spec(raw))
    xml = dio.to_drawio(spec, name)
    d = filing.upload_folder(WS(), topic) or files.upload_dir()
    target, n = d / (name + ".drawio"), 1
    while target.exists():
        n += 1
        target = d / ("%s (%d).drawio" % (name, n))
    target.write_text(xml, encoding="utf-8")
    append_chat(topic, "user", "🧩 %s: %s" % (name, description), conv)
    summary = "Drew “%s”: %d shapes, %d arrows%s." % (target.stem, len(spec["nodes"]), len(spec["edges"]), (", %d lanes" % len(spec["lanes"])) if spec["lanes"] else "")
    append_chat(topic, "assistant", summary, conv, file={"path": str(target), "name": target.name})
    return {"path": str(target), "name": target.name, "summary": summary}


# The chat model cannot change anything, yet a small model sometimes writes "Task created: ..." with invented dates. Such a reply is replaced:
# it would make the user believe the tracker changed.
_CLAIM = re.compile(r"(?im)^\W*(sub-?)?tasks?\s+(created|updated|added|archived|moved|renamed|rescheduled|completed|deleted)\b"
                    r"|\bI(?:'ve|’ve| have| just)\s+(created|added|updated|moved|renamed|archived|marked|changed|rescheduled|deleted|trashed|revised|extended)\s+(the\s+|a\s+|your\s+|those\s+|them|it|all\b|\d)")
NO_CLAIM_REPLY = ("I haven't changed anything: I can't edit the tracker from a plain chat reply. Tell me what to change, for example "
                  "“move the deadlines of the PDMS tasks to today 8 pm”, and I'll put the exact changes up for you to accept.")


# ...and the opposite mistake: "I can't create tasks" said right above the card that adds it. That sentence is swapped for a true one.
_CANT = re.compile(r"[^.!?\n]*\bI\s*(?:can't|can’t|cannot|can\s+not|am\s+not\s+able\s+to|'m\s+not\s+able\s+to|’m\s+not\s+able\s+to|am\s+unable\s+to|don't\s+have\s+the\s+ability\s+to|do\s+not\s+have\s+the\s+ability\s+to)"
                   r"\s+(?:directly\s+|actually\s+|personally\s+)?(?:create|add|make|set\s+up|update|edit|change|modify|manage|access)\b[^.!?\n]*\b(?:tasks?|tracker|to-?dos?|reminders?|deadlines?)\b[^.!?\n]*[.!?]?", re.I)
CANT_FIX = "I can put that on a card for you to accept, and nothing changes until you do."


def fix_cant(reply):
    out, n = _CANT.subn(" " + CANT_FIX, reply or "")
    if n > 1:      # say it once
        first = out.find(CANT_FIX) + len(CANT_FIX)
        out = out[:first] + out[first:].replace(" " + CANT_FIX, "")
    return re.sub(r"\s{2,}", " ", out).strip() if n else reply


def guard_claims(reply, hist=None):
    """A reply that claims a change is replaced: by noxledger's record of what the last card really did when there is one (2026-12-03: Nox said
    "the Ozamiz CPS memo deadline is updated to Monday" after Kris had DECLINED the card), else by NO_CLAIM_REPLY. "I can't create tasks" is fixed."""
    if _CLAIM.search(reply or ""):
        return noxledger.guard(reply, hist) if hist is not None else NO_CLAIM_REPLY
    reply = fix_cant(reply)
    return noxledger.guard(reply, hist) if hist is not None else reply     # (topic chats: hist None, no cards there)


# A plain chat reply has no card. 3 Dec: asked "It's under Weekly Monitoring of the PDMS tho?", the chat model wrote "I'll move it to a new task
# named Features" and a home-made "Proposed: 🡺 Move ..." block, and no card came. The fake block is cut, and a promise gets the way to a real card.
_FAKE_CARD = re.compile(r"(?im)^[ \t]*(?:\**\s*(?:proposed|proposal|card|changes?)\s*\**\s*:|[🡺➜➡→⇒]).*(?:\n.*)*")
_PROMISE = re.compile(r"\bI(?:'ll|’ll| will| am going to|'m going to)\s+(?:now\s+|go\s+ahead\s+and\s+)?(move|put|change|update|add|rename|archive|set|transfer|reschedule|mark)\b", re.I)
NO_CARD_YET = "There's no card for that yet: say the change as a request, for example “move (task) to the (name) topic”, and the card will come up for you to accept."


def no_fake_card(reply):
    out = _FAKE_CARD.sub("", reply or "").strip()
    if _PROMISE.search(out):     # ...and any "a change card will be shown" (none will) gives way to the true line
        out = re.sub(r"[^.!?\n]*\b(cards?|review\s+and\s+accept)\b[^.!?\n]*[.!?]?", "", out, flags=re.I).strip()
        out = (out + " " + NO_CARD_YET).strip()
    return out or reply


ACTING_REPLY = "Let me put that together. You'll get a list of the exact changes to review and accept, and nothing happens until you do."   # (older app pages only)


def quick_log(d, role, content):
    d.mkdir(parents=True, exist_ok=True)
    with (d / "chat.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"role": role, "content": content, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")


def propose_with_reply(text, model, where, kind, topic="", auto=False):
    """A change request in Nox's chat ("quick") or Talk ("talk"): the review card is built FIRST, then Nox's reply is written from what the card
    really holds ("I'll move “X” to the Features group once you tap Accept"), so it can never say she can't do it or that it is already done.
    No model reply is generated for these messages. Both lines go into that chat's history. kind = "actions" (change card) or "tasks" (Add card)."""
    d = TALK_DIR() if where == "talk" else QUICK_DIR()
    hist = quick_history(10, d)
    recent = [m["content"] for m in quick_history(20, d) if m["role"] == "assistant"]
    quick_log(d, "user", text)
    try:
        if kind == "tasks":
            r = noxtasks.propose(sys.modules[__name__], text, hist, model, topic, auto)
            line = noxtasks.intro(r, recent, spoken=(where == "talk"))
        else:
            r = noxactions.propose(sys.modules[__name__], text, hist, model)
            pid = (r.get("plan") or {}).get("id")
            if pid in noxactions.PLANS:
                noxactions.PLANS[pid]["src"] = where        # Accept/Decline write their outcome into this chat's history
            mode = files.load_settings().get("nox_change_intro", "describe")
            line = noxactions.intro(r, mode if mode in noxactions.INTRO_MODES else "describe", recent, spoken=(where == "talk"))
    except Exception as e:
        quick_log(d, "assistant", "I couldn't put that list together: %s" % e)
        raise
    if kind == "actions":     # a time of day the Tracker can't store ("tomorrow at 8 pm") is said, not silently dropped
        notes = ((r.get("plan") or {}).get("notes") or [])
        line = (line + " " + " ".join(notes)).strip() if notes else line
    quick_log(d, "assistant", line)
    if kind == "actions":     # the app's record of the card, for the chat model and for "did it change?" (noxledger)
        pl = noxactions.PLANS.get((r.get("plan") or {}).get("id") or "")
        noxledger.note(sys.modules[__name__], where, noxledger.proposed_text(pl["actions"], pl.get("notes", [])) if pl
                       else "No card: I couldn't build a change from that, so nothing changed.")
    elif r.get("proposals"):  # an Add card is a card too: a correction right after it ("No, it's not in RITC, it should be under PDMS") goes back
        # to a card, not to the chat model, which once answered it with "I couldn't find that task" (3 Dec)
        noxledger.note(sys.modules[__name__], where, "Proposed, waiting for your Add; nothing has changed yet: add " + "; ".join(
            "“%s” in %s" % (p.get("title", ""), p.get("topic", "")) for p in r["proposals"][:6]))
    return dict(r, intro=line)


_FOLD_LOCK = threading.Lock()


def chat_messages(system, hist, text, d, kind, model):
    """The prompt for the main Nox chat (typed or Talk): the system text, the recent turns that fit a budget, the user's message.
    Older turns are folded into a short note in the background (chatcontext.py). Switch off with the setting compact_chat = false."""
    recent = hist[-12:]
    if not files.load_settings().get("compact_chat", True):
        msgs = [{"role": "system", "content": system}] + noxledger.for_model(recent) + [{"role": "user", "content": text}]
        return msgs, []
    kept, aside = chatcontext.fit(recent)
    aside = list(hist[:-12]) + aside          # everything the model no longer sees
    msgs = [{"role": "system", "content": system}]
    note = chatcontext.summary_message(d)
    if note:
        msgs.append({"role": note["role"], "content": note["content"]})   # the model gets role + content only; the privacy label stays on our side
    msgs += noxledger.for_model(kept) + [{"role": "user", "content": text}]
    try:
        ctx = ctx_for(msgs)
    except RuntimeError:
        ctx = None
    chatcontext.record_usage(d, kind, msgs, ctx, len(aside))
    return msgs, aside


def fold_in_background(d, aside, model):
    """After the reply is sent: fold the turns the model no longer sees into the note (one at a time; a failure keeps the old note)."""
    if not aside or not files.load_settings().get("compact_chat", True):
        return
    def run():
        if not _FOLD_LOCK.acquire(blocking=False):
            return
        try:
            chatcontext.fold(d, aside, lambda m: call_ollama(m, model, 0.2))
        finally:
            _FOLD_LOCK.release()
    threading.Thread(target=workspace.carry(run), daemon=True).start()


def ask_quick(text, model=None, acting=False):
    model = model if model in {m["id"] for m in MODELS} else MODELS[0]["id"]
    system = nox_system(text)
    extra = persona.system_text(files.load_settings(), text, "nox")
    if extra:
        system += "\n\n" + extra + " Never let the personality make an answer less accurate or less useful. Do not mention earlier messages unless the user's message needs them."
    hist = quick_history(20)   # the last 12 (as many as fit the budget) go to the model; all 20 are checked for overused phrases
    msgs, aside = chat_messages(system, hist, text, QUICK_DIR(), "quick", model)
    QUICK_DIR().mkdir(parents=True, exist_ok=True)
    def add(role, content):
        with (QUICK_DIR() / "chat.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"role": role, "content": content, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")
    add("user", text)
    if acting:       # a request to change tasks/topics/files: the answer is the review card, so no model reply that could say "I can't"
        add("assistant", ACTING_REPLY)
        return ACTING_REPLY
    reply = call_ollama(msgs, model, 0.5)
    if extra:
        reply = persona.clean_reply(reply, text, [m["content"] for m in hist if m["role"] == "assistant"])
    reply = no_fake_card(guard_claims(reply, hist))      # (typed chat only: a plain reply has no card)
    add("assistant", reply)
    fold_in_background(QUICK_DIR(), aside, model)
    return reply


# ---- Talk (hands-free voice): the same context as the quick chat, but the reply is streamed sentence by sentence, in a spoken style ----
TALK_STYLE = (" This is a spoken conversation. Reply in one to three short spoken sentences. No lists, no markdown, no emoji, no brackets. "
              "Write numbers and dates the way you would say them aloud.")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")


def call_ollama_stream(msgs, model_alias, temperature=0.5):
    """Like call_ollama but yields the reply piece by piece, as the model writes it. Closing the generator stops the model."""
    m = next((x for x in MODELS if x["id"] == model_alias), MODELS[0])
    req = urllib.request.Request(
        OLLAMA_URL + "/api/chat",
        data=json.dumps({"model": m["ollama"], "messages": msgs, "stream": True, "options": {"num_ctx": ctx_for(msgs), "temperature": temperature}}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            for line in r:
                if not line.strip():
                    continue
                j = json.loads(line)
                piece = (j.get("message") or {}).get("content") or ""
                if piece:
                    yield piece
                if j.get("done"):
                    return
    except urllib.error.HTTPError as e:
        raise RuntimeError("Model error %s: %s" % (e.code, e.read()[:300].decode("utf-8", "replace")))
    except urllib.error.URLError as e:
        raise RuntimeError("The local model (Ollama) isn't answering (%s)." % str(e.reason)[:80])


def split_sentences(buf):
    """(complete sentences, the unfinished rest). A sentence ends at . ! ? followed by a space, or at a line break."""
    cut = 0
    for m in re.finditer(r"[.!?]+[\"')\]]?\s+|\n+", buf):
        cut = m.end()
    if not cut:
        return [], buf
    done = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", buf[:cut]) if s.strip()]
    return done, buf[cut:]


def speech_clean(s):
    """What may reach the voice: no markdown, no brackets, no emoji."""
    s = re.sub(r"https?://\S+", " ", s)
    s = _EMOJI.sub(" ", s)
    s = re.sub(r"[*_`#~|<>\[\]{}()\\]", " ", s)
    s = re.sub(r"^\s*[-•]\s+", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return re.sub(r"\s+([.,!?;:])", r"\1", s).strip()


def talk_stream(text, model=None):
    """Generator of events for the hands-free voice chat: {"sentence": str}..., then {"done": True, "reply": str, "ms": {...}} or {"error": str}.
    The question and the reply (or the part that was said before an interruption) are saved in the Talk history (separate from the typed quick chat)."""
    model = model if model in {m["id"] for m in MODELS} else MODELS[0]["id"]
    t0 = time.time()
    system = nox_system(text, "talk")
    extra = persona.system_text(files.load_settings(), text, "talk")
    system += ("\n\n" + extra + " Never let the personality make an answer less accurate or less useful. Do not mention earlier messages unless the user's message needs them." if extra else "") + TALK_STYLE
    hist = quick_history(20, TALK_DIR())
    recent = [m["content"] for m in hist if m["role"] == "assistant"]
    msgs, aside = chat_messages(system, hist, text, TALK_DIR(), "talk", model)
    TALK_DIR().mkdir(parents=True, exist_ok=True)
    def add(role, content):
        with (TALK_DIR() / "chat.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"role": role, "content": content, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "voice": True}, ensure_ascii=False) + "\n")
    add("user", text)
    spoken, finished, first_ms = [], False, None
    def prep(s):
        g = guard_claims(s, hist)
        if g != s and not g.startswith(CANT_FIX):          # a spoken claim that something changed: say the truth once, from the card record
            return "" if any(x == speech_clean(g) for x in spoken) else speech_clean(g)
        s = fix_cant(s)
        if s == CANT_FIX and CANT_FIX in spoken:      # already said it in this reply
            return ""
        return speech_clean(persona.clean_reply(s, text, recent + spoken) if extra else s)
    try:
        buf = ""
        for piece in call_ollama_stream(msgs, model, 0.5):
            buf += piece
            sents, buf = split_sentences(buf)
            for s in sents:
                out = prep(s)
                if out:
                    spoken.append(out)
                    if first_ms is None:
                        first_ms = int((time.time() - t0) * 1000)
                    yield {"sentence": out}
        out = prep(buf) if buf.strip() else ""
        if out:
            spoken.append(out)
            first_ms = first_ms if first_ms is not None else int((time.time() - t0) * 1000)
            yield {"sentence": out}
        finished = True
        reply = " ".join(spoken)
        add("assistant", reply)
        fold_in_background(TALK_DIR(), aside, model)
        yield {"done": True, "reply": reply, "ms": {"first_sentence": first_ms, "total": int((time.time() - t0) * 1000)}}
    except GeneratorExit:   # the caller walked away (an interruption): keep what was said
        if spoken and not finished:
            add("assistant", " ".join(spoken) + " …")
        raise
    except Exception as e:
        if spoken and not finished:
            add("assistant", " ".join(spoken) + " …")
        yield {"error": str(e)}


def quick_clear(d=None):
    """Start a new quick chat: the current one is kept as its own saved thread (QUICK/threads), never deleted. Returns the saved thread's id, or None if there was nothing to save."""
    d = d or QUICK_DIR()
    p = d / "chat.jsonl"
    if not p.exists() or not p.read_text(encoding="utf-8").strip():
        return None
    box = d / "threads"
    box.mkdir(parents=True, exist_ok=True)
    tid = time.strftime("%Y%m%d-%H%M%S")
    while (box / (tid + ".jsonl")).exists():   # two within one second
        tid += "x"
    shutil.move(str(p), str(box / (tid + ".jsonl")))
    chatcontext.clear_summary(d)      # a new conversation starts without the old one's note
    return tid


def _thread_path(tid, d=None):
    tid = re.sub(r"[^0-9x-]", "", str(tid or ""))
    p = (d or QUICK_DIR()) / "threads" / (tid + ".jsonl")
    return p if tid and p.exists() else None


def _read_jsonl(p):
    out = []
    for l in p.read_text(encoding="utf-8").splitlines():
        try:
            m = json.loads(l)
            out.append(dict({"role": m["role"], "content": m["content"], "ts": m.get("ts", "")}, **({"voice": True} if m.get("voice") else {}), **({"cloud": True} if m.get("cloud") else {})))
        except (ValueError, KeyError):
            pass
    return out


def quick_threads(d=None):
    """The saved quick-chat threads, newest first: id, a title from the first question, message count, last time."""
    d = (d or QUICK_DIR()) / "threads"
    out = []
    for p in sorted(d.glob("*.jsonl"), reverse=True) if d.exists() else []:
        msgs = _read_jsonl(p)
        first = next((m["content"] for m in msgs if m["role"] == "user"), "")
        out.append({"id": p.stem, "title": (first.strip().replace("\n", " ")[:60] or "(empty)"), "count": len(msgs), "last": msgs[-1]["ts"] if msgs else ""})
    return out


def quick_thread(tid, d=None):
    p = _thread_path(tid, d)
    if p is None:
        raise ValueError("unknown thread")
    return _read_jsonl(p)


def quick_delete(tid):
    """Remove a saved thread from the list: it is moved to QUICK/.trash, never erased."""
    p = _thread_path(tid)
    if p is None:
        raise ValueError("unknown thread")
    box = QUICK_DIR() / ".trash"
    box.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p), str(box / ("thread-" + p.name)))
    return True


def quick_continue(tid):
    """Make a saved thread the current quick chat again. The current one is saved as its own thread first."""
    p = _thread_path(tid)
    if p is None:
        raise ValueError("unknown thread")
    quick_clear()
    shutil.move(str(p), str(QUICK_DIR() / "chat.jsonl"))
    return True


ASK_SYSTEM = ("You answer questions about a document the user gives you. Use only what is in the document; if the answer is not "
              "there, say so. Quote names, numbers and dates exactly as written, and do not make anything up. Be concise.")


def recent_history(topic, conv, llm, n=6):
    """Earlier chat messages for context. On the cloud route they are sent only if the topic itself is cloud-allowed."""
    if llm and topic_label(topic) != cloud.CLOUD_ALLOWED:
        cloud.note("earlier messages", topic, topic_label(topic), sent=False, why="topic is local-only")
        return []
    if llm:
        cloud.note("earlier messages", topic, topic_label(topic))
    earlier = load_chat(topic, conv)
    if llm:
        earlier = cloud_safe_history(topic, earlier)
    return [{"role": m["role"], "content": m["content"][:1500]} for m in earlier][-n:]


def ask_text(topic, conv, name, text, question, model, icon, llm=None, system=None, extra_note="", attach=None):
    """Answer a question about some text (summarise, find, explain...). llm=None: the local model directly (no agent, no tools);
    llm=function: the cloud route from the gate. Nothing is ever written to the source."""
    note = ""
    if len(text) > files.MAX_CHARS:
        text = text[:files.MAX_CHARS]
        note = "\n\n(The document is long, so I only read its first %d characters.)" % files.MAX_CHARS
    if not text.strip():
        raise ValueError("That document has no text I can read.")
    history = recent_history(topic, conv, llm)
    user = "DOCUMENT (%s):\n<<<\n%s\n>>>\n\nQUESTION: %s" % (name, text, question)
    append_chat(topic, "user", "%s %s: %s" % (icon, name, question), conv, **({"attach": attach} if attach else {}))  # saved at once, like normal chat; "attach" remembers which file this chat is about
    msgs = [{"role": "system", "content": system or ASK_SYSTEM}] + history + [{"role": "user", "content": user}]
    reply = (llm(msgs) if llm else call_ollama(msgs, model)).strip() + note + (("\n\n(" + extra_note + ")") if extra_note else "")
    append_chat(topic, "assistant", reply, conv, **({"via": "cloud"} if llm else {}))
    return reply


def ask_file(topic, conv, path, question, model, llm=None, pages=""):
    """A question about a file in an allowed folder (same access rules and readers as editing). For a PDF, `pages` limits what is read."""
    f = files.read_file(path, pages)
    if llm:
        cloud.note("file", f["name"], filing.file_label(f["path"], topic_label(topic)))
    if not llm:
        topiccontext.remember(f["path"], pages, f["text"])       # so the next message in this chat can still see the file without reading it again
    return ask_text(topic, conv, f["name"], f["text"], question, model, "📁", llm, extra_note=f.get("note", ""),
                    attach={"kind": "file", "name": f["name"], "path": f["path"], "pages": pages})


REPO_SYSTEM = ("You answer questions about a software repository. You are given an overview (README, project files, folder tree, the "
               "start of key files) and excerpts of the code that match the question. Use only that material. Name the files you rely on. "
               "If the material does not show the answer, say what you would need to look at instead of guessing. Be concise.")


def ask_repo(topic, conv, path, question, model, llm=None):
    """A question about a code repository inside an allowed folder: an overview plus the passages matching the question.
    Read-only; secrets, dependencies and build output are never read (see repo.py)."""
    rp = files.inside_roots(path)
    if llm:
        cloud.note("repository", rp.name, topic_label(topic))
    text, sources, n = repomod.build_context(rp, question)
    history = recent_history(topic, conv, llm)
    user = "REPOSITORY CONTEXT (%s):\n<<<\n%s\n>>>\n\nQUESTION: %s" % (rp.name, text, question)
    append_chat(topic, "user", "🗂 %s: %s" % (rp.name, question), conv)
    msgs = [{"role": "system", "content": REPO_SYSTEM}] + history + [{"role": "user", "content": user}]
    reply = (llm(msgs) if llm else call_ollama(msgs, model)).strip()
    reply += "\n\nBased on: %s (%d files in the repository were available)." % (", ".join(sources[:8]) or "the repository overview", n)
    extra = {"via": "cloud"} if llm else {}
    append_chat(topic, "assistant", reply, conv, repo={"path": str(rp), "name": rp.name, "question": question}, **extra)  # lets the chat offer "Ask Claude Code"
    return reply


def ask_claude_code(topic, conv, path, question, approved):
    """The one route that leaves the laptop: Claude Code, read-only, only after explicit approval (see claude_code.py)."""
    rp = files.inside_roots(path)
    append_chat(topic, "user", "🗂 %s: ☁ (sent to Claude Code) %s" % (rp.name, question), conv)
    s = files.load_settings()
    answer = claude_code.ask(rp, question, approved, DATA, s.get("claude_model"), s.get("claude_effort"))
    reply = "☁ Claude Code:\n\n" + answer
    append_chat(topic, "assistant", reply, conv, via="claude-code")
    return reply


def ask_doc(topic, conv, name, question, model, llm=None):
    """A question about a document stored by the app (including attached Claude Code conversations)."""
    d = read_doc(topic, name)
    if llm:
        cloud.note("document", d["name"], d["label"])
    return ask_text(topic, conv, d["name"], d["body"], question, model, "📄", llm, attach={"kind": "doc", "name": d["name"]})


# ---- Claude in Nox's chat (only through the cloud gate: previewed and approved every time) ----
CLOUD_NOX = ("You are Nox, a concise, practical work assistant. In this mode you cannot see the user's task tracker, files or the chats kept on their "
             "laptop, and you cannot change anything. If asked to, say they can switch back to a model on the laptop.")


def ask_quick_cloud(text, llm):
    """What leaves the laptop is only what the user typed, plus earlier messages of this chat that already went to Claude. Never the tracker,
    files, or anything said to the local model."""
    text = (text or "").strip()
    if not text:
        raise ValueError("The message is empty.")
    prior = [m for m in quick_history(20) if m.get("cloud")]
    if prior:
        cloud.note("earlier messages", "already sent to Claude in this chat", cloud.CLOUD_ALLOWED)
    msgs = [{"role": "system", "content": CLOUD_NOX}] + [{"role": m["role"], "content": m["content"]} for m in prior] + [{"role": "user", "content": text}]
    reply = llm(msgs)                      # a preview stops here, before anything is saved
    d = QUICK_DIR()
    d.mkdir(parents=True, exist_ok=True)
    with (d / "chat.jsonl").open("a", encoding="utf-8") as f:
        for role, content in (("user", text), ("assistant", reply)):
            f.write(json.dumps({"role": role, "content": content, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "cloud": True}, ensure_ascii=False) + "\n")
    return reply


def run_action(a, llm=None):
    """Runs one model-backed action. llm=None: the local route. llm=function: the cloud route, supplied only by the gate."""
    t, topic, model = a.get("type"), a.get("topic"), a.get("model")
    if t == "nox":
        if not llm:
            raise ValueError("That is the cloud route only.")
        return ask_quick_cloud(a.get("text"), llm)
    if t == "chat":
        return ask_hermes(topic, a["text"], model, a.get("conv"), llm)
    if t == "ask_doc":
        return ask_doc(topic, a.get("conv"), a["name"], a["question"], model, llm)
    if t == "ask_file":
        return ask_file(topic, a.get("conv"), a["path"], a["question"], model, llm, a.get("pages", ""))
    if t == "ask_repo":
        return ask_repo(topic, a.get("conv"), a["path"], a["question"], model, llm)
    if t == "propose_doc":
        return propose_doc(topic, a["name"], a["instruction"], model, llm)
    if t == "propose_file":
        rp = files.inside_roots(a["path"])
        if llm:
            cloud.note("file", rp.name, filing.file_label(rp, topic_label(topic)))
        mdl = next((m for m in MODELS if m["id"] == model), MODELS[0])["id"]
        return files.propose(a["path"], a["instruction"], llm or (lambda msgs: call_ollama(msgs, mdl)))
    raise ValueError("Unknown action.")


def cloud_preview(a):
    """Dry run of an action on the cloud route: builds the exact messages without sending or saving anything."""
    s = files.load_settings()
    cloud.begin(dry=True)
    try:
        msgs = None
        try:
            run_action(a, cloud.preview_llm)
        except cloud.PreviewStop as p:
            msgs = p.msgs
        if msgs is None:
            raise ValueError("Nothing would be sent for that request.")
        return cloud.describe(msgs, cloud.items(), s)
    finally:
        cloud.end()


def cloud_send(a, expect_hash):
    """The real cloud send: runs the action with the gate's model function, which re-checks labels and the previewed hash."""
    s = files.load_settings()
    cloud.begin(dry=False)
    try:
        llm = cloud.make_cloud_llm(expect_hash, DATA, s, {"type": a.get("type"), "topic": a.get("topic")})
        return run_action(a, llm)
    finally:
        cloud.end()


def call_hermes(msgs, model):
    req = urllib.request.Request(
        HERMES_URL + "/v1/chat/completions",
        data=json.dumps({"model": model, "messages": msgs}).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + hermes_key()})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError("Hermes error %s: %s" % (e.code, e.read()[:300].decode("utf-8", "replace")))
    return data["choices"][0]["message"]["content"]


# ---------- documents ----------
LABELS = ["local-only", "cloud-allowed"]


def docs_dir(topic):
    return WS().docs_dir(slug(topic))


def safe_name(name):
    n = re.sub(r"[^\w .-]", "", str(name or "")).replace("..", "").strip(" .")
    n = re.sub(r"\.md$", "", n, flags=re.I).strip()
    if not n:
        raise ValueError("document name is empty")
    return n[:80]


def doc_path(topic, name):
    return docs_dir(topic) / (safe_name(name) + ".md")


def parse_doc(text):
    label, body = "local-only", text
    m = re.match(r"label:\s*([^\n]*)\n(?:\n)?", text)
    if m:
        label = m.group(1).strip() if m.group(1).strip() in LABELS else "local-only"
        body = text[m.end():]
    return label, body.rstrip("\n")


def read_doc(topic, name):
    p = doc_path(topic, name)
    label, body = parse_doc(p.read_text(encoding="utf-8"))
    vdir = docs_dir(topic) / ".versions" / safe_name(name)
    versions = sorted(x.stem for x in vdir.glob("*.md")) if vdir.exists() else []
    return {"name": safe_name(name), "label": label, "body": body, "versions": versions}


def doc_label_or_default(topic, name):
    """A document saved without a label keeps the label it has; only a NEW document gets the workspace's default."""
    try:
        return read_doc(topic, name)["label"]
    except Exception:
        return WS().default_label()


def write_doc(topic, name, label, body):
    """Writes the document; the previous copy is kept in .versions/ so nothing is ever lost."""
    p = doc_path(topic, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    is_new = not p.exists()
    if not is_new:
        vdir = docs_dir(topic) / ".versions" / safe_name(name)
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / (time.strftime("%Y%m%d-%H%M%S") + ".md")).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    label = label if label in LABELS else "local-only"
    tmp = p.with_suffix(".md.tmp")
    tmp.write_text("label: %s\n\n%s\n" % (label, body.strip("\n")), encoding="utf-8")
    os.replace(tmp, p)
    filing.saved(WS(), topic, p.stem, body, is_new, label)


def list_docs(topic):
    d = docs_dir(topic)
    out = []
    for p in sorted(d.glob("*.md")) if d.exists() else []:
        label, body = parse_doc(p.read_text(encoding="utf-8"))
        out.append({"name": p.stem, "label": label, "chars": len(body), "mtime": int(p.stat().st_mtime)})
    return out


def propose_doc(topic, name, instruction, model, llm=None, draft=None):
    """Asks the assistant for a full new version of a document (local model, or the cloud route when llm is given).
    Nothing is saved: the user reviews first. `draft` is a proposal being refined: the instruction then edits that draft
    (the saved document stays the "before" of the review)."""
    model = model if model in {m["id"] for m in MODELS} else MODELS[0]["id"]
    tp = next((t for t in load_topics() if t["name"] == topic), None)
    if tp is None:
        raise ValueError("unknown topic")
    current = ""
    if doc_path(topic, name).exists():
        d = read_doc(topic, name)
        current = d["body"]
        if llm:
            cloud.note("document", d["name"], d["label"])
    tasks_sent = not llm or tp.get("label") == cloud.CLOUD_ALLOWED  # the task list is topic data: never sent from a local-only topic
    if llm:
        cloud.note("task list", topic, tp.get("label") or "local-only", sent=tasks_sent, why="" if tasks_sent else "topic is local-only")
    private = {t["id"] for t in private_tasks(topic)} if llm else set()
    if private and tasks_sent:
        cloud.note("tasks marked local-only", "%d in this topic" % len(private), "local-only", sent=False, why="marked local-only")
    tasks = "\n".join(f"- [{t['status']}] {t['title']} (due {t['due'] or 'n/a'})" for t in tp["tasks"] if not t.get("archived") and t["id"] not in private) if tasks_sent else ""
    tasks = tasks or "(none)"
    system = ("You write and edit work documents for the user. Reply with ONLY the complete document text, with no "
              "preface, no explanation and no code fences. Use only facts the user gave you or that are in the current "
              "document or task list. Do not invent names, dates, numbers or events; if something is needed but missing, "
              "write [TO CONFIRM: what is missing] in its place. Keep the existing structure and wording when editing, "
              "and change only what was asked. Never add a sentence, commitment, deadline, step or detail that the user "
              "did not provide: it is better for the document to be short than to contain something the user did not say.")
    user = (f"(Background only, do not copy into the document: this is for the work topic '{topic}'. Its current tasks:\n{tasks})\n"
            f"Document title: {safe_name(name)}\n\n"
            + (f"CURRENT DOCUMENT:\n<<<\n{draft or current}\n>>>\n\n" if (draft or current) else "There is no current document; write a new one.\n\n")
            + f"INSTRUCTION: {instruction}")
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    text = (llm(msgs) if llm else call_ollama(msgs, model)).strip()
    text = re.sub(r"^```[a-z]*\n|\n```$", "", text).strip()
    text = "\n".join(l.rstrip() for l in text.splitlines())  # models add trailing spaces; they only add noise to the diff
    return {"before": current, "after": text}


# Chat runs as a background job: the browser gets an id at once and polls for the result, so a phone
# that pauses the page (app switch, screen lock) never kills the request and the reply is not lost.
JOBS = {}


def start_job(cid, topic, fn):
    cid = re.sub(r"[^A-Za-z0-9_-]", "", str(cid))[:40] or secrets.token_hex(6)
    with LOCK:
        if cid in JOBS:  # a retried request must not send the message twice
            return cid
        JOBS[cid] = {"status": "running", "t": time.time(), "key": topic}
        for k in [k for k, v in JOBS.items() if time.time() - v["t"] > 3600]:
            JOBS.pop(k, None)

    def work():
        with TOPIC_LOCKS.setdefault(topic, threading.Lock()):
            try:
                JOBS[cid].update(status="done", reply=fn())
            except Exception as e:
                JOBS[cid].update(status="error", error=str(e))
    threading.Thread(target=workspace.carry(work), daemon=True).start()
    return cid


TOPIC_LOCKS = {}


# ---------- Stage 5/6: voice, meetings, compliance ----------
AUDIO_EXT = {"audio/webm": ".webm", "video/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac",
             "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav", "audio/flac": ".flac", "video/mp4": ".mp4"}
AUDIO_SUFFIXES = {".webm", ".ogg", ".m4a", ".aac", ".mp3", ".wav", ".flac", ".mp4", ".opus", ".mka", ".wma"}
AUDIO_MIME = {".webm": "audio/webm", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".aac": "audio/aac",
              ".mp3": "audio/mpeg", ".wav": "audio/wav", ".flac": "audio/flac"}
MAX_VOICE = 25 * 1024 * 1024
MAX_MEETING = 600 * 1024 * 1024
MEET = {}                      # meeting id -> status (also written to meta.json beside the audio)
SPK_LOCK = threading.Lock()    # one speaker-detection job at a time
MEET_LOCK = threading.Lock()   # one long transcription at a time, so the laptop stays responsive
KOKORO_URL = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880")


def audio_ext(content_type, name=""):
    suf = Path(str(name or "")).suffix.lower()
    if suf in AUDIO_SUFFIXES:
        return suf
    return AUDIO_EXT.get((content_type or "").split(";")[0].strip().lower(), ".webm")


def meet_dir(topic, mid):
    mid = re.sub(r"[^a-z0-9]", "", str(mid).lower())[:24]
    if not mid:
        raise ValueError("Bad meeting id.")
    d = WS().meetings_dir(slug(topic)) / mid
    d.mkdir(parents=True, exist_ok=True)
    return d


def clock(sec):
    sec = int(sec)
    return "%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60) if sec >= 3600 else "%d:%02d" % (sec // 60, sec % 60)


def transcript_markdown(title, started, result, paras=None):
    """Readable transcript: short paragraphs, each starting with the time it begins (and, if known, who is speaking)."""
    head = ["# %s" % title, "", "*Meeting recorded %s · %s · language %s · transcribed on this laptop*" % (
        started, clock(result["duration"]), result.get("language") or "?"), ""]
    if paras:
        return "\n".join(head + ["**[%s] Speaker %d:** %s\n" % (clock(p["start"]), p["speaker"], p["text"]) for p in paras]).rstrip() + "\n"
    paras, cur, t0 = [], [], 0.0
    for s in result["segments"]:
        if not cur:
            t0 = s["start"]
        cur.append(s["text"])
        if s["end"] - t0 >= 20:
            paras.append((t0, " ".join(cur)))
            cur = []
    if cur:
        paras.append((t0, " ".join(cur)))
    return "\n".join(head + ["**[%s]** %s\n" % (clock(t), txt) for t, txt in paras]).rstrip() + "\n"


def spk_count(v):
    """The number of speakers the user said (0 = not sure, 1 = one voice, so no labels). Anything odd counts as not sure."""
    try:
        return max(0, min(20, int(float(v))))
    except (TypeError, ValueError):
        return 0


def write_meta(audio, st):
    (Path(audio).parent / "meta.json").write_text(json.dumps({k: v for k, v in st.items() if k != "tail"}, ensure_ascii=False), encoding="utf-8")


def speakers_run(mid, topic, title, name, audio, nspk, started, res, md0):
    """Background step after the transcript is saved: work out who spoke when and rewrite the transcript with Speaker labels."""
    st = MEET[mid]
    st.update(speakers="working")
    write_meta(audio, st)
    try:
        with SPK_LOCK:
            turns = speakers.diarize(audio, Path(audio).parent, nspk)
        paras = speakers.assign(res["segments"], turns)
        count = len({p["speaker"] for p in paras})
        st.update(speaker_count=count)
        if count < 2:
            st.update(speakers="single")            # one voice found: labelling everything "Speaker 1" would only add noise
        else:
            with LOCK:
                cur = read_doc(topic, name)["body"] if doc_path(topic, name).exists() else None
                if cur is None or cur.strip() != md0.strip():
                    st.update(speakers="skipped")   # the transcript was edited meanwhile: never overwrite someone's changes
                else:
                    write_doc(topic, name, "local-only", transcript_markdown(title, started, res, paras))
                    st.update(speakers="done")
    except Exception as e:
        st.update(speakers="error", speakers_error=str(e)[:200])
    if not files.load_settings().get("keep_recordings", True):
        Path(audio).unlink(missing_ok=True)
    write_meta(audio, st)


def meeting_run(mid, topic, title, language, conv, audio, nspk=0):
    """Background job: transcribe the recording, then save it as a document, a 🎙 task row and a chat note."""
    st = MEET[mid]
    st.update(state="queued")
    try:
        with MEET_LOCK:
            st.update(state="transcribing", done_s=0, total_s=0, segments=0)
            s = files.load_settings()
            def on_info(m):
                st.update(total_s=m.get("duration", 0), language=m.get("language", ""))
            def on_seg(m, info):
                st.update(done_s=m["end"], segments=st.get("segments", 0) + 1, tail=m["text"][-140:])
            lv = live.get(mid)
            if lv:      # transcribed while it was recorded: only the last part is left to do
                res = lv.finish(audio, language or s.get("stt_language", ""), s.get("stt_device", "cpu"), on_info, on_seg)
            else:
                res = stt.transcribe_file(audio, language or s.get("stt_language", ""), s.get("stt_device", "cpu"), on_info, on_seg, words=True)
        if not res["segments"]:
            raise ValueError("No speech was found in that recording.")
        started = time.strftime("%Y-%m-%d %H:%M", time.localtime(Path(audio).stat().st_mtime))
        base = safe_name("Meeting - %s (%s)" % (title, started[:10]))
        name, n = base, 1
        while doc_path(topic, name).exists():
            n += 1
            name = "%s (%d)" % (base, n)
        name = safe_name(name)          # exactly as the document is saved, so the transcript finds its recording again
        with LOCK:
            topics = load_topics()
            tp = next(t for t in topics if t["name"] == topic)
            md0 = transcript_markdown(title, started, res)
            write_doc(topic, name, "local-only", md0)
            tp["tasks"].append(clean_task({"title": "🎙 " + title[:70], "kind": "meeting", "status": "done", "doc": name,
                                           "notes": "%s · %s" % (clock(res["duration"]), res.get("language") or "")}))
            save_topics(topics)
            append_chat(topic, "user", "🎙 Meeting recording: %s" % title, conv)
            append_chat(topic, "assistant", "Transcribed “%s” (%s)." % (name, clock(res["duration"])), conv, doc={"name": name, "label": "local-only"}, meeting=True)
        if files.load_settings().get("keep_recordings", True):
            st.update(state="finishing")
            stt.remux(audio)            # so the recording can be played and jumped around in from the transcript
            filing.recording(WS(), topic, safe_name(name), audio)
        st.update(state="done", name=name, duration=res["duration"], language=res.get("language", ""))
        (Path(audio).parent / "segments.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        s2 = files.load_settings()
        if s2.get("speaker_labels", True) and nspk != 1 and speakers.available():
            write_meta(audio, st)       # the transcript is ready now; the speaker labels follow in the background
            threading.Thread(target=workspace.carry(speakers_run), args=(mid, topic, title, name, audio, nspk, started, res, md0), daemon=True).start()
            return
        if not s2.get("keep_recordings", True):
            Path(audio).unlink(missing_ok=True)
    except Exception as e:
        st.update(state="error", error=str(e)[:300])
    write_meta(audio, st)


def meeting_start(mid, topic, title, language, conv, audio, nspk=0):
    if not stt.available():
        raise RuntimeError("Speech-to-text isn't ready yet (the Whisper model is missing).")
    MEET[mid] = {"id": mid, "topic": topic, "title": title, "state": "queued", "started": time.time()}
    threading.Thread(target=workspace.carry(meeting_run), args=(mid, topic, title, language, conv, audio, nspk), daemon=True).start()
    return MEET[mid]


def meeting_audio(topic, name):
    """The recording that belongs to a meeting transcript document, if it was kept: {id, size, ext}."""
    base = WS().meetings_dir(slug(topic))
    for meta in base.glob("*/meta.json") if base.exists() else []:
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
            # compared the way the document is saved: older records say "... (2)" where the document is "... 2"
            if not info.get("name") or safe_name(info["name"]) != safe_name(name):
                continue
        except (OSError, ValueError):
            continue
        a = next((p for p in meta.parent.glob("audio.*") if p.suffix.lower() in AUDIO_SUFFIXES), None)
        if a and a.stat().st_size > 0:
            live_st = MEET.get(meta.parent.name) or {}
            return {"id": meta.parent.name, "size": a.stat().st_size, "ext": a.suffix.lower(), "speakers": live_st.get("speakers") or ("error" if info.get("speakers") == "working" else info.get("speakers", ""))}
    return None


BACKUP = {"running": False}


def backup_status():
    """The last backup's result (written by backup.py), with its age, for the Settings page and the Today warning."""
    try:
        st = json.loads((DATA / "backup-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"never": True, "running": BACKUP["running"]}
    try:
        st["age_hours"] = round((time.time() - time.mktime(time.strptime(st["time"], "%Y-%m-%dT%H:%M:%S"))) / 3600, 1)
    except (KeyError, ValueError):
        st["age_hours"] = None
    st["running"] = BACKUP["running"]
    return st


def backup_now():
    if BACKUP["running"]:
        return False
    BACKUP["running"] = True
    def work():
        try:
            subprocess.run([sys.executable, str(HERE / "backup.py")], capture_output=True, timeout=3600, cwd=str(HERE))
        finally:
            BACKUP["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return True


def completions_log(topic, task):
    """A line for every task ticked done (when, where, what): lets a job report on what was finished in a period."""
    with WS().completions().open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "topic": topic, "title": task["title"], "id": task["id"]}, ensure_ascii=False) + "\n")


def compliance_log(topic, task):
    """Every time a repeating or compliance task is ticked done, add a dated line to the topic's 'Compliance log' document."""
    name = "Compliance log"
    body = read_doc(topic, name)["body"] if doc_path(topic, name).exists() else "# Compliance log\n\nEvery completed compliance or recurring task, with the time it was ticked off.\n"
    body = body.rstrip("\n") + "\n- %s · ✔ %s (due %s)\n" % (time.strftime("%Y-%m-%d %H:%M"), task["title"], task["due"] or "no date")
    write_doc(topic, name, "local-only", body)


_voices = {"t": 0, "v": []}


def tts_voices():
    if time.time() - _voices["t"] > 300:
        try:
            with urllib.request.urlopen(KOKORO_URL + "/v1/audio/voices", timeout=5) as r:
                _voices.update(t=time.time(), v=json.load(r).get("voices", []))
        except Exception:
            _voices.update(t=time.time(), v=[])
    return [v["id"] if isinstance(v, dict) else v for v in _voices["v"]]


def tts_speak(text, voice=None, speed=None):
    s = files.load_settings()
    voice = voice if voice in tts_voices() else s.get("tts_voice", "af_heart")
    try:
        speed = max(0.6, min(1.6, float(speed or s.get("tts_speed", 1.0))))
    except (TypeError, ValueError):
        speed = 1.0
    req = urllib.request.Request(KOKORO_URL + "/v1/audio/speech", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"model": "kokoro", "input": str(text)[:1500], "voice": voice, "response_format": "mp3", "speed": speed}).encode())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except Exception as e:
        raise RuntimeError("The voice service (Kokoro) didn't answer: %s" % str(e)[:120])


# ---------- HTTP ----------
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
        ".webmanifest": "application/manifest+json", ".png": "image/png"}


def teach_stores():
    wid = workspace.current_id()
    t = teach.stores(DATA, wid)
    if t is None:         # a workspace made after the first start: its Teach Nox store is built on first use (from its own, empty, data folder)
        try:
            teach.migrate_workspace(DATA, wid, wsstore.data_path(DATA, wid))
        except Exception:
            pass
        t = teach.stores(DATA, wid)
    if t is None:
        raise teach.TeachError("This workspace has not been moved into Teach Nox yet.")
    return t


def teach_overview():
    ws, sh = teach_stores()
    muted = {e.get("target") for e in ws.entries() if e["kind"] == "mute" and e.get("enabled", True)}
    return {"workspace": workspace.current_id(), "entries": ws.entries(), "everywhere": [dict(e, muted=e["id"] in muted) for e in sh.entries()],
            "unused": teach.unused_ids(ws.entries() + sh.entries()), "topics": [t["name"] for t in load_topics()], "defaults": {r: v["label"] for r, v in routing.ROUTES.items()}}


def teach_change(action, b):
    """Everywhere-layer rules and per-workspace mutes. (Rules and phrases of the workspace itself go through the old endpoints, which now write the same store.)"""
    ws, sh = teach_stores()
    if action == "everywhere-add":
        bad = noxrules.locked_problem(str(b.get("text", "")))
        if bad:
            raise teach.TeachError(bad)
        sh.add({"kind": "instruction", "text": b.get("text"), "scope": {"workspace": "*"}, "where": b.get("where", "")})
    elif action == "everywhere-update":
        ch = {k: b[k] for k in ("text", "enabled", "where") if k in b}
        if "text" in ch:
            bad = noxrules.locked_problem(str(ch["text"]))
            if bad:
                raise teach.TeachError(bad)
        sh.update(str(b.get("id", "")), ch)
    elif action == "everywhere-remove":
        sh.remove(str(b.get("id", "")))
    elif action == "mute":        # this workspace switches a universal rule off (or on again) for itself
        target = str(b.get("id", ""))
        if not any(e["id"] == target for e in sh.entries()):
            raise teach.TeachError("That rule no longer exists.")
        cur = next((e for e in ws.entries() if e["kind"] == "mute" and e.get("target") == target), None)
        if b.get("muted", True):
            if cur is None:
                ws.add({"kind": "mute", "target": target, "scope": {"workspace": ws.workspace}})
            elif not cur.get("enabled", True):
                ws.update(cur["id"], {"enabled": True})
        elif cur is not None:
            ws.update(cur["id"], {"enabled": False})
    else:
        raise teach.TeachError("Unknown action.")


def teach_check(b):
    """Checks for a rule being written (text, scope) or a look at everything saved. Exact conflict checks always; the model check only on request
    and only when the local model is not busy."""
    ws, sh = teach_stores()
    everywhere = b.get("scope") == "everywhere"
    store = sh if everywhere else ws
    out = {"conflicts": [], "privacy": "", "may_conflict": []}
    text = str(b.get("text", "")).strip()
    if text:
        out["privacy"] = teach.privacy_flag(text)
        key = teach._key(text)
        out["conflicts"] = [{"type": "duplicate", "message": "A rule already says that.", "ids": [e["id"]]} for e in store.entries()
                            if e["kind"] == "instruction" and teach._on(e) and teach._key(e["text"]) == key and (e.get("scope") or {}).get("topic", "") == str(b.get("topic", ""))]
        if b.get("model") and not jobs.JOB_LOCK.locked():
            others = [e["text"] for e in store.entries() if e["kind"] == "instruction" and teach._on(e)]
            out["may_conflict"] = teach.model_check(lambda m: call_ollama(m, MODELS[0]["id"], 0.0), text, others)
    else:
        out["conflicts"] = teach.conflicts(store.entries())
    return out


def teach_test(b):
    """The Test box: no model is called. Which route would fire (and which phrase), which instructions would go into the prompt and how much of the
    budget they use, which are left out and why, and which shortcut name was resolved."""
    ws, sh = teach_stores()
    text, topic = str(b.get("text", ""))[:2000], str(b.get("topic", ""))[:120]
    where = b.get("where") if b.get("where") in ("nox", "talk", "topics") else None
    picked, skipped = teach.select(sh.entries(), ws.entries(), text, topic, where)
    return {"routes": routing.explain(text), "alias": teach.resolve_alias(ws.entries(), text),
            "included": [{"id": e["id"], "layer": l, "text": e["text"], "chars": len(e["text"])} for l, e in picked],
            "left_out": [{"id": e["id"], "text": e["text"], "why": why} for e, why in skipped],
            "used": sum(len(e["text"]) + 30 for _, e in picked), "budget": teach.PROMPT_CHARS, "limit": teach.PROMPT_CAP}


def all_overview(limit_tasks=150, limit_docs=60):
    """The All view: a READ-ONLY look across every workspace in use (open tasks, and the newest documents), each row tagged with its workspace.
    It only reads files and builds a list: no model is called and nothing here is declared to the cloud gate, so nothing from it can be sent anywhere.
    The venting chat is not part of it."""
    tasks, docs, chips = [], [], []
    wsl = wsstore.list_all(DATA) if wsstore.exists(DATA) else [{"id": workspace.DEFAULT_ID, "name": "Current job", "color": "#4f7"}]
    for w in wsl:
        chips.append({"id": w["id"], "name": w["name"], "color": w.get("color", "")})
        with workspace.using(w["id"]):
            for tp in load_topics():
                for t in tp["tasks"]:
                    if t.get("status") != "done" and not t.get("archived"):
                        tasks.append({"ws": w["id"], "topic": tp["name"], "title": t["title"], "status": t["status"], "due": t["due"], "priority": t["priority"], "id": t["id"]})
                for d in list_docs(tp["name"]):
                    docs.append({"ws": w["id"], "topic": tp["name"], "name": d["name"], "mtime": d["mtime"]})
    tasks.sort(key=lambda r: (r["due"] or "9999-99-99", r["title"].lower()))
    docs.sort(key=lambda r: -r["mtime"])
    return {"workspaces": chips, "tasks": tasks[:limit_tasks], "docs": docs[:limit_docs], "read_only": True}


def workspaces_overview():
    """What the app needs to draw the switcher: the workspaces in use, and (until it has been seen) what the migration moved."""
    from . import wsmigrate
    mig = wsmigrate.status(DATA)
    recs = wsstore.list_all(DATA, True) if wsstore.exists(DATA) else [{"id": workspace.DEFAULT_ID, "name": "Current job", "color": "#4f7", "icon": "briefcase", "default_label": "local-only", "archived": False, "retention": dict(wsstore.DEFAULT_RETENTION), "template_dir": "templates"}]
    out = []
    for r in recs:
        w = {k: r[k] for k in ("id", "name", "color", "icon", "default_label", "archived", "retention", "template_dir") if k in r}
        try:
            w["data_path"] = str(workspace.workspace_ctx(r["id"]).data)       # read-only on screen
        except KeyError:
            w["data_path"] = ""
        out.append(w)
    return {"workspaces": out,
            "migration": ({"counts": mig.get("counts"), "message": wsmigrate.summary_text(mig["counts"]), "seen": bool(mig.get("seen"))} if mig and mig.get("done") else None)}


def workspaces_change(action, b):
    if action == "create":
        rec = wsstore.create(DATA, b.get("name"), ws_id=b.get("id") or None, default_label=b.get("default_label", "local-only"), retention=b.get("retention"))
        try:        # its Teach Nox store starts now (empty), so the Everywhere rules reach it from its first message
            teach.migrate_workspace(DATA, rec["id"], wsstore.data_path(DATA, rec["id"]))
        except Exception:
            pass
    elif action == "update":
        wsstore.update(DATA, b.get("id"), **{k: b[k] for k in ("name", "color", "icon", "default_label", "retention", "template_dir") if k in b})
    elif action == "archive":
        wsstore.set_archived(DATA, b.get("id"), bool(b.get("archived", True)))
    elif action == "reorder":
        wsstore.reorder(DATA, b.get("order") or [])
    elif action == "migration-seen":
        from . import wsmigrate
        st = wsmigrate.status(DATA)
        if st:
            st["seen"] = True
            (DATA / wsmigrate.FLAG).write_text(json.dumps(st, indent=2), encoding="utf-8")
    else:
        raise wsstore.WorkspaceError("Unknown action.")


def start_oo_bridge():
    """Listens on all interfaces (the Docker container is not on 127.0.0.1) but answers only signed editor requests. Off until the editor is set up."""
    if not oo.configured():
        return None
    from . import web
    try:
        b = web.Server(("0.0.0.0", oo.BRIDGE_PORT), web.create_editor_bridge())
    except OSError as e:
        print("editor bridge not started:", e, flush=True)
        return None
    threading.Thread(target=b.serve_forever, daemon=True).start()
    print("editor bridge on port %d" % oo.BRIDGE_PORT, flush=True)
    return b


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    try:       # an old "replace the attitude" text becomes an addition to the built-in one (nothing the user wrote is lost)
        _st = files.load_settings()
        if persona.migrate(_st):
            files.save_settings(_st)
    except Exception as e:
        print("persona migration skipped:", e, flush=True)
    try:       # workspaces: first start adds the "Current job" workspace pointing at this same folder (nothing moves; counts are checked)
        from . import wsmigrate
        _m = wsmigrate.migrate(DATA, load_topics)
        print("workspaces:", _m["state"], "-", _m["message"], flush=True)
        if _m["state"] in ("done", "already"):      # Teach Nox: the workspace's rules and phrases move into teach.json (originals stay)
            _t = teach.migrate_workspace(DATA, workspace.DEFAULT_ID, DATA, expect=_m["counts"] if _m["state"] == "done" else None)
            print("teach:", _t["state"], "-", _t["message"], flush=True)
    except Exception as e:
        print("workspace migration skipped:", e, flush=True)
    jobs.start(sys.modules[__name__])
    noxreview.start(sys.modules[__name__])
    start_oo_bridge()
    from . import web      # FastAPI: the routes are in nox/web/routes/
    srv = web.Server(("127.0.0.1", PORT))
    print(f"AWA on http://127.0.0.1:{PORT}  data={DATA}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
