"""Everything that can leave the laptop towards Claude (only after you approve it), Claude Code conversations,
questions about a code folder, and GitHub."""
from contextlib import contextmanager

from ... import claude_code, cloud, files, github, server
from ... import claude_history as cc
from ..common import Body, Refused, chat_key, job, workspace_router

router = workspace_router()
routers = [router]


# ---------- the cloud ----------

@router.get("/claude/status")
def claude_status():
    return claude_code.status()


@router.get("/cloud/log")
def cloud_log():
    path = server.DATA / claude_code.LOG_NAME
    return {"text": path.read_text(encoding="utf-8") if path.exists() else "", "route": cloud.route_info(files.load_settings())}


@router.post("/cloud/preview")
def preview(body: Body):
    return server.cloud_preview(body["action"])


@router.post("/cloud/send")
def send(body: Body):
    if body.get("approved") is not True or not body.get("hash"):   # enforced here as well as in the app
        raise Refused(403, "Nothing is sent to the cloud without your approval of the preview.")
    return job(body["cid"], body["action"].get("topic", "") + "|cloud", lambda: server.cloud_send(body["action"], body["hash"]))


# ---------- questions about a code folder ----------

@router.post("/repo/claude")
def ask_claude_about_code(body: Body):
    if body.get("approved") is not True:   # enforced here as well as in the app
        raise Refused(403, "Claude Code is only used after you approve each question.")
    return job(body["cid"], chat_key(body), lambda: server.ask_claude_code(body["topic"], body.get("conv"), body["path"], body["question"], True))


@router.post("/repo/ask")
def ask_about_code(body: Body):
    return job(body["cid"], chat_key(body), lambda: server.ask_repo(body["topic"], body.get("conv"), body["path"], body["question"], body.get("model")))


# ---------- Claude Code conversations ----------

@router.get("/cc/sessions")
def claude_code_sessions():
    return {"sessions": cc.list_sessions()}


@router.post("/cc/attach")
def attach_session(body: Body):
    """Saves a Claude Code conversation into a topic, as a local-only document and a finished task."""
    summary, messages, total = cc.transcript(body["session_id"], int(body["last_n"]) if body.get("last_n") else None)
    if not messages:
        raise ValueError("That conversation has no readable messages.")
    title = summary["title"]
    base = server.safe_name("Claude Code - " + title[:50])
    name, n = base, 1
    while server.doc_path(body["topic"], name).exists():
        n += 1
        name = "%s (%d)" % (base, n)
    with server.LOCK:
        topics = server.load_topics()
        topic = next(t for t in topics if t["name"] == body["topic"])
        server.write_doc(body["topic"], name, "local-only", cc.to_markdown(summary, messages, total))
        topic["tasks"].append(server.clean_task({"title": "🔗 " + title[:70], "kind": "dev", "status": "done", "doc": name,
                                                 "notes": "Claude Code · %s · %d messages" % (summary["project"], len(messages))}))
        server.save_topics(topics)
        server.append_chat(body["topic"], "user", "🔗 Attach Claude Code conversation: %s" % title, body.get("conv"))
        server.append_chat(body["topic"], "assistant", "Attached “%s” (%d messages)." % (name, len(messages)), body.get("conv"),
                           doc={"name": name, "label": "local-only"})
    return {"name": name, "messages": len(messages), "total": total, "title": title, "topics": topics}


# ---------- GitHub ----------

@contextmanager
def github_errors():
    try:
        yield
    except github.GitHubError as e:
        raise Refused(400, str(e))


@router.get("/github/status")
def github_status():
    """Whether a GitHub token is saved and whose it is (never the token itself)."""
    return github.status()


@router.post("/github/connect")
def github_connect(body: Body):
    """Checks the pasted token with GitHub, then keeps it (mode 600) on this laptop."""
    with github_errors():
        return {"user": github.connect(body.get("token", "")), **github.status()}


@router.post("/github/disconnect")
def github_disconnect():
    github.forget_token()
    return github.status()


@router.post("/github/repos")
def github_repos():
    with github_errors():
        return {"repos": github.list_repos()}


@router.post("/github/clone")
def github_clone(body: Body):
    """A read-only copy into <Nox data>/projects, as a background job."""
    spec = str(body.get("repo", ""))
    github.parse_spec(spec)          # refuse anything that isn't a GitHub repository before a job starts
    return job(body["cid"], "github|clone", lambda: github.clone(spec))
