"""Sending messages: the quick chat, Talk, and the chats inside a topic.

A reply takes a while, so most of these start a background job and answer with its id.
"""
import os
import secrets
import time

from ... import noxactions, noxtasks, server
from ..common import Body, Params, Refused, Reply, chat_key, job, json_lines, workspace_router

router = workspace_router()
routers = [router]


# ---------- jobs ----------

@router.get("/chatjob/{job_id:path}")
def job_result(job_id: str):
    found = server.JOBS.get(job_id)
    if found is None:
        return Reply({"status": "unknown"}, 404)
    return {"status": found["status"], "reply": found.get("reply"), "error": found.get("error")}


def running_jobs(key):
    """Replies still being written, so a refreshed page can show "waiting" again."""
    return {"jobs": [k for k, v in list(server.JOBS.items()) if v.get("key") == key and v["status"] == "running"]}


# ---------- quick chat and Talk ----------

@router.get("/quick/pending")
def quick_pending():
    return running_jobs("quick|chat")


@router.post("/quick")
def quick(body: Body):
    def answer():
        acting = bool(body.get("acting")) and noxactions.wants_actions(str(body["text"]), server.quick_history(10))
        return server.ask_quick(body["text"], body.get("model"), acting)

    return job(body["cid"], "quick|chat", answer)


@router.post("/talk")
def talk(body: Body):
    """Streamed: one line per spoken sentence, so the voice can start before the reply is finished."""
    return json_lines(server.talk_stream(str(body.get("text", "")).strip()[:2000], body.get("model")))


def card_with_reply(body, kind):
    """The card first, then Nox's reply describing it."""
    text = str(body.get("text", "")).strip()[:2000]
    key = "quick|chat" if body["log"] == "quick" else "talk|" + kind
    return job(body["cid"], key, lambda: server.propose_with_reply(text, body.get("model"), body["log"], kind, body.get("topic", ""), bool(body.get("auto"))))


def history_before(text):
    """The recent chat up to (not including) this message; the reply to it may already be saved."""
    history = server.quick_history(10)
    if history and history[-1]["role"] == "assistant":
        history = history[:-1]
    if history and history[-1]["role"] == "user" and history[-1]["content"].strip() == text:
        history = history[:-1]
    return history


@router.post("/quick/tasks")
def propose_tasks(body: Body):
    """Tasks Nox proposes from what was just said. Nothing is added until you confirm in the app."""
    if body.get("log") in ("quick", "talk"):
        return card_with_reply(body, "tasks")
    text = str(body.get("text", "")).strip()[:2000]
    history = history_before(text)
    return job(body["cid"], "quick|tasks", lambda: noxtasks.propose(server, text, history, body.get("model"), body.get("topic", ""), bool(body.get("auto"))))


@router.post("/quick/actions")
def propose_actions(body: Body):
    """A batch of file and task actions Nox proposes. NOTHING runs until /api/nox/actions/apply (your Accept)."""
    if body.get("log") in ("quick", "talk"):
        return card_with_reply(body, "actions")
    text = str(body.get("text", "")).strip()[:2000]
    history = history_before(text)
    return job(body["cid"], "quick|actions", lambda: noxactions.propose(server, text, history, body.get("model")))


# ---------- chats inside a topic ----------

@router.post("/chat")
def send(body: Body):
    return job(body["cid"], chat_key(body), lambda: server.ask_hermes(body["topic"], body["text"], body.get("model"), body.get("conv")))


@router.get("/chat/pending")
def chat_pending(q: Params):
    return running_jobs(q.get("topic", "") + "|" + server.conv_id(q.get("conv")))


@router.get("/chat/{topic:path}")        # keep below /chat/pending
def messages(topic: str, q: Params):
    return {"messages": server.load_chat(topic, q.get("conv"))}


@router.get("/convs")
def conversations(q: Params):
    return {"convs": server.list_convs(q.get("topic", ""))}


@router.post("/conv/new")
def new_chat(body: Body):
    with server.LOCK:
        convs = server.load_convs(body["topic"])
        found = next((c for c in convs if body.get("task_id") and c.get("task_id") == body["task_id"]), None)
        if found is None:       # one conversation per task: asking again just reopens it
            found = {"id": secrets.token_hex(4), "title": (body.get("title") or "New chat").strip()[:60] or "New chat",
                     "task_id": body.get("task_id", ""), "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
            convs.append(found)
            server.save_convs(body["topic"], convs)
    return {"conv": found}


@router.post("/conv/rename")
def rename_chat(body: Body):
    with server.LOCK:
        convs = server.load_convs(body["topic"])
        for c in convs:
            if c["id"] == server.conv_id(body["conv"]):
                c["title"] = body["title"].strip()[:60] or c["title"]
        server.save_convs(body["topic"], convs)
    return {"convs": server.list_convs(body["topic"])}


@router.post("/conv/delete")
def delete_chat(body: Body):
    """Moved to a trash folder, never erased."""
    with server.LOCK:
        cid = server.conv_id(body["conv"])
        if cid == server.GENERAL:
            raise Refused(400, "The General chat can't be deleted.")
        server.save_convs(body["topic"], [c for c in server.load_convs(body["topic"]) if c["id"] != cid])
        path = server.chat_path(body["topic"], cid)
        if path.exists():
            trash = server.chats_dir(body["topic"]) / ".trash"
            trash.mkdir(exist_ok=True)
            os.replace(path, trash / (time.strftime("%Y%m%d-%H%M%S-") + path.name))
    return {"convs": server.list_convs(body["topic"])}
