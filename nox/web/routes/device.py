"""Things that belong to the whole device, not to one workspace: the workspace list, the All view,
the venting chat and the clean-up of old files."""
from fastapi import APIRouter, Depends

from ... import files, retention, server, venting, wsstore
from ..common import Refused, json_body, unlocked

router = APIRouter(prefix="/api", dependencies=[Depends(unlocked)])


@router.get("/workspaces")
def workspaces():
    return server.workspaces_overview()


@router.post("/workspaces/{action}")
def change_workspaces(action: str, body: dict = Depends(json_body)):
    try:
        server.workspaces_change(action, body)
    except wsstore.WorkspaceError as e:
        raise Refused(400, str(e))
    return server.workspaces_overview()


@router.get("/all")
def all_view():
    """Read-only view across every workspace."""
    return server.all_overview()


@router.get("/venting/history")
def venting_history():
    return {"messages": venting.history(server.DATA), "local_only": True}


@router.post("/venting")
def vent(body: dict = Depends(json_body)):
    """The venting chat: always the local model, never the cloud."""
    known = {m["id"] for m in server.MODELS}
    model = body.get("model") if body.get("model") in known else server.MODELS[0]["id"]
    text = str(body.get("text", ""))

    def answer():
        return venting.ask(server.DATA, text, lambda messages: server.call_ollama(messages, model, 0.6), files.load_settings())

    return {"job": server.start_job(body["cid"], "venting|chat", answer)}


@router.get("/retention")
def retention_preview():
    """What the clean-up would move to the trash. Nothing is changed."""
    return retention.preview(server.DATA)


@router.post("/retention/apply")
def retention_apply():
    """Moves (never erases) what the preview listed."""
    return retention.apply(server.DATA)
