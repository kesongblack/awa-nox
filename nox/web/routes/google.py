"""Google Drive, Gmail and Calendar. Reading is direct; every change is a proposal (written by the LOCAL model)
that does nothing until you apply it."""
import html
from contextlib import contextmanager

from fastapi import Request

from ... import cloud, gworkspace, server
from ..common import Body, Params, Refused, job, local_model, open_router, send_data, use_workspace, workspace_router

router = workspace_router()
callback = open_router(use_workspace)       # no cookie is needed here (see below)
routers = [callback, router]


@callback.get("/google/callback")
def connected(q: Params):
    """Google sends the browser back here. The sign-in cookie does not come along (it is SameSite=Strict), so instead
    only a state this laptop issued is accepted, once."""
    try:
        gworkspace.auth_finish(q.get("state", ""), q.get("code", ""), q.get("error", ""))
        title, message = "Connected", "Google is connected. You can close this tab and go back to Nox."
    except gworkspace.GoogleError as e:
        title, message = "Not connected", str(e)
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Nox: Google</title>"
            "<body style='font:16px system-ui;max-width:32em;margin:12vh auto;padding:0 18px'><h2>%s</h2><p>%s</p><p><a href='/'>Back to Nox</a></p>"
            % (title, html.escape(message)))
    return send_data(page.encode("utf-8"), "text/html; charset=utf-8", **{"Referrer-Policy": "no-referrer"})


@router.get("/google/status")
def status():
    return gworkspace.status()


@contextmanager
def google_account(body):
    """Works with the account the request names, and explains what went wrong."""
    account = str(body.get("account") or "")
    try:
        gworkspace.select(account)
        yield account
    except gworkspace.GoogleError as e:
        raise Refused(400, str(e))
    except (KeyError, ValueError, FileNotFoundError) as e:
        raise Refused(400, str(e) or "Bad request.")


# ---------- connecting ----------

@router.post("/google/label")
def set_label(body: Body):
    with google_account(body):
        return gworkspace.set_label(body.get("label", ""))


@router.post("/google/client")
def set_client(body: Body):
    with google_account(body):
        return gworkspace.set_client(body.get("client_id", ""), body.get("client_secret", ""))


@router.post("/google/forget")
def forget_client(body: Body):
    with google_account(body):
        return gworkspace.forget_client()


@router.post("/google/connect")
def connect(body: Body, request: Request):
    with google_account(body) as account:
        origin = request.headers.get("Origin") or ("https://" + request.headers.get("Host", ""))
        return gworkspace.auth_start(origin, bool(body.get("edits")), account, str(body.get("label", "")))


@router.post("/google/disconnect")
def disconnect(body: Body):
    with google_account(body):
        return gworkspace.disconnect()


@router.post("/google/edits")
def allow_edits(body: Body):
    with google_account(body):
        return gworkspace.set_edits(bool(body.get("on")))


# ---------- reading ----------

@router.post("/google/files")
def drive_files(body: Body):
    with google_account(body):
        return gworkspace.list_files(str(body.get("q", "")), str(body.get("page", "")))


@router.post("/google/read")
def drive_file(body: Body):
    with google_account(body):
        return gworkspace.read_file(str(body.get("id", "")))


@router.post("/google/mail")
def mail(body: Body):
    with google_account(body):
        return gworkspace.list_mail(str(body.get("q", "")), str(body.get("page", "")))


@router.post("/google/mail_read")
def mail_message(body: Body):
    with google_account(body):
        return gworkspace.read_mail(str(body.get("id", "")))


@router.post("/google/calendar")
def calendar(body: Body):
    with google_account(body):
        return gworkspace.list_events(body.get("days", 14))


# ---------- changes: propose, then apply ----------

def local_only(body):
    """The local model only: Google data is never handed to the cloud route here."""
    mdl = local_model(body.get("model"))
    return lambda msgs: server.call_ollama(msgs, mdl)


@router.post("/google/propose")
def propose_text(body: Body):
    with google_account(body) as account:
        ask = local_only(body)

        def propose():
            gworkspace.select(account)
            return gworkspace.propose_text(str(body["id"]), str(body["instruction"]), ask)

        return job(body["cid"], "google|propose", propose)


@router.post("/google/propose_event")
def propose_event(body: Body):
    with google_account(body) as account:
        ask = local_only(body)

        def propose():
            gworkspace.select(account)
            return gworkspace.propose_event(str(body["instruction"]), ask)

        return job(body["cid"], "google|propose", propose)


@router.post("/google/apply")
def apply(body: Body):
    with google_account(body), server.LOCK:
        return gworkspace.apply(str(body.get("pid", "")), bool(body.get("allow_formulas")))


@router.post("/google/discard")
def discard(body: Body):
    with google_account(body):
        gworkspace.discard(str(body.get("pid", "")))
        return {"ok": True}


# ---------- between Google and your topics ----------

@router.post("/google/import")
def import_file(body: Body):
    """A copy of a Google file or email as a LOCAL-ONLY document in a topic (never overwrites one)."""
    with google_account(body):
        item = str(body.get("id", ""))
        found = gworkspace.read_mail(item) if body.get("mail") else gworkspace.read_file(item)
        if found.get("kind") == "mail":
            found["name"] = "Email: " + found["name"]
        topic = str(body.get("topic", ""))
        if not any(t["name"] == topic for t in server.load_topics()):
            raise Refused(400, "Pick a topic first.")
        base = server.safe_name(found["name"])
        name, n = base, 2
        while server.doc_path(topic, name).exists():
            name, n = "%s (%d)" % (base[:70], n), n + 1
        with server.LOCK:
            server.write_doc(topic, name, "local-only", found["text"])
        return {"name": name, "label": "local-only", "truncated": bool(found.get("truncated"))}


def upload_check(body):
    """The document to upload, and the reasons (if any) it must not leave the laptop."""
    topic, name = str(body.get("topic", "")), str(body.get("name", ""))
    found = next((t for t in server.load_topics() if t["name"] == topic), None)
    if found is None:
        raise Refused(404, "unknown topic")
    doc = server.read_doc(topic, name)
    reasons = []
    if found.get("label") != cloud.CLOUD_ALLOWED:
        reasons.append("Topic “%s” is local-only, so nothing from it can be uploaded to Google." % topic)
    if doc["label"] != cloud.CLOUD_ALLOWED:
        reasons.append("Document “%s” is local-only, so it can't be uploaded to Google." % doc["name"])
    return topic, doc, reasons


@router.post("/google/upload_preview")
def upload_preview(body: Body):
    with google_account(body):
        _, doc, reasons = upload_check(body)
        return {"name": doc["name"], "text": doc["body"], "hash": gworkspace.text_hash(doc["name"], doc["body"]), "chars": len(doc["body"]),
                "blocked": bool(reasons), "reasons": reasons, "warnings": cloud.secret_warnings(doc["body"])}


@router.post("/google/upload")
def upload(body: Body):
    """Only a cloud-allowed document from a cloud-allowed topic, and only the exact text you previewed."""
    with google_account(body):
        topic, doc, reasons = upload_check(body)
        if reasons:
            raise Refused(400, "Blocked: " + " ".join(reasons))
        if not body.get("hash") or body["hash"] != gworkspace.text_hash(doc["name"], doc["body"]):
            raise Refused(400, "The document changed since the preview, so nothing was uploaded. Please preview it again.")
        return gworkspace.upload_doc(doc["name"], doc["body"], "topic “%s”, document “%s” (%s)" % (topic, doc["name"], doc["label"]))
