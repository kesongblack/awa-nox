"""Nox's saved conversations: the typed chat and Talk (voice)."""
from ... import chatcontext, server
from ..common import Body, Refused, workspace_router

router = workspace_router()
routers = [router]


@router.get("/quick/history")
def quick_history():
    return {"messages": server.quick_history()}


@router.get("/quick/threads")
def quick_threads():
    return {"threads": server.quick_threads()}


@router.get("/quick/thread")
def quick_thread(id: str = ""):
    try:
        return {"messages": server.quick_thread(id)}
    except ValueError as e:
        raise Refused(404, str(e))


@router.post("/quick/clear")
def new_conversation():
    """The current conversation is kept as a saved thread."""
    return {"ok": True, "saved": server.quick_clear()}


@router.post("/quick/thread/open")
def continue_thread(body: Body):
    try:
        return {"ok": server.quick_continue(body.get("id"))}
    except ValueError as e:
        raise Refused(404, str(e))


@router.post("/quick/thread/delete")
def delete_thread(body: Body):
    try:
        return {"ok": server.quick_delete(body.get("id"))}
    except ValueError as e:
        raise Refused(404, str(e))


@router.get("/talk/history")
def talk_history():
    return {"messages": server.quick_history(40, server.TALK_DIR())}


@router.get("/talk/threads")
def talk_threads():
    if server.TALK_DIR() == server.QUICK_DIR():   # one shared history: the typed list already holds the voice conversations
        return {"threads": [], "shared": True}
    return {"threads": server.quick_threads(server.TALK_DIR()), "shared": False}


@router.get("/talk/thread")
def talk_thread(id: str = ""):
    try:
        return {"messages": server.quick_thread(id, server.TALK_DIR())}
    except ValueError as e:
        raise Refused(404, str(e))


@router.post("/talk/clear")
def new_voice_conversation():
    return {"ok": True, "saved": server.quick_clear(server.TALK_DIR())}


@router.get("/quick/context")
def prompt_size():
    """How big the chat prompts are (estimated tokens) and the note kept for older turns."""
    return {"quick": chatcontext.usage_report(server.QUICK_DIR()), "talk": chatcontext.usage_report(server.TALK_DIR()),
            "note": chatcontext.load_summary(server.QUICK_DIR())["text"], "talk_note": chatcontext.load_summary(server.TALK_DIR())["text"]}
