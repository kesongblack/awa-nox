"""Documents inside a topic."""
import os
import re
import time

from ... import server
from ..common import Body, Params, Refused, chat_key, download, job, workspace_router
from .files import file_errors

router = workspace_router()
routers = [router]


@router.get("/docs")
def documents(q: Params):
    try:
        return {"docs": server.list_docs(q.get("topic", ""))}
    except FileNotFoundError:
        raise Refused(404, "document not found")
    except ValueError as e:
        raise Refused(400, str(e))


@router.get("/doc")
def document(q: Params):
    try:
        doc = server.read_doc(q.get("topic", ""), q.get("name", ""))
        doc["audio"] = server.meeting_audio(q.get("topic", ""), doc["name"])
        return doc
    except FileNotFoundError:
        raise Refused(404, "document not found")
    except ValueError as e:
        raise Refused(400, str(e))


@router.get("/doc/download")
def download_document(q: Params):
    with file_errors():
        doc = server.read_doc(q["topic"], q["name"])
        return download(doc["body"].encode("utf-8"), doc["name"] + ".md")


@router.post("/doc/ask")
def ask_about_document(body: Body):
    return job(body["cid"], chat_key(body), lambda: server.ask_doc(body["topic"], body.get("conv"), body["name"], body["question"], body.get("model")))


@router.post("/doc/propose")
def propose_change(body: Body):
    def propose():
        draft = str(body["draft"])[:60000] if body.get("draft") else None
        return server.propose_doc(body["topic"], body["name"], body["instruction"], body.get("model"), None, draft)

    return job(body["cid"], body["topic"] + "|doc", propose)


@router.post("/doc/save")
def save_document(body: Body):
    with server.LOCK:
        label = body["label"] if "label" in body else server.doc_label_or_default(body["topic"], body["name"])
        server.write_doc(body["topic"], body["name"], label, body["body"])
        doc = server.read_doc(body["topic"], body["name"])
        if body.get("chat_instruction"):        # saved from the chat: leave a record there, with a link
            server.append_chat(body["topic"], "user", "📄 %s: %s" % (doc["name"], body["chat_instruction"]), body.get("conv"))
            server.append_chat(body["topic"], "assistant", "Saved “%s” (%s)." % (doc["name"], doc["label"]), body.get("conv"),
                               doc={"name": doc["name"], "label": doc["label"]})
    return doc


@router.post("/doc/label")
def label_document(body: Body):
    with server.LOCK:
        doc = server.read_doc(body["topic"], body["name"])
        server.write_doc(body["topic"], body["name"], body["label"], doc["body"])
    return server.read_doc(body["topic"], body["name"])


@router.post("/doc/delete")
def delete_document(body: Body):
    """Moved to .trash, never destroyed."""
    with server.LOCK:
        path = server.doc_path(body["topic"], body["name"])
        trash = server.docs_dir(body["topic"]) / ".trash"
        trash.mkdir(parents=True, exist_ok=True)
        os.replace(path, trash / (time.strftime("%Y%m%d-%H%M%S-") + path.name))
    return {"docs": server.list_docs(body["topic"])}


@router.post("/doc/restore")
def restore_version(body: Body):
    with server.LOCK:
        version = re.sub(r"[^0-9-]", "", body["version"]) + ".md"
        old = server.docs_dir(body["topic"]) / ".versions" / server.safe_name(body["name"]) / version
        label, text = server.parse_doc(old.read_text(encoding="utf-8"))
        server.write_doc(body["topic"], body["name"], label, text)
    return server.read_doc(body["topic"], body["name"])
