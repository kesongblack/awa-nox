"""Nox's saved conversations: the typed chat and Talk (voice)."""
from fastapi import APIRouter, Depends

from ... import server
from ..common import Refused, chosen_workspace, in_workspace, unlocked

# Every route here needs a signed-in device.
router = APIRouter(prefix="/api", dependencies=[Depends(unlocked)])


@router.get("/quick/history")
def quick_history(workspace=Depends(chosen_workspace)):
    with in_workspace(workspace):
        return {"messages": server.quick_history()}


@router.get("/quick/threads")
def quick_threads(workspace=Depends(chosen_workspace)):
    with in_workspace(workspace):
        return {"threads": server.quick_threads()}


@router.get("/quick/thread")
def quick_thread(id: str = "", workspace=Depends(chosen_workspace)):
    with in_workspace(workspace):
        try:
            return {"messages": server.quick_thread(id)}
        except ValueError as e:
            raise Refused(404, str(e))


@router.get("/talk/history")
def talk_history(workspace=Depends(chosen_workspace)):
    with in_workspace(workspace):
        return {"messages": server.quick_history(40, server.TALK_DIR())}


@router.get("/talk/threads")
def talk_threads(workspace=Depends(chosen_workspace)):
    with in_workspace(workspace):
        if server.TALK_DIR() == server.QUICK_DIR():   # one shared history: the typed list already holds the voice conversations
            return {"threads": [], "shared": True}
        return {"threads": server.quick_threads(server.TALK_DIR()), "shared": False}


@router.get("/talk/thread")
def talk_thread(id: str = "", workspace=Depends(chosen_workspace)):
    with in_workspace(workspace):
        try:
            return {"messages": server.quick_thread(id, server.TALK_DIR())}
        except ValueError as e:
            raise Refused(404, str(e))
