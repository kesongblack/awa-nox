#!/usr/bin/env python3
"""AWA Stage 1 backend: static PWA + tracker (TASKS.md) + chat via Hermes.

Standard library only. Binds to 127.0.0.1; reach it over `tailscale serve`.
The Hermes API key stays on this machine and is never sent to the browser.
"""
import json, os, re, secrets, shutil, subprocess, sys, threading, time, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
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
    if task:  # a conversation about one task only sees that task: small, focused context
        det = "; ".join(f"{k}: {task[k]}" for k in ("status", "priority", "estimate", "due", "repeat", "doc", "notes") if task.get(k))
        system = (f"You are the user's work assistant. This conversation is about one task, '{task['title']}', "
                  f"in the topic '{topic}'. Details: {det or 'none'}. Be concise and practical.")
    else:
        tasks = "\n".join(f"- [{t['status']}] {t['title']} (due {t['due'] or 'n/a'}, {t['priority'] or 'no'} priority)"
                          + (" [waiting on: " + ", ".join(b["title"] for b in taskrules.blockers(tp, t)) + "]" if taskrules.blockers(tp, t) else "")
                          for t in tp["tasks"] if not t.get("archived")) or "(no tasks yet)"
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
    history = [{"role": m["role"], "content": m["content"]} for m in load_chat(topic, conv)][-20:]
    msgs = [{"role": "system", "content": system}] + history + [{"role": "user", "content": text}]
    append_chat(topic, "user", text, conv)  # saved at once, so a slow or failed reply never loses the question
    reply = llm(msgs) if llm else call_ollama(msgs, model, 0.5)
    if not llm and extra:
        reply = persona.clean_reply(reply, text, [m["content"] for m in history if m["role"] == "assistant"])
    if not llm:
        reply = guard_claims(reply)
    append_chat(topic, "assistant", reply, conv, **({"via": "cloud"} if llm else {}))
    return reply


# ---- Quick chat: the floating button. No topic needed; local model only (never the cloud); its own history file. ----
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
            out.append(dict({"role": m["role"], "content": m["content"], "ts": m.get("ts", "")}, **({"card": True} if m.get("card") else {}), **({"voice": True} if m.get("voice") else {})))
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
            out.append(dict({"role": m["role"], "content": m["content"], "ts": m.get("ts", "")}, **({"voice": True} if m.get("voice") else {})))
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
    return [{"role": m["role"], "content": m["content"][:1500]} for m in load_chat(topic, conv)][-n:]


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


def run_action(a, llm=None):
    """Runs one model-backed action. llm=None: the local route. llm=function: the cloud route, supplied only by the gate."""
    t, topic, model = a.get("type"), a.get("topic"), a.get("model")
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
    tasks = "\n".join(f"- [{t['status']}] {t['title']} (due {t['due'] or 'n/a'})" for t in tp["tasks"] if not t.get("archived")) if tasks_sent else ""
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
            if info.get("name") != safe_name(name):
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


class H(BaseHTTPRequestHandler):
    server_version = "AWA/0.1"

    def bind_workspace(self):
        """Every request works inside one workspace: X-Workspace header (or ?ws=). An unknown or archived id is refused. No id is fine while
        only one workspace exists; with several, anything that touches a workspace's data is refused (fail closed) until the app says which."""
        from urllib.parse import urlparse, parse_qs
        req = (self.headers.get("X-Workspace") or "").strip() or (parse_qs(urlparse(self.path).query).get("ws") or [""])[0].strip()
        try:
            workspace.bind(workspace.resolve(req or None, DATA))
            return True
        except workspace.WorkspaceError:
            workspace.unbind()
            self.send_json({"error": "Unknown workspace.", "code": "workspace_unknown"}, 400)
            return False

    def handle_one_request(self):
        self._t0 = time.monotonic()      # so the log shows how long each request took (a slow screen: is it the laptop or the connection?)
        return super().handle_one_request()

    def log_message(self, fmt, *a):
        ms = int((time.monotonic() - getattr(self, "_t0", time.monotonic())) * 1000)
        sys.stderr.write("%s %s %dms\n" % (self.address_string(), fmt % a, ms))

    def session_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return ""

    def cookie_header(self, token, clear=False):
        host = (self.headers.get("Host") or "").split(":")[0]
        secure = "" if host in ("localhost", "127.0.0.1", "[::1]") else "; Secure"     # over https (Tailscale) the cookie is HTTPS-only
        return "%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s" % (COOKIE, "" if clear else token, 0 if clear else auth.SESSION_DAYS * 86400, secure)

    def gate(self, path):
        """The PIN lock: with a PIN set, no data leaves the server for a device that has not signed in. (The page itself is not data.)"""
        if path.startswith("/api/") and not AUTH.valid(self.session_token()):
            self.send_json({"error": "locked"}, 401)
            return False
        return True

    def rec_pass(self, path):
        """A recording in progress may keep sending audio (and finish or cancel) while the app is locked, with the pass it got when it
        started. Only for that one recording; it can never read anything. Signed-in devices go through the normal gate."""
        self._rec = None
        p = self.headers.get("X-AWA-Rec", "")
        if not p or path not in recpass.ALLOWED or not AUTH.pin_set() or AUTH.valid(self.session_token(), touch=False):
            return False
        from urllib.parse import urlparse, parse_qs
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        mid = re.sub(r"[^a-z0-9]", "", q.get("id", "").lower())
        if not recpass.check(p, path, mid, q.get("topic", "")):
            return False
        self._rec = (mid, q.get("topic", ""))
        return True

    def auth_post(self, path, b):
        tok = self.session_token()
        try:
            if path == "/api/auth/login":
                if not AUTH.pin_set():
                    return self.send_json({"error": "No PIN is set."}, 400)
                token = AUTH.login(str(b.get("pin", "")))
                if token is None:
                    return self.send_json({"error": "Wrong PIN."}, 401)
                return self.send_json({"ok": True}, headers={"Set-Cookie": self.cookie_header(token)})
            if path in ("/api/auth/passkey/login/begin", "/api/auth/passkey/login/finish"):     # public: this is how a device proves itself
                origin = self.headers.get("Origin") or ""
                if path.endswith("begin"):
                    return self.send_json(passkey.begin_login(AUTH, origin))
                passkey.finish_login(AUTH, origin, b)
                return self.send_json({"ok": True}, headers={"Set-Cookie": self.cookie_header(AUTH.issue())})
            if path == "/api/auth/logout":
                AUTH.logout(tok)
                return self.send_json({"ok": True}, headers={"Set-Cookie": self.cookie_header("", clear=True)})
            if not AUTH.valid(tok):          # changing the lock needs a signed-in device (and the current PIN)
                return self.send_json({"error": "locked"}, 401)
            if path == "/api/auth/set":
                AUTH.set_pin(b.get("pin"), b.get("current"))
                return self.send_json({"ok": True}, headers={"Set-Cookie": self.cookie_header(AUTH.issue())})
            if path == "/api/auth/remove":
                AUTH.remove_pin(b.get("current"))
                return self.send_json({"ok": True}, headers={"Set-Cookie": self.cookie_header("", clear=True)})
            if path in ("/api/auth/passkey/register/begin", "/api/auth/passkey/register/finish", "/api/auth/passkey/remove"):   # needs a signed-in device
                origin = self.headers.get("Origin") or ""
                if path.endswith("register/begin"):
                    return self.send_json(passkey.begin_register(AUTH, origin))
                if path.endswith("register/finish"):
                    return self.send_json({"ok": True, "passkey": passkey.finish_register(AUTH, origin, b)})
                AUTH.remove_credential(str(b.get("id", "")))
                return self.send_json({"ok": True})
            if path == "/api/auth/idle":
                AUTH.set_idle(b.get("minutes"))
                return self.send_json({"ok": True, "idle_minutes": AUTH.idle_minutes()})
            if path == "/api/auth/logout_all":
                AUTH.logout_all()
                return self.send_json({"ok": True}, headers={"Set-Cookie": self.cookie_header(AUTH.issue() if AUTH.pin_set() else "")})
        except (auth.AuthError, passkey.PasskeyError) as e:
            return self.send_json({"error": str(e), "wait": getattr(e, "wait", 0)}, 429 if getattr(e, "wait", 0) else 400)
        return self.send_error(404)

    def send_json(self, obj, code=200, headers=None):
        if isinstance(obj, dict) and isinstance(obj.get("topics"), list) and obj["topics"] and isinstance(obj["topics"][0], dict) and "tasks" in obj["topics"][0]:
            obj = {**obj, "topics": topics_admin.flag(sys.modules[__name__], obj["topics"])}      # tell the app which topics are archived
        b = json.dumps(obj).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def send_bytes(self, data, filename):
        from urllib.parse import quote
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_file_range(self, f, ctype):
        """Serves a file in pieces (HTTP Range), which is what lets an audio player jump to a point without downloading everything."""
        size = f.stat().st_size
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        if self.command == "HEAD":
            return
        with f.open("rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(65536, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def send_bytes_inline_h(self, data, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def send_bytes_inline(self, data, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/auth/passkeys":       # the list of passkeys (names and dates only) for Settings
            if not AUTH.valid(self.session_token()):
                return self.send_json({"error": "locked"}, 401)
            return self.send_json({"passkeys": [{k: c.get(k, "") for k in ("id", "name", "created", "last_used", "rp_id")} for c in AUTH.credentials()]})
        if path == "/api/auth/status":
            authed = AUTH.valid(self.session_token(), touch=False)     # (checking is not "use": the page cannot keep itself signed in by asking)
            return self.send_json({"pin_set": AUTH.pin_set(), "authed": authed, "has_passkey": AUTH.has_passkeys(), "passkey_ready": passkey.available(),
                                   **({"theme": files.load_settings()["theme"]} if files.load_settings().get("theme") else {}),   # light/dark is shared by every device (not data: the lock screen uses it too)
                                   **({"idle_minutes": AUTH.idle_minutes(), "idle_choices": list(auth.IDLE_CHOICES)} if authed and AUTH.pin_set() else {})})
        if path == "/api/google/callback":     # Google sends the browser back here. No cookie is needed (the cookie is SameSite=Strict): only a state this laptop issued is accepted, once.
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                gworkspace.auth_finish(q.get("state", ""), q.get("code", ""), q.get("error", ""))
                msg, good = "Google is connected. You can close this tab and go back to Nox.", True
            except gworkspace.GoogleError as e:
                msg, good = str(e), False
            import html as _h
            page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Nox: Google</title>"
                    "<body style='font:16px system-ui;max-width:32em;margin:12vh auto;padding:0 18px'><h2>%s</h2><p>%s</p><p><a href='/'>Back to Nox</a></p>" % (
                        "Connected" if good else "Not connected", _h.escape(msg)))
            return self.send_bytes_inline_h(page.encode("utf-8"), "text/html; charset=utf-8")
        if not self.gate(path):
            return
        if path == "/api/google/status":
            return self.send_json(gworkspace.status())
        if path == "/api/venting/history":      # (device-wide: never looks at the workspace)
            return self.send_json({"messages": venting.history(DATA), "local_only": True})
        if path == "/api/retention":            # preview only: what the clean-up would move to the trash
            return self.send_json(retention.preview(DATA))
        if path == "/api/all":                  # the All view (device-wide, read-only)
            return self.send_json(all_overview())
        if path == "/api/workspaces":          # the workspaces in use (device-wide: it works even when the app's remembered workspace is gone)
            return self.send_json(workspaces_overview())
        if path == "/api/topics":
            with LOCK:
                return self.send_json({"topics": load_topics(), "status": STATUS, "priority": PRIORITY, "kind": KIND})
        if path == "/api/quick/history":
            return self.send_json({"messages": quick_history()})
        if path == "/api/quick/context":     # how big the chat prompts are (estimated tokens) and the note kept for older turns
            return self.send_json({"quick": chatcontext.usage_report(QUICK_DIR()), "talk": chatcontext.usage_report(TALK_DIR()),
                                   "note": chatcontext.load_summary(QUICK_DIR())["text"], "talk_note": chatcontext.load_summary(TALK_DIR())["text"]})
        if path == "/api/diagram/svg":       # a quick picture of a .drawio file
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                rp = files.inside_roots(q.get("path", ""))
                if rp.suffix.lower() != ".drawio" or rp.stat().st_size > 5 * 1024 * 1024:
                    raise dio.DiagramError("That isn't a drawing I can show.")
                return self.send_bytes_inline(dio.to_svg(rp.read_text(encoding="utf-8")).encode("utf-8"), "image/svg+xml")
            except PermissionError as e:
                return self.send_json({"error": str(e)}, 403)
            except (dio.DiagramError, OSError, ValueError, KeyError) as e:
                return self.send_json({"error": str(e) or "I couldn't draw that."}, 400)
            except Exception:
                return self.send_json({"error": "I couldn't draw a picture of that file."}, 400)
        if path == "/api/oo/status":         # is the editor running, and has the open session received a save yet
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                return self.send_json({"healthy": oo.healthy(), "dio_healthy": oo.dio_healthy(), "configured": oo.configured(), **(oo.status(q["id"]) if q.get("id") else {})})
            except oo.OOError as e:
                return self.send_json({"error": str(e)}, 404)
        if path == "/api/pdf/source":        # the Word file a PDF was probably made from (same name, same folder)
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                rp = files.inside_roots(q.get("path", ""))
            except PermissionError as e:
                return self.send_json({"error": str(e)}, 403)
            stem = re.sub(r"\s*\(\d+\)$", "", rp.stem).lower()
            found = [{"name": f.name, "path": str(f)} for f in sorted(rp.parent.glob("*.docx"))
                     if re.sub(r"\s*\(\d+\)$", "", f.stem).lower() == stem and not f.name.startswith("~$")]
            return self.send_json({"candidates": found})
        if path == "/api/preview/img":       # a page picture of a change preview
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                return self.send_bytes_inline(preview.image_path(q.get("id", ""), q.get("n", "0")).read_bytes(), "image/png")
            except (FileNotFoundError, ValueError):
                return self.send_json({"error": "Not found."}, 404)
        if path == "/api/quick/pending":     # a Nox reply still being written (so a refreshed page can show "waiting" again)
            return self.send_json({"jobs": [k for k, v in list(JOBS.items()) if v.get("key") == "quick|chat" and v["status"] == "running"]})
        if path == "/api/talk/history":
            return self.send_json({"messages": quick_history(40, TALK_DIR())})
        if path == "/api/talk/threads":      # saved voice conversations
            if TALK_DIR() == QUICK_DIR():     # one shared history: the typed list already holds the voice conversations
                return self.send_json({"threads": [], "shared": True})
            return self.send_json({"threads": quick_threads(TALK_DIR()), "shared": False})
        if path == "/api/talk/thread":
            from urllib.parse import urlparse, parse_qs
            try:
                return self.send_json({"messages": quick_thread((parse_qs(urlparse(self.path).query).get("id") or [""])[0], TALK_DIR())})
            except ValueError as e:
                return self.send_json({"error": str(e)}, 404)
        if path == "/api/quick/threads":
            return self.send_json({"threads": quick_threads()})
        if path == "/api/quick/thread":
            from urllib.parse import urlparse, parse_qs
            try:
                return self.send_json({"messages": quick_thread((parse_qs(urlparse(self.path).query).get("id") or [""])[0])})
            except ValueError as e:
                return self.send_json({"error": str(e)}, 404)
        if path == "/api/chat/pending":      # replies still being written for this chat (so a refreshed page can show "waiting" again)
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            key = q.get("topic", "") + "|" + conv_id(q.get("conv"))
            return self.send_json({"jobs": [k for k, v in list(JOBS.items()) if v.get("key") == key and v["status"] == "running"]})
        if path.startswith("/api/chatjob/"):
            j = JOBS.get(path[len("/api/chatjob/"):])
            if j is None:
                return self.send_json({"status": "unknown"}, 404)
            return self.send_json({"status": j["status"], "reply": j.get("reply"), "error": j.get("error")})
        if path.startswith("/api/chat/"):
            from urllib.parse import unquote, urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            return self.send_json({"messages": load_chat(unquote(path[len("/api/chat/"):]), (q.get("conv") or [None])[0])})
        if path == "/api/convs":
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            return self.send_json({"convs": list_convs((q.get("topic") or [""])[0])})
        if path in ("/api/settings", "/api/files", "/api/file", "/api/file/download", "/api/doc/download", "/api/pdf/info"):
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                if path == "/api/settings":
                    s = files.load_settings()
                    last = ""
                    try:
                        last = Path("/mnt/c/Users/rocal/AWA-backup/backup.log").read_text(encoding="utf-8").strip().splitlines()[-1][:19]
                    except (OSError, IndexError):
                        pass
                    return self.send_json({**s, "suggestions": [x for x in files.suggestions() if x not in [f["path"] for f in s["folders"]]],
                                           "data_dir": str(DATA), "last_backup": last, "version": "Stage 2",
                                           "word_available": files.word.available(),
                                           "upload_dir": str(files.upload_dir()), "upload_default": str(files.default_upload_dir()),
                                           "claude_models": [{"id": m, "label": l} for m, l in claude_code.MODELS], "claude_efforts": claude_code.EFFORTS,
                                           "persona_default": persona.DEFAULT_STYLE})
                if path == "/api/files":
                    return self.send_json(files.list_dir(q.get("path", "")))
                if path == "/api/file":
                    return self.send_json(files.read_file(q["path"], q.get("pages") or ("1-3" if files.inside_roots(q["path"]).suffix.lower() == ".pdf" else "")))
                if path == "/api/pdf/info":     # how long is this PDF, and which pages are scans (for the page-range choice)
                    from . import docreader
                    rp = files.inside_roots(q["path"])
                    if rp.suffix.lower() not in files.READ_ONLY_EXT:
                        return self.send_json({"kind": "other"})
                    return self.send_json({**docreader.info(rp), "available": docreader.available()})
                if path == "/api/file/download":
                    rp = files.inside_roots(q["path"])
                    return self.send_bytes(rp.read_bytes(), rp.name)
                if path == "/api/doc/download":
                    d = read_doc(q["topic"], q["name"])
                    return self.send_bytes(d["body"].encode("utf-8"), d["name"] + ".md")
            except PermissionError as e:
                return self.send_json({"error": str(e)}, 403)
            except (FileNotFoundError, KeyError):
                return self.send_json({"error": "File not found."}, 404)
            except (ValueError, OSError) as e:
                return self.send_json({"error": str(e)}, 400)
        if path in ("/api/docs", "/api/doc"):
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                if path == "/api/docs":
                    return self.send_json({"docs": list_docs(q.get("topic", ""))})
                d = read_doc(q.get("topic", ""), q.get("name", ""))
                d["audio"] = meeting_audio(q.get("topic", ""), d["name"])
                return self.send_json(d)
            except FileNotFoundError:
                return self.send_json({"error": "document not found"}, 404)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 400)
        if path == "/api/meeting/audio":
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            mid = re.sub(r"[^a-z0-9]", "", q.get("id", "").lower())[:24]
            d = WS().meetings_dir(slug(q.get("topic", ""))) / mid
            f = next((p for p in d.glob("audio.*") if p.suffix.lower() in AUDIO_SUFFIXES), None) if mid and d.is_dir() else None
            if f is None:
                return self.send_json({"error": "recording not found"}, 404)
            return self.send_file_range(f, AUDIO_MIME.get(f.suffix.lower(), "application/octet-stream"))
        if path == "/api/search":
            from urllib.parse import urlparse, parse_qs
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0][:200]
            return self.send_json(search.run(sys.modules[__name__], q))
        if path == "/api/trash":
            return self.send_json({"trash": topics_admin.list_trash(sys.modules[__name__])})
        if path == "/api/backup/status":
            return self.send_json(backup_status())
        if path == "/api/jobs":
            arch = set(topics_admin._meta(sys.modules[__name__])["archived"])
            return self.send_json({"jobs": jobs.listing(sys.modules[__name__]), "topics": [t["name"] for t in load_topics() if t["name"] not in arch],
                                   "models": [{"id": m["id"], "label": m["label"]} for m in MODELS]})
        if path == "/api/stt/status":
            s = files.load_settings()
            return self.send_json({**stt.status(), "tts": bool(tts_voices()), "voices": tts_voices(), "language": s.get("stt_language", ""), "model_choice": s.get("stt_model", "turbo"),
                                   "device": s.get("stt_device", "cpu"), "keep_recordings": s.get("keep_recordings", True), "live": s.get("live_transcribe", True), "auto_tasks": s.get("auto_tasks", True), "change_intro": s.get("nox_change_intro", "describe"),
                                   "speakers_available": speakers.available(), "speaker_labels": s.get("speaker_labels", True),
                                   "voice": s.get("tts_voice"), "speed": s.get("tts_speed", 1.0)})
        if path == "/api/meeting/status":
            from urllib.parse import urlparse, parse_qs
            mid = re.sub(r"[^a-z0-9]", "", (parse_qs(urlparse(self.path).query).get("id") or [""])[0].lower())
            lv = live.get(mid)
            if mid not in MEET and lv:
                return self.send_json({"id": mid, "state": "recording", "live": lv.snapshot()})
            if mid not in MEET and (meet_root := next(WS().topics_dir().glob("*/meetings/" + mid), None)) is not None and (meet_root / "seq.txt").exists():
                return self.send_json({"id": mid, "state": "recording", "live": None})
            return self.send_json(MEET.get(mid) or {"state": "unknown"})
        if path == "/api/claude/status":
            return self.send_json(claude_code.status())
        if path == "/api/files/library":     # the Files page: recent files (read-only listing)
            return self.send_json(filelib.listing())
        if path in ("/api/drop/list", "/api/drop/download"):
            from urllib.parse import urlparse, parse_qs
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                if path == "/api/drop/list":
                    return self.send_json(dropbox.listing(q.get("path", "")))
                p = dropbox.read_for_download(q.get("path", ""))
                return self.send_bytes(p.read_bytes(), p.name)
            except FileNotFoundError:
                return self.send_json({"error": "Not found."}, 404)
            except (ValueError, OSError) as e:
                return self.send_json({"error": str(e)}, 400)
        if path == "/api/github/status":     # whether a GitHub token is saved and whose it is (never the token itself)
            return self.send_json(github.status())
        if path == "/api/nox/instructions":     # read-only: what Nox is told in each place (Settings > Nox's rules > What Nox is told)
            return self.send_json({"sections": nox_instructions()})
        if path == "/api/nox/routing":   # the user's own routing words (what sends a message to which route)
            return self.send_json({"routes": [{"id": k, **v} for k, v in routing.ROUTES.items()], "phrases": routing.load()})
        if path == "/api/teach":          # Teach Nox: the workspace's entries and the Everywhere layer
            try:
                return self.send_json(teach_overview())
            except teach.TeachError as e:
                return self.send_json({"error": str(e)}, 400)
        if path == "/api/nox/rules":     # the user's standing rules for Nox
            return self.send_json({"rules": noxrules.load(sys.modules[__name__])})
        if path == "/api/nox/review":     # the weekly review: schedule, last run, and the suggestions waiting for the user
            return self.send_json(noxreview.status(sys.modules[__name__]))
        if path == "/api/nox/actions/log":     # the logbook of everything Nox proposed, and what was accepted, done or declined
            return self.send_json({"text": noxactions.read_log(sys.modules[__name__], 200)})
        if path == "/api/cloud/log":
            p = DATA / claude_code.LOG_NAME
            return self.send_json({"text": p.read_text(encoding="utf-8") if p.exists() else "", "route": cloud.route_info(files.load_settings())})
        if path == "/api/cc/sessions":
            return self.send_json({"sessions": cc.list_sessions()})
        if path == "/api/models":
            return self.send_json({"models": MODELS, "cloud": {"available": False, "why": "Cloud needs the approval gate (Stage 4), which isn't built yet."}})
        if path == "/api/health":
            return self.send_json({"ok": True, "hermes": hermes_ok()})
        f = HERE / "static" / ("index.html" if path == "/" else path.lstrip("/"))
        try:
            f = f.resolve()
            f.relative_to((HERE / "static").resolve())
            data = f.read_bytes()
        except Exception:
            self.send_error(404)
            return
        ctype = MIME.get(f.suffix, "application/octet-stream")
        # Phones on a slow Tailscale relay: compress text files, and let the browser keep the
        # hashed build files (their names change on every deploy, so a kept copy is never stale).
        gz = False
        if f.suffix in (".js", ".css", ".html", ".svg", ".json", ".webmanifest") and len(data) > 1024 \
                and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            import gzip as _gzip
            data, gz = _gzip.compress(data, 6), True
        hashed = path.startswith("/assets/")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if hashed else "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def google_post(self, path, b):
        """Google Workspace. Reading is direct; every change is a proposal (a background job, written by the LOCAL model) that does nothing until /apply."""
        GE = gworkspace.GoogleError
        acct = str(b.get("account") or "")
        try:
            gworkspace.select(acct)
            if path == "/api/google/label":
                return self.send_json(gworkspace.set_label(b.get("label", "")))
            if path == "/api/google/client":
                return self.send_json(gworkspace.set_client(b.get("client_id", ""), b.get("client_secret", "")))
            if path == "/api/google/forget":
                return self.send_json(gworkspace.forget_client())
            if path == "/api/google/connect":
                origin = self.headers.get("Origin") or ("https://" + (self.headers.get("Host") or ""))
                return self.send_json(gworkspace.auth_start(origin, bool(b.get("edits")), acct, str(b.get("label", ""))))
            if path == "/api/google/disconnect":
                return self.send_json(gworkspace.disconnect())
            if path == "/api/google/edits":
                return self.send_json(gworkspace.set_edits(bool(b.get("on"))))
            if path == "/api/google/files":
                return self.send_json(gworkspace.list_files(str(b.get("q", "")), str(b.get("page", ""))))
            if path == "/api/google/read":
                return self.send_json(gworkspace.read_file(str(b.get("id", ""))))
            if path == "/api/google/mail":
                return self.send_json(gworkspace.list_mail(str(b.get("q", "")), str(b.get("page", ""))))
            if path == "/api/google/mail_read":
                return self.send_json(gworkspace.read_mail(str(b.get("id", ""))))
            if path == "/api/google/calendar":
                return self.send_json(gworkspace.list_events(b.get("days", 14)))
            if path in ("/api/google/propose", "/api/google/propose_event"):
                mdl = next((m for m in MODELS if m["id"] == b.get("model")), MODELS[0])["id"]
                local = lambda msgs: call_ollama(msgs, mdl)       # the local model only: Google data is never handed to the cloud route here
                if path.endswith("event"):
                    return self.send_json({"job": start_job(b["cid"], "google|propose", lambda: (gworkspace.select(acct), gworkspace.propose_event(str(b["instruction"]), local))[1])})
                return self.send_json({"job": start_job(b["cid"], "google|propose", lambda: (gworkspace.select(acct), gworkspace.propose_text(str(b["id"]), str(b["instruction"]), local))[1])})
            if path == "/api/google/apply":
                with LOCK:
                    return self.send_json(gworkspace.apply(str(b.get("pid", "")), bool(b.get("allow_formulas"))))
            if path == "/api/google/discard":
                gworkspace.discard(str(b.get("pid", "")))
                return self.send_json({"ok": True})
            if path == "/api/google/import":      # a copy of a Google file as a LOCAL-ONLY document in a topic (never overwrites one)
                r = gworkspace.read_mail(str(b.get("id", ""))) if b.get("mail") else gworkspace.read_file(str(b.get("id", "")))
                if r.get("kind") == "mail":
                    r["name"] = "Email: " + r["name"]
                topic = str(b.get("topic", ""))
                if not any(t["name"] == topic for t in load_topics()):
                    return self.send_json({"error": "Pick a topic first."}, 400)
                base = safe_name(r["name"])
                name, n = base, 2
                while doc_path(topic, name).exists():
                    name, n = "%s (%d)" % (base[:70], n), n + 1
                with LOCK:
                    write_doc(topic, name, "local-only", r["text"])
                return self.send_json({"name": name, "label": "local-only", "truncated": bool(r.get("truncated"))})
            if path in ("/api/google/upload_preview", "/api/google/upload"):
                topic, name = str(b.get("topic", "")), str(b.get("name", ""))
                tp = next((t for t in load_topics() if t["name"] == topic), None)
                if tp is None:
                    return self.send_json({"error": "unknown topic"}, 404)
                d = read_doc(topic, name)
                reasons = []
                if tp.get("label") != cloud.CLOUD_ALLOWED:
                    reasons.append("Topic “%s” is local-only, so nothing from it can be uploaded to Google." % topic)
                if d["label"] != cloud.CLOUD_ALLOWED:
                    reasons.append("Document “%s” is local-only, so it can't be uploaded to Google." % d["name"])
                h = gworkspace.text_hash(d["name"], d["body"])
                if path.endswith("preview"):
                    return self.send_json({"name": d["name"], "text": d["body"], "hash": h, "chars": len(d["body"]), "blocked": bool(reasons), "reasons": reasons,
                                           "warnings": cloud.secret_warnings(d["body"])})
                if reasons:
                    return self.send_json({"error": "Blocked: " + " ".join(reasons)}, 400)
                if not b.get("hash") or b["hash"] != h:
                    return self.send_json({"error": "The document changed since the preview, so nothing was uploaded. Please preview it again."}, 400)
                return self.send_json(gworkspace.upload_doc(d["name"], d["body"], "topic “%s”, document “%s” (%s)" % (topic, d["name"], d["label"])))
            return self.send_error(404)
        except GE as e:
            return self.send_json({"error": str(e)}, 400)
        except (KeyError, ValueError, FileNotFoundError) as e:
            return self.send_json({"error": str(e) or "Bad request."}, 400)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/auth/"):
            try:
                return self.auth_post(path, self.body())
            except ValueError:
                return self.send_json({"error": "Bad request."}, 400)
        if not (self.rec_pass(path) or self.gate(path)):
            return
        try:
            if path in ("/api/stt/transcribe", "/api/meeting/chunk", "/api/meeting/upload"):   # raw audio bytes in the body
                from urllib.parse import urlparse, parse_qs
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                n = int(self.headers.get("Content-Length") or 0)
                ctype = self.headers.get("Content-Type", "")
                if path == "/api/stt/transcribe":
                    if n > MAX_VOICE:
                        return self.send_json({"error": "That recording is too long for a voice message."}, 413)
                    tmp = DATA / "tmp"
                    tmp.mkdir(parents=True, exist_ok=True)
                    f = tmp / ("voice-%s%s" % (secrets.token_hex(4), audio_ext(ctype)))
                    f.write_bytes(self.rfile.read(n))
                    def run_voice():
                        try:
                            return stt.voice_transcribe(f, q.get("language") or files.load_settings().get("stt_language", ""), files.load_settings().get("stt_device", "cpu"))
                        finally:
                            f.unlink(missing_ok=True)
                    return self.send_json({"job": start_job(q.get("cid", ""), "voice", lambda: (lambda r: {"text": r["text"], "language": r["language"], "duration": r["duration"]})(run_voice()))})
                if n > MAX_MEETING:
                    return self.send_json({"error": "That recording is larger than %d MB." % (MAX_MEETING // 1024 // 1024)}, 413)
                topic = q["topic"]
                mid = re.sub(r"[^a-z0-9]", "", q.get("id", "").lower()) or secrets.token_hex(6)
                d = meet_dir(topic, mid)
                if path == "/api/meeting/chunk":   # a recording arrives in pieces, so a paused phone or a dropped connection loses little
                    seq = int(q.get("seq", 0))
                    ext = audio_ext(ctype, q.get("name", ""))
                    fp = d / ("audio" + ext)
                    have = int((d / "seq.txt").read_text()) if (d / "seq.txt").exists() else 0
                    if seq < have:                      # a retried piece we already have
                        return self.send_json({"ok": True, "next": have})
                    if seq > have:
                        return self.send_json({"error": "A piece of the recording is missing.", "next": have}, 409)
                    with fp.open("ab") as f:
                        f.write(self.rfile.read(n))
                    (d / "seq.txt").write_text(str(seq + 1))
                    st_ = files.load_settings()
                    lv = live.get(mid)
                    if lv:
                        lv.touch()
                    elif seq == 0 and st_.get("live_transcribe", True):
                        live.start(mid, fp, q.get("language") or st_.get("stt_language", ""), st_.get("stt_device", "cpu"))
                    return self.send_json({"ok": True, "next": seq + 1, "id": mid})
                ext = audio_ext(ctype, q.get("name", ""))      # /api/meeting/upload: a whole file at once
                fp = d / ("audio" + ext)
                fp.write_bytes(self.rfile.read(n))
                title = (q.get("title") or Path(q.get("name", "")).stem or "Meeting").strip()[:70]
                return self.send_json(meeting_start(mid, topic, title, q.get("language", ""), q.get("conv"), fp, spk_count(q.get("speakers"))))
            if path == "/api/drop/upload":      # raw bytes in the body; ?path= is the folder, ?name= the file name
                from urllib.parse import urlparse, parse_qs
                n = int(self.headers.get("Content-Length") or 0)
                if n > dropbox.MAX_FILE:
                    return self.send_json({"error": "That file is larger than %d MB." % (dropbox.MAX_FILE // 1024 // 1024)}, 413)
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                try:
                    return self.send_json(dropbox.upload(q.get("path", ""), q.get("name", ""), self.rfile.read(n)))
                except (ValueError, FileNotFoundError, OSError) as e:
                    return self.send_json({"error": str(e) or "Not found."}, 400)
            if path == "/api/upload":  # raw file bytes in the body, the file name in ?name=
                from urllib.parse import urlparse, parse_qs
                n = int(self.headers.get("Content-Length") or 0)
                if n > files.MAX_UPLOAD:
                    return self.send_json({"error": "That file is larger than %d MB." % (files.MAX_UPLOAD // 1024 // 1024)}, 413)
                q = parse_qs(urlparse(self.path).query)
                name = (q.get("name") or [""])[0]
                topic = (q.get("topic") or [""])[0]
                topic = topic if any(t["name"] == topic for t in load_topics()) else ""
                return self.send_json(files.save_upload(name, self.rfile.read(n), filing.upload_folder(WS(), topic)))
            b = self.body()
            if self._rec and (re.sub(r"[^a-z0-9]", "", str(b.get("id", "")).lower()) != self._rec[0] or b.get("topic") != self._rec[1]):
                return self.send_json({"error": "locked"}, 401)      # a recording pass covers only its own recording
            if path == "/api/settings/upload_dir":
                return self.send_json(files.set_upload_dir(b.get("path", ""), bool(b.get("move", True))))
            if path == "/api/venting":
                model = b.get("model") if b.get("model") in {m["id"] for m in MODELS} else MODELS[0]["id"]
                text = str(b.get("text", ""))
                return self.send_json({"job": start_job(b["cid"], "venting|chat", lambda: venting.ask(DATA, text, lambda msgs: call_ollama(msgs, model, 0.6), files.load_settings()))})
            if path == "/api/retention/apply":      # moves (never erases) what the preview listed
                return self.send_json(retention.apply(DATA))
            if path.startswith("/api/workspaces/"):
                try:
                    workspaces_change(path.rsplit("/", 1)[1], b)
                except wsstore.WorkspaceError as e:
                    return self.send_json({"error": str(e)}, 400)
                return self.send_json(workspaces_overview())
            if path == "/api/chat":
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: ask_hermes(b["topic"], b["text"], b.get("model"), b.get("conv")))})
            if path == "/api/quick":
                return self.send_json({"job": start_job(b["cid"], "quick|chat", lambda: ask_quick(b["text"], b.get("model"), bool(b.get("acting")) and noxactions.wants_actions(str(b["text"]), quick_history(10))))})
            if path in ("/api/quick/tasks", "/api/quick/actions") and b.get("log") in ("quick", "talk"):   # the card first, then Nox's reply describing it
                text = str(b.get("text", "")).strip()[:2000]
                kind = "tasks" if path.endswith("/tasks") else "actions"
                return self.send_json({"job": start_job(b["cid"], ("quick|chat" if b["log"] == "quick" else "talk|" + kind),
                                                        lambda: propose_with_reply(text, b.get("model"), b["log"], kind, b.get("topic", ""), bool(b.get("auto"))))})
            if path == "/api/quick/tasks":     # tasks Nox proposes from what was just said; nothing is added until the user confirms in the app
                text = str(b.get("text", "")).strip()[:2000]
                hist = quick_history(10)
                if hist and hist[-1]["role"] == "assistant":       # (the reply to this message may already be saved: the request is what came before it)
                    hist = hist[:-1]
                if hist and hist[-1]["role"] == "user" and hist[-1]["content"].strip() == text:
                    hist = hist[:-1]
                return self.send_json({"job": start_job(b["cid"], "quick|tasks", lambda: noxtasks.propose(sys.modules[__name__], text, hist, b.get("model"), b.get("topic", ""), bool(b.get("auto"))))})
            if path == "/api/quick/actions":     # a batch of file/task actions Nox proposes; NOTHING runs until /api/nox/actions/apply (the user's Accept)
                text = str(b.get("text", "")).strip()[:2000]
                hist = quick_history(10)
                if hist and hist[-1]["role"] == "assistant":
                    hist = hist[:-1]
                if hist and hist[-1]["role"] == "user" and hist[-1]["content"].strip() == text:
                    hist = hist[:-1]
                return self.send_json({"job": start_job(b["cid"], "quick|actions", lambda: noxactions.propose(sys.modules[__name__], text, hist, b.get("model")))})
            if path == "/api/nox/actions/apply":     # the Accept button: only the plan id and the ticked rows come from the app; the laptop kept the plan itself
                try:      # (no LOCK here: noxactions takes the data lock row by row, because the topic actions take it themselves)
                    return self.send_json(noxactions.apply(sys.modules[__name__], b.get("plan", ""), b.get("accept") or [], str(b.get("said") or "")[:200]))
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/nox/actions/cascade":     # the button on a refused archive: a NEW list (task + what waits on it); nothing runs until Accept on that list
                try:
                    return self.send_json(noxactions.cascade(sys.modules[__name__], b.get("offer", "")))
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path.startswith("/api/teach/"):
                try:
                    if path == "/api/teach/test":
                        return self.send_json(teach_test(b))
                    if path == "/api/teach/history":
                        ws, _sh = teach_stores()
                        return self.send_json({"history": ws.history_list(), "everywhere": _sh.history_list(50)})
                    if path == "/api/teach/undo":      # b: {"layer": "workspace"|"everywhere", "n": line number}
                        ws, _sh = teach_stores()
                        (_sh if b.get("layer") == "everywhere" else ws).undo(int(b.get("n", -1)))
                        return self.send_json(teach_overview())
                    if path == "/api/teach/remember/draft":     # the local model proposes ONE entry from the exchange; nothing is saved
                        d = teach.draft_from_exchange(lambda m: call_ollama(m, MODELS[0]["id"], 0.2), b.get("user", ""), b.get("reply", ""), b.get("correction", ""))
                        d["scope"] = {"workspace": workspace.current_id(), **({"topic": b["topic"]} if b.get("topic") else {})}
                        return self.send_json({"draft": d})
                    if path == "/api/teach/remember/save":      # only on the user's tap: the checks run first, a privacy note needs "confirm"
                        ws, _sh = teach_stores()
                        e = b.get("entry") or {}
                        text = str(e.get("text") or e.get("phrase") or "")
                        note = teach.privacy_flag(text)
                        if note and not b.get("confirm"):
                            return self.send_json({"needs_confirm": note})
                        everywhere = (e.get("scope") or {}).get("workspace") == "*"
                        if e.get("kind") == "instruction" and noxrules.locked_problem(text):
                            raise teach.TeachError(noxrules.locked_problem(text))
                        (_sh if everywhere else ws).add(e, source="remember")
                        return self.send_json(dict(teach_overview(), saved=True))
                    if path == "/api/teach/check":      # before saving: conflicts, the privacy note, and (optionally) a model check
                        return self.send_json(teach_check(b))
                    if path in ("/api/teach/entry-update", "/api/teach/entry-remove"):     # any entry of this workspace (Disable older, Delete...)
                        ws, _sh = teach_stores()
                        if path.endswith("update"):
                            ws.update(str(b.get("id", "")), {k: b[k] for k in ("enabled", "text", "phrase") if k in b})
                        else:
                            ws.remove(str(b.get("id", "")))
                        return self.send_json(teach_overview())
                    teach_change(path.rsplit("/", 1)[1], b)
                    return self.send_json(teach_overview())
                except teach.TeachError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/nox/routing/save":     # replace the user's routing phrases (cleaned: length, duplicates, unknown routes)
                return self.send_json({"phrases": routing.save(b.get("phrases"))})
            if path == "/api/nox/routing/test":     # the Settings test box: which route would this sentence take, and why
                return self.send_json({"routes": routing.explain(str(b.get("text", ""))[:2000])})
            if path in ("/api/nox/rules/add", "/api/nox/rules/update", "/api/nox/rules/remove", "/api/nox/rules/accept", "/api/nox/rules/order"):   # (no LOCK here: noxrules takes it)
                me = sys.modules[__name__]
                try:
                    if path.endswith("/add"):
                        return self.send_json({"rule": noxrules.add(me, b.get("text", ""), b.get("scope", ""), where=b.get("where", ""))})
                    if path.endswith("/update"):
                        return self.send_json({"rule": noxrules.update(me, str(b.get("id", "")), b.get("text"), b.get("scope"), b.get("where"), b.get("on"))})
                    if path.endswith("/order"):
                        return self.send_json({"rules": noxrules.reorder(me, b.get("ids") or [])})
                    if path.endswith("/remove"):
                        return self.send_json({"ok": noxrules.remove(me, str(b.get("id", "")))})
                    return self.send_json(noxrules.accept(me, b.get("id", ""), b.get("chosen") or []))
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path.startswith("/api/nox/review/"):     # nothing here changes a rule unless the user ticked it and tapped Accept
                me = sys.modules[__name__]
                try:
                    if path == "/api/nox/review/settings":
                        return self.send_json(noxreview.set_schedule(me, b.get("enabled"), b.get("weekday"), b.get("time")))
                    if path == "/api/nox/review/run":
                        return self.send_json({"job": start_job(b["cid"], "nox|review", lambda: noxreview.review(me, "now"))})
                    if path == "/api/nox/review/accept":
                        return self.send_json(noxreview.accept(me, b.get("chosen") or []))
                    if path == "/api/nox/review/dismiss":
                        return self.send_json(noxreview.dismiss(me, b.get("ids") or []))
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/nox/rules/suggest":     # Nox reads the recent chats and suggests rules; nothing is saved until /api/nox/rules/accept
                return self.send_json({"job": start_job(b["cid"], "nox|rules", lambda: noxrules.suggest(sys.modules[__name__], b.get("model")))})
            if path == "/api/nox/actions/decline":
                return self.send_json(noxactions.decline(sys.modules[__name__], b.get("plan", ""), str(b.get("said") or "")[:200]))
            if path == "/api/talk":   # streamed: one JSON line per spoken sentence, so the voice can start before the reply is finished
                g = talk_stream(str(b.get("text", "")).strip()[:2000], b.get("model"))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                try:
                    for ev in g:
                        self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass   # the client interrupted or left
                finally:
                    g.close()
                return
            if path == "/api/talk/clear":      # a new voice conversation; the current one is kept as a saved thread
                return self.send_json({"ok": True, "saved": quick_clear(TALK_DIR())})
            if path == "/api/quick/clear":
                return self.send_json({"ok": True, "saved": quick_clear()})
            if path in ("/api/quick/thread/open", "/api/quick/thread/delete"):
                try:
                    return self.send_json({"ok": (quick_continue if path.endswith("/open") else quick_delete)(b.get("id"))})
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 404)
            if path == "/api/conv/new":
                with LOCK:
                    convs = load_convs(b["topic"])
                    ex = next((c for c in convs if b.get("task_id") and c.get("task_id") == b["task_id"]), None)
                    if ex is None:  # one conversation per task: asking again just reopens it
                        ex = {"id": secrets.token_hex(4), "title": (b.get("title") or "New chat").strip()[:60] or "New chat",
                              "task_id": b.get("task_id", ""), "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
                        convs.append(ex)
                        save_convs(b["topic"], convs)
                return self.send_json({"conv": ex})
            if path == "/api/conv/rename":
                with LOCK:
                    convs = load_convs(b["topic"])
                    for c in convs:
                        if c["id"] == conv_id(b["conv"]):
                            c["title"] = (b["title"].strip()[:60] or c["title"])
                    save_convs(b["topic"], convs)
                return self.send_json({"convs": list_convs(b["topic"])})
            if path == "/api/conv/delete":
                with LOCK:  # moved to a trash folder, never erased
                    cid = conv_id(b["conv"])
                    if cid == GENERAL:
                        return self.send_json({"error": "The General chat can't be deleted."}, 400)
                    save_convs(b["topic"], [c for c in load_convs(b["topic"]) if c["id"] != cid])
                    p = chat_path(b["topic"], cid)
                    if p.exists():
                        t = chats_dir(b["topic"]) / ".trash"
                        t.mkdir(exist_ok=True)
                        os.replace(p, t / (time.strftime("%Y%m%d-%H%M%S-") + p.name))
                return self.send_json({"convs": list_convs(b["topic"])})
            if path == "/api/settings/folder/add":
                return self.send_json(files.add_folder(b["path"]))
            if path == "/api/settings/folder/remove":
                return self.send_json(files.remove_folder(b["path"]))
            if path == "/api/settings/set":
                s = files.load_settings()
                if b.get("theme") in ("auto", "light", "dark"):
                    s["theme"] = b["theme"]
                if "ask_overwrite" in b:
                    s["ask_overwrite"] = bool(b["ask_overwrite"])
                if "track_changes" in b:
                    s["track_changes"] = bool(b["track_changes"])
                if b.get("docx_engine") in ("auto", "xml"):
                    s["docx_engine"] = b["docx_engine"]
                if b.get("claude_model") in {m for m, _ in claude_code.MODELS}:
                    s["claude_model"] = b["claude_model"]
                if b.get("claude_effort") in claude_code.EFFORTS:
                    s["claude_effort"] = b["claude_effort"]
                if b.get("stt_language") in ("", "en", "tl", "any"):
                    s["stt_language"] = b["stt_language"]
                if b.get("stt_device") in ("cpu", "cuda"):
                    s["stt_device"] = b["stt_device"]
                if b.get("stt_model") in stt.CHOICES and (b["stt_model"] == "turbo" or stt.large_available()):
                    s["stt_model"] = b["stt_model"]
                    stt.stop_voice_worker()      # the next dictation loads the chosen model
                if "speaker_labels" in b:
                    s["speaker_labels"] = bool(b["speaker_labels"])
                if "live_transcribe" in b:
                    s["live_transcribe"] = bool(b["live_transcribe"])
                if "keep_recordings" in b:
                    s["keep_recordings"] = bool(b["keep_recordings"])
                if "auto_tasks" in b:
                    s["auto_tasks"] = bool(b["auto_tasks"])
                if b.get("nox_change_intro") in noxactions.INTRO_MODES:
                    s["nox_change_intro"] = b["nox_change_intro"]
                if b.get("tts_voice") in tts_voices():
                    s["tts_voice"] = b["tts_voice"]
                if "tts_speed" in b:
                    try:
                        s["tts_speed"] = max(0.6, min(1.6, float(b["tts_speed"])))
                    except (TypeError, ValueError):
                        pass
                if "persona_enabled" in b:
                    s["persona_enabled"] = bool(b["persona_enabled"])
                for k in persona.ADD_KEYS.values():     # additions to her attitude: the fixed checks can't be talked away
                    bad = noxrules.locked_problem(b[k]) if isinstance(b.get(k), str) else ""
                    if bad:
                        return self.send_json({"error": bad.replace("That can't be a rule", "That can't be part of her attitude").replace("; rules can change how she words or chooses changes, not skip the card", "")}, 400)
                if b.get("persona_reset"):      # back to the built-in attitude: every addition cleared (name, address and notes stay)
                    for k in persona.ADD_KEYS.values():
                        s[k] = ""
                    s["persona_style"] = ""
                for k, n in persona.LIMITS.items():
                    if k in b and isinstance(b[k], str):
                        s[k] = b[k].strip()[:n]
                files.save_settings(s)
                return self.send_json(s)
            if path == "/api/meeting/summarize":   # minutes or action items from a transcript, written by the local model
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|minutes", lambda: minutes.run(sys.modules[__name__], b["topic"], b["name"], b["kind"], b.get("model")))})
            if path in ("/api/topic/rename", "/api/topic/archive", "/api/topic/trash", "/api/trash/restore", "/api/trash/purge"):
                me = sys.modules[__name__]
                try:
                    if path == "/api/topic/rename":
                        topics_admin.rename(me, b["name"], b["new"])
                    elif path == "/api/topic/archive":
                        topics_admin.set_archived(me, b["name"], bool(b.get("archived", True)))
                    elif path == "/api/topic/trash":
                        topics_admin.trash(me, b["name"])
                    elif path == "/api/trash/restore":
                        _, restored = topics_admin.restore(me, b["id"])
                        return self.send_json({"topics": load_topics(), "trash": topics_admin.list_trash(me), "restored_as": restored})
                    else:
                        if b.get("confirm") is not True:
                            return self.send_json({"error": "Deleting for good needs your confirmation."}, 400)
                        topics_admin.purge(me, b["id"])
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
                return self.send_json({"topics": load_topics(), "trash": topics_admin.list_trash(me)})
            if path == "/api/backup/run":
                return self.send_json({"started": backup_now(), **backup_status()})
            if path == "/api/job":          # create or change a scheduled job
                try:
                    j = jobs.upsert(sys.modules[__name__], b["job"])
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
                return self.send_json({"job": j, "jobs": jobs.listing(sys.modules[__name__])})
            if path == "/api/job/delete":
                jobs.delete(sys.modules[__name__], b["id"])
                return self.send_json({"jobs": jobs.listing(sys.modules[__name__])})
            if path == "/api/job/run":      # run now, in the background (the job list shows when it is finished)
                jid = re.sub(r"[^a-z0-9]", "", str(b.get("id", "")).lower())
                if not any(j["id"] == jid for j in jobs.load(sys.modules[__name__])):
                    return self.send_json({"error": "No such job."}, 404)
                if jid in jobs.RUNNING:
                    return self.send_json({"error": "This job is already running."}, 409)
                threading.Thread(target=workspace.carry(jobs.run), args=(sys.modules[__name__], jid, "manual"), daemon=True).start()
                return self.send_json({"ok": True})
            if path == "/api/meeting/speakers":   # rename "Speaker 1" -> "Jon" throughout a transcript
                topic, name = b["topic"], b["name"]
                mapping = {k: v.strip()[:40] for k, v in (b.get("map") or {}).items() if isinstance(v, str) and v.strip() and "*" not in v and ":" not in v and "\n" not in v}
                with LOCK:
                    d = read_doc(topic, name)
                    new = speakers.rename(d["body"], mapping)
                    if new != d["body"]:
                        write_doc(topic, name, d["label"], new)
                return self.send_json({"ok": True})
            if path == "/api/meeting/cancel":   # a recording that was thrown away: stop the live transcription and delete the pieces
                lv = live.get(re.sub(r"[^a-z0-9]", "", b["id"].lower()))
                if lv:
                    lv.cancel()
                d = meet_dir(b["topic"], b["id"])
                if not any(m.get("id") == re.sub(r"[^a-z0-9]", "", b["id"].lower()) for m in MEET.values()):
                    shutil.rmtree(d, ignore_errors=True)
                recpass.end(mid=re.sub(r"[^a-z0-9]", "", b["id"].lower()))
                return self.send_json({"ok": True})
            if path == "/api/meeting/warm":   # recording is starting: load the model now so the first words appear sooner
                st_ = files.load_settings()
                mid = re.sub(r"[^a-z0-9]", "", b["id"].lower())
                if st_.get("live_transcribe", True) and mid:
                    live.start(mid, meet_dir(b["topic"], mid), b.get("language") or st_.get("stt_language", ""), st_.get("stt_device", "cpu"))
                return self.send_json({"ok": True, "pass": recpass.issue(mid, b["topic"]) if mid else ""})
            if path == "/api/meeting/finish":   # the recording has been uploaded piece by piece: start transcribing
                d = meet_dir(b["topic"], b["id"])
                audio = next((p for p in d.glob("audio.*")), None)
                if audio is None or audio.stat().st_size < 2000:
                    return self.send_json({"error": "No recording was received."}, 400)
                started = meeting_start(re.sub(r"[^a-z0-9]", "", b["id"].lower()), b["topic"], (b.get("title") or "Meeting").strip()[:70],
                                        b.get("language", ""), b.get("conv"), audio, spk_count(b.get("speakers")))
                recpass.end(mid=started["id"])
                return self.send_json({"id": started["id"], "state": started["state"]})
            if path == "/api/tts":
                if not b.get("text", "").strip():
                    return self.send_json({"error": "Nothing to say."}, 400)
                return self.send_bytes_inline(tts_speak(b["text"], b.get("voice"), b.get("speed")), "audio/mpeg")
            if path == "/api/cloud/preview":
                return self.send_json(cloud_preview(b["action"]))
            if path == "/api/cloud/send":
                if b.get("approved") is not True or not b.get("hash"):   # enforced here as well as in the app
                    return self.send_json({"error": "Nothing is sent to the cloud without your approval of the preview."}, 403)
                return self.send_json({"job": start_job(b["cid"], b["action"].get("topic", "") + "|cloud", lambda: cloud_send(b["action"], b["hash"]))})
            if path == "/api/topic/label":
                if b.get("label") not in LABELS:
                    return self.send_json({"error": "Unknown label."}, 400)
                with LOCK:
                    topics = load_topics()
                    tp = next(t for t in topics if t["name"] == b["name"])
                    tp["label"] = b["label"]
                    save_topics(topics)
                return self.send_json({"topics": topics})
            if path == "/api/repo/claude":
                if b.get("approved") is not True:   # enforced here as well as in the app
                    return self.send_json({"error": "Claude Code is only used after you approve each question."}, 403)
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: ask_claude_code(
                    b["topic"], b.get("conv"), b["path"], b["question"], True))})
            if path == "/api/repo/ask":
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: ask_repo(
                    b["topic"], b.get("conv"), b["path"], b["question"], b.get("model")))})
            if path == "/api/doc/ask":
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: ask_doc(
                    b["topic"], b.get("conv"), b["name"], b["question"], b.get("model")))})
            if path in ("/api/drop/mkdir", "/api/drop/rename", "/api/drop/move", "/api/drop/delete"):
                try:
                    with LOCK:
                        if path == "/api/drop/mkdir":
                            r = dropbox.mkdir(b.get("path", ""), b.get("name", ""))
                        elif path == "/api/drop/rename":
                            r = dropbox.rename(b.get("path", ""), b.get("name", ""))
                        elif path == "/api/drop/move":
                            r = dropbox.move(b.get("path", ""), b.get("to", ""))
                        else:
                            r = dropbox.delete(b.get("path", ""))
                    return self.send_json(r)
                except (ValueError, FileNotFoundError, OSError) as e:
                    return self.send_json({"error": str(e) or "Not found."}, 400)
            if path.startswith("/api/google/"):
                return self.google_post(path, b)
            if path == "/api/github/connect":    # checks the pasted token with GitHub, then keeps it (mode 600) on this laptop
                try:
                    return self.send_json({"user": github.connect(b.get("token", "")), **github.status()})
                except github.GitHubError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/github/disconnect":
                github.forget_token()
                return self.send_json(github.status())
            if path == "/api/github/repos":
                try:
                    return self.send_json({"repos": github.list_repos()})
                except github.GitHubError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/github/clone":      # a read-only copy into <AWA data>/projects (a background job: big repositories take a while)
                spec = str(b.get("repo", ""))
                github.parse_spec(spec)          # refuse anything that isn't a GitHub repository before a job starts
                return self.send_json({"job": start_job(b["cid"], "github|clone", lambda: github.clone(spec))})
            if path == "/api/cc/attach":
                summary, msgs, total = cc.transcript(b["session_id"], int(b["last_n"]) if b.get("last_n") else None)
                if not msgs:
                    raise ValueError("That conversation has no readable messages.")
                title = summary["title"]
                base = safe_name("Claude Code - " + title[:50])
                name, n = base, 1
                while doc_path(b["topic"], name).exists():
                    n += 1
                    name = "%s (%d)" % (base, n)
                with LOCK:
                    topics = load_topics()
                    tp = next(t for t in topics if t["name"] == b["topic"])
                    write_doc(b["topic"], name, "local-only", cc.to_markdown(summary, msgs, total))
                    tp["tasks"].append(clean_task({"title": "🔗 " + title[:70], "kind": "dev", "status": "done", "doc": name,
                                                    "notes": "Claude Code · %s · %d messages" % (summary["project"], len(msgs))}))
                    save_topics(topics)
                    append_chat(b["topic"], "user", "🔗 Attach Claude Code conversation: %s" % title, b.get("conv"))
                    append_chat(b["topic"], "assistant", "Attached “%s” (%d messages)." % (name, len(msgs)), b.get("conv"),
                                doc={"name": name, "label": "local-only"})
                return self.send_json({"name": name, "messages": len(msgs), "total": total, "title": title, "topics": topics})
            if path == "/api/file/ask":
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: ask_file(
                    b["topic"], b.get("conv"), b["path"], b["question"], b.get("model"), None, b.get("pages", "")))})
            if path == "/api/image/ask":
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: ask_image(b["topic"], b.get("conv"), b["path"], b["question"]))})
            if path == "/api/file/propose":
                mdl = next((m for m in MODELS if m["id"] == b.get("model")), MODELS[0])["id"]
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|doc", lambda: files.propose(
                    b["path"], b["instruction"], lambda msgs: call_ollama(msgs, mdl)))})
            if path == "/api/oo/open":           # a working copy for the editor (your file is not touched)
                try:
                    m = oo.open_session(b["path"])
                    host = (self.headers.get("Host") or "localhost").split(":")[0]
                    local = host in ("localhost", "127.0.0.1")
                    # phones use their own address (:8445, same editor) so their saved editor preferences start fresh with the slim phone layout
                    origin = "http://localhost:%d" % oo.EDITOR_PORT if local else "https://%s:%d" % (host, 8445 if b.get("mobile") else 8443)
                    return self.send_json({"sid": m["sid"], "name": m["name"], "origin": origin, "config": oo.editor_config(m["sid"], None, bool(b.get("mobile")))})
                except (oo.OOError, PermissionError) as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/dio/open":          # a working copy of a drawing for the draw.io editor
                try:
                    rp = files.inside_roots(b["path"])
                    if rp.suffix.lower() != ".drawio":
                        raise oo.OOError("That isn't a drawing (.drawio).")
                    m = oo.open_session(b["path"])
                    host = (self.headers.get("Host") or "localhost").split(":")[0]
                    origin = "http://localhost:%d" % oo.DIO_PORT if host in ("localhost", "127.0.0.1") else "https://%s:8444" % host
                    return self.send_json({"sid": m["sid"], "name": m["name"], "origin": origin, "xml": oo.work_file(m["sid"]).read_text(encoding="utf-8")})
                except (oo.OOError, PermissionError) as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/dio/save":          # the editor saved: keep it as the working copy
                try:
                    return self.send_json(oo.save_xml(b["id"], b.get("xml", "")))
                except oo.OOError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/dio/export":        # a PNG or SVG made by the editor, saved next to the drawing as a new file
                import base64
                try:
                    m = oo.meta(b["id"])
                    fmt = b.get("format")
                    raw = b.get("data", "")
                    blob = base64.b64decode(raw.split(",", 1)[1] if raw.startswith("data:") else raw) if fmt == "png" else None
                    if fmt == "png" and not (blob and blob[1:4] == b"PNG"):
                        raise oo.OOError("That isn't a PNG picture.")
                    if fmt == "svg":
                        blob = (base64.b64decode(raw.split(",", 1)[1]) if raw.startswith("data:") else raw.encode("utf-8"))
                        if b"<svg" not in blob[:2000]:
                            raise oo.OOError("That isn't an SVG picture.")
                    if fmt not in ("png", "svg") or len(blob) > 20 * 1024 * 1024:
                        raise oo.OOError("Choose PNG or SVG (up to 20 MB).")
                    rp = files.inside_roots(m["orig"])
                    t, n = rp.with_suffix("." + fmt), 1
                    while t.exists():
                        n += 1
                        t = rp.with_name("%s (%d).%s" % (rp.stem, n, fmt))
                    t.write_bytes(blob)
                    return self.send_json({"path": str(t), "name": t.name})
                except (oo.OOError, PermissionError, ValueError) as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/diagram/make":      # "/diagram Name: description" in Chat
                nm, ds = str(b.get("name", "")).strip(), str(b.get("description", "")).strip()[:3000]
                if not ds:
                    return self.send_json({"error": "Say what the diagram should show."}, 400)
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|" + conv_id(b.get("conv")), lambda: make_diagram(b["topic"], b.get("conv"), nm, ds, b.get("model")))})
            if path == "/api/oo/ask":            # a question about the document being edited (local model only)
                q = str(b.get("question", "")).strip()
                if not q:
                    return self.send_json({"error": "Type a question first."}, 400)
                try:
                    oo.meta(b["id"])
                except oo.OOError as e:
                    return self.send_json({"error": str(e)}, 400)
                mdl = next((m for m in MODELS if m["id"] == b.get("model")), MODELS[0])["id"]
                return self.send_json({"job": start_job(b["cid"], "oo|ask", lambda: {"text": call_ollama(oo.ask_prompt(oo.doc_text(b["id"]), q, str(b.get("selection", "")), b.get("history") or []), mdl, 0.3).strip()})})
            if path == "/api/oo/finish":         # put the edited copy into your folder: overwrite (backup kept) or a new copy
                try:
                    with LOCK:
                        return self.send_json(oo.finish(b["id"], b.get("mode", "copy")))
                except (oo.OOError, PermissionError, RuntimeError) as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/oo/cancel":
                try:
                    return self.send_json({"ok": oo.cancel(b["id"])})
                except oo.OOError as e:
                    return self.send_json({"error": str(e)}, 400)
            if path == "/api/file/preview":      # what the proposed change will look like (a temporary copy, rendered by Office)
                return self.send_json({"job": start_job(b["cid"], b.get("topic", "") + "|preview", lambda: preview.preview(
                    b["path"], b["plan"], b["sha"], b.get("mark", True), bool(b.get("allow_formulas"))))})
            if path == "/api/file/export_pdf":   # a PDF of a finished Word/Excel/PowerPoint file, saved next to it as a new file
                files.inside_roots(b["path"])
                return self.send_json({"job": start_job(b["cid"], b.get("topic", "") + "|export", lambda: preview.export_pdf(b["path"]))})
            if path == "/api/file/save":
                with LOCK:
                    r = files.save(b["path"], b["plan"], b["sha"], b.get("mode", "overwrite"),
                                   {"mark": b.get("mark"), "allow_formulas": bool(b.get("allow_formulas"))})
                    if b.get("topic") and b.get("chat_instruction"):
                        append_chat(b["topic"], "user", "📁 %s: %s" % (Path(b["path"]).name, b["chat_instruction"]), b.get("conv"))
                        append_chat(b["topic"], "assistant", ("Changed “%s”." if r["mode"] == "overwrite" else "Saved a changed copy: “%s”.") % r["name"],
                                    b.get("conv"), file={"path": r["path"], "name": r["name"]})
                return self.send_json(r)
            if path == "/api/doc/propose":
                return self.send_json({"job": start_job(b["cid"], b["topic"] + "|doc", lambda: propose_doc(b["topic"], b["name"], b["instruction"], b.get("model"), None, str(b["draft"])[:60000] if b.get("draft") else None))})
            if path == "/api/doc/save":
                with LOCK:
                    write_doc(b["topic"], b["name"], b["label"] if "label" in b else doc_label_or_default(b["topic"], b["name"]), b["body"])
                    d = read_doc(b["topic"], b["name"])
                    if b.get("chat_instruction"):  # saved from the chat: leave a record there, with a link
                        append_chat(b["topic"], "user", "📄 %s: %s" % (d["name"], b["chat_instruction"]), b.get("conv"))
                        append_chat(b["topic"], "assistant", "Saved “%s” (%s)." % (d["name"], d["label"]), b.get("conv"),
                                    doc={"name": d["name"], "label": d["label"]})
                return self.send_json(d)
            if path == "/api/doc/label":
                with LOCK:
                    d = read_doc(b["topic"], b["name"])
                    write_doc(b["topic"], b["name"], b["label"], d["body"])
                return self.send_json(read_doc(b["topic"], b["name"]))
            if path == "/api/doc/delete":
                with LOCK:  # moved to .trash, never destroyed
                    p = doc_path(b["topic"], b["name"])
                    tdir = docs_dir(b["topic"]) / ".trash"
                    tdir.mkdir(parents=True, exist_ok=True)
                    os.replace(p, tdir / (time.strftime("%Y%m%d-%H%M%S-") + p.name))
                return self.send_json({"docs": list_docs(b["topic"])})
            if path == "/api/doc/restore":
                with LOCK:
                    vp = docs_dir(b["topic"]) / ".versions" / safe_name(b["name"]) / (re.sub(r"[^0-9-]", "", b["version"]) + ".md")
                    label, body = parse_doc(vp.read_text(encoding="utf-8"))
                    write_doc(b["topic"], b["name"], label, body)
                return self.send_json(read_doc(b["topic"], b["name"]))
            with LOCK:
                topics = load_topics()
                if path == "/api/topic":
                    name = b["name"].strip()
                    if not name or any(t["name"] == name for t in topics):
                        return self.send_json({"error": "empty or duplicate topic name"}, 400)
                    topics.append({"name": name, "label": WS().default_label(), "features": b.get("features", []), "tasks": []})
                elif path == "/api/task":  # create or update
                    task_save(topics, b["topic"], b["task"])
                elif path == "/api/task/delete":
                    tp = next(t for t in topics if t["name"] == b["topic"])
                    taskrules.check_remove(tp, b["id"], "deleted")      # unfinished work waiting on it: refused with a plain message
                    tp["tasks"] = [x for x in tp["tasks"] if x["id"] != b["id"]]
                    taskrules.forget(tp, b["id"])
                elif path == "/api/task/move":     # put a task just before another one (or at the end)
                    tp = next(t for t in topics if t["name"] == b["topic"])
                    taskrules.move(tp, b["id"], b.get("before", ""))
                elif path == "/api/topic/delete":
                    topics = [t for t in topics if t["name"] != b["name"]]
                else:
                    return self.send_error(404)
                save_topics(topics)
            return self.send_json({"topics": topics})
        except StopIteration:
            return self.send_json({"error": "unknown topic"}, 404)
        except taskrules.TaskRuleError as e:
            return self.send_json({"error": str(e)}, 400)
        except workspace.WorkspaceRequired:
            return self.send_json({"error": "Say which workspace.", "code": "workspace_required"}, 400)
        except Exception as e:
            return self.send_json({"error": str(e)}, 500)


def _in_workspace(fn):
    """Run a request handler inside the workspace the request names (see H.bind_workspace)."""
    def run(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/") and not path.startswith(("/api/auth/", "/api/workspaces", "/api/venting", "/api/all", "/api/retention")) and not self.bind_workspace():
            return
        try:
            return fn(self)
        except workspace.WorkspaceRequired:
            return self.send_json({"error": "Say which workspace.", "code": "workspace_required"}, 400)
        finally:
            workspace.unbind()
    run.__name__ = fn.__name__
    return run


H.do_GET = _in_workspace(H.do_GET)
H.do_POST = _in_workspace(H.do_POST)


class OOBridge(BaseHTTPRequestHandler):
    """What the ONLYOFFICE container talks to: it fetches the working copy of a file and posts its saves. Nothing else is answered, and every
    request needs a signed link that expires (see oo.py). No cookies, no other AWA data, no other paths."""

    def log_message(self, fmt, *args):
        pass

    def _reply(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _parts(self):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        bits = u.path.strip("/").split("/")
        q = parse_qs(u.query)
        return bits, (q.get("t") or [""])[0]

    def do_GET(self):
        bits, t = self._parts()
        if len(bits) == 3 and bits[0] == "oo" and bits[1] == "file" and oo.link_ok(bits[2], "file", t):
            try:
                data = oo.work_file(bits[2]).read_bytes()
            except (oo.OOError, OSError):
                return self._reply(404, b'{"error":"gone"}')
            return self._reply(200, data, "application/octet-stream")
        return self._reply(403, b'{"error":"no"}')

    def do_POST(self):
        bits, t = self._parts()
        if len(bits) == 3 and bits[0] == "oo" and bits[1] == "callback" and oo.link_ok(bits[2], "callback", t):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 1024 * 1024:
                    return self._reply(413, b'{"error":1}')
                body = json.loads(self.rfile.read(n) or b"{}")
                res = oo.handle_callback(bits[2], body, self.headers.get("Authorization", ""))
            except (ValueError, oo.OOError, OSError, urllib.error.URLError):
                res = {"error": 1}
            return self._reply(200, json.dumps(res).encode())
        return self._reply(403, b'{"error":"no"}')


def start_oo_bridge():
    """Listens on all interfaces (the Docker container is not on 127.0.0.1) but answers only signed editor requests. Off until the editor is set up."""
    if not oo.configured():
        return None
    try:
        b = ThreadingHTTPServer(("0.0.0.0", oo.BRIDGE_PORT), OOBridge)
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
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"AWA on http://127.0.0.1:{PORT}  data={DATA}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
