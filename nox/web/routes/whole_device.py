"""Things that belong to the whole device, not to one workspace: the workspace list, the All view,
the venting chat and the clean-up of old files."""
from ... import files, phrases, retention, server, venting, wsstore
from ..common import Body, Refused, device_router, job

router = device_router()
routers = [router]


@router.get("/workspaces")
def workspaces():
    return server.workspaces_overview()


@router.post("/workspaces/{action:path}")
def change_workspaces(action: str, body: Body):
    try:
        server.workspaces_change(action, body)
    except wsstore.WorkspaceError as e:
        raise Refused(400, str(e))
    return server.workspaces_overview()


@router.get("/all")
def all_view():
    """Read-only view across every workspace."""
    return server.all_overview()


@router.get("/venting/phrases")
def venting_phrases():
    return {"phrases": phrases.private_phrases(server.DATA), "story": phrases.story_phrases(server.DATA)}


@router.get("/venting/history")
def venting_history():
    return {"messages": venting.history(server.DATA), "local_only": True}


@router.post("/venting")
def vent(body: Body):
    """The venting chat: always the local model, never the cloud."""
    known = {m["id"] for m in server.MODELS}
    model = body.get("model") if body.get("model") in known else server.MODELS[0]["id"]
    text = str(body.get("text", ""))

    def answer():
        return venting.ask(server.DATA, text, lambda messages: server.call_ollama(messages, model, 0.6), files.load_settings())

    return job(body["cid"], "venting|chat", answer)


@router.get("/retention")
def retention_preview():
    """What the clean-up would move to the trash. Nothing is changed."""
    return retention.preview(server.DATA)


@router.post("/retention/apply")
def retention_apply():
    """Moves (never erases) what the preview listed."""
    return retention.apply(server.DATA)
