"""What the routes share.

A typical route:

    router = workspace_router()                 # needs a signed-in device; works inside the chosen workspace

    @router.post("/conv/rename")                # served at /api/conv/rename
    def rename_chat(body: Body):                # `body` is the JSON the app sent
        ...
        return {"convs": ...}                   # sent back as JSON

To answer with an error: raise Refused(400, "Say what went wrong.")
"""
import asyncio
import contextvars
import functools
import json
import re
import threading
from typing import Annotated
from urllib.parse import parse_qs, quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.routing import APIRoute

from .. import server, taskrules, topics_admin, workspace


# ---------- answers ----------

class Reply(JSONResponse):
    """Every JSON answer. Never cached; a list of topics also says which ones are archived."""

    def __init__(self, content=None, status_code=200, headers=None, **kw):
        super().__init__(content, status_code=status_code, headers={"Cache-Control": "no-store", **(headers or {})}, **kw)

    def render(self, content):
        topics = content.get("topics") if isinstance(content, dict) else None
        if isinstance(topics, list) and topics and isinstance(topics[0], dict) and "tasks" in topics[0]:
            content = {**content, "topics": topics_admin.flag(server, topics)}
        return json.dumps(content).encode()


class Refused(Exception):
    """Stop here and send this error to the app."""

    def __init__(self, status, error, **extra):
        super().__init__(error)
        self.status = status
        self.body = {"error": error, **extra}


def send_data(data, content_type, **headers):
    """A picture, a sound or a page made on the spot."""
    return Response(data, headers={"Content-Type": content_type, "Cache-Control": "no-store", **headers})


def download(data, filename):
    """A file the browser saves under this name."""
    return send_data(data, "application/octet-stream", **{"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename)})


def json_lines(events):
    """Streams one line of JSON per event, as each one is ready."""
    context = contextvars.copy_context()            # so the events are produced in this request's workspace

    async def lines():
        loop = asyncio.get_running_loop()
        ready = asyncio.Queue()
        gone = threading.Event()

        def hand_over(item):
            try:
                loop.call_soon_threadsafe(ready.put_nowait, item)
            except RuntimeError:                    # the server is shutting down
                gone.set()

        def produce():                              # one thread from start to end, because the events may hold a lock
            try:
                for event in events:
                    if gone.is_set():               # the app interrupted or left
                        break
                    hand_over((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            finally:
                events.close()
                hand_over(None)

        threading.Thread(target=context.run, args=(produce,), daemon=True).start()
        try:
            while (line := await ready.get()) is not None:
                yield line
        finally:
            gone.set()

    return StreamingResponse(lines(), headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def job(cid, key, work):
    """Slow work (anything that waits for a model) runs in the background; the app asks /api/chatjob/<id> for the result."""
    return {"job": server.start_job(cid, key, work)}


def chat_key(body):
    return body["topic"] + "|" + server.conv_id(body.get("conv"))


def clean_id(text):
    """A recording id: lower-case letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def local_model(requested):
    """The model the app asked for, or the default local one."""
    return next((m for m in server.MODELS if m["id"] == requested), server.MODELS[0])["id"]


# ---------- what the app sent ----------

async def json_body(request: Request):
    try:
        return json.loads(await request.body() or b"{}")
    except ValueError as e:
        raise Refused(500, str(e))


def query(request: Request):
    """The part of the address after the ?, as a dictionary (empty values are left out)."""
    return {k: v[0] for k, v in parse_qs(request.url.query).items()}


Body = Annotated[dict, Depends(json_body)]
Params = Annotated[dict, Depends(query)]


# ---------- who may ask ----------

def session_token(request: Request):
    return request.cookies.get(server.COOKIE, "")


def unlocked(request: Request):
    """The PIN lock: with a PIN set, no data leaves the server for a device that has not signed in."""
    if not server.AUTH.valid(session_token(request)):
        raise Refused(401, "locked")


async def use_workspace(request: Request):
    """Every request works inside one workspace: the X-Workspace header (or ?ws=). An unknown or archived one is refused.
    Naming none is fine while there is only one; with several, touching a workspace's data is refused until the app says which."""
    asked = request.headers.get("X-Workspace", "").strip() or request.query_params.get("ws", "").strip()
    try:
        workspace.bind(workspace.resolve(asked or None, server.DATA))
    except workspace.WorkspaceError:
        raise Refused(400, "Unknown workspace.", code="workspace_unknown")


# ---------- routers ----------

def _explain_errors(endpoint):
    """Turns the usual failures into a message the app can show."""

    @functools.wraps(endpoint)
    def run(*args, **kwargs):
        try:
            return endpoint(*args, **kwargs)
        except Refused as e:
            return Reply(e.body, e.status)
        except StopIteration:                       # next(...) found no topic with that name
            return Reply({"error": "unknown topic"}, 404)
        except taskrules.TaskRuleError as e:
            return Reply({"error": str(e)}, 400)
        except workspace.WorkspaceRequired:
            return Reply({"error": "Say which workspace.", "code": "workspace_required"}, 400)
        except Exception as e:
            return Reply({"error": str(e)}, 500)

    return run


class NoxRoute(APIRoute):
    def __init__(self, path, endpoint, **kwargs):
        super().__init__(path, _explain_errors(endpoint), **kwargs)


def _router(*checks):
    return APIRouter(prefix="/api", route_class=NoxRoute, dependencies=[Depends(c) for c in checks])


def workspace_router():
    """The normal kind: a signed-in device, working inside one workspace."""
    return _router(unlocked, use_workspace)


def device_router():
    """For things that belong to the whole device rather than one workspace. Needs a signed-in device."""
    return _router(unlocked)


def open_router(*checks):
    """NOT behind the PIN lock. Only for signing in, and for routes that bring their own check."""
    return _router(*checks)


def add_error_replies(app):
    """For failures that happen before a route starts (the checks above)."""

    @app.exception_handler(Refused)
    def refused(request, e):
        return Reply(e.body, e.status)

    @app.exception_handler(workspace.WorkspaceRequired)
    def which_workspace(request, e):
        return Reply({"error": "Say which workspace.", "code": "workspace_required"}, 400)

    @app.exception_handler(Exception)
    def went_wrong(request, e):
        return Reply({"error": str(e)}, 500)
