"""What the routes share.

    unlocked          refuses a device that has not signed in, while a PIN is set
    chosen_workspace  which workspace the request is about (X-Workspace header or ?ws=)
    in_workspace      run a block of code inside that workspace
    Reply             every JSON answer (never cached)
"""
import json
from contextlib import contextmanager

from fastapi import Request
from fastapi.responses import JSONResponse

from .. import server, workspace


class Reply(JSONResponse):
    def __init__(self, content=None, status_code=200, headers=None, **kw):
        super().__init__(content, status_code=status_code, headers={"Cache-Control": "no-store", **(headers or {})}, **kw)

    def render(self, content):
        return json.dumps(content).encode()


class Refused(Exception):
    """Stop here and send this error to the app."""

    def __init__(self, status, error, **extra):
        super().__init__(error)
        self.status = status
        self.body = {"error": error, **extra}


def unlocked(request: Request):
    """The PIN lock: with a PIN set, no data leaves the server for a device that has not signed in."""
    if not server.AUTH.valid(request.cookies.get(server.COOKIE, "")):
        raise Refused(401, "locked")


def chosen_workspace(request: Request):
    """The workspace named by the request. An unknown or archived one is refused. None means the request did not say and
    there are several: touching a workspace's data is then refused too."""
    asked = request.headers.get("X-Workspace", "").strip() or request.query_params.get("ws", "").strip()
    try:
        return workspace.resolve(asked or None, server.DATA)
    except workspace.WorkspaceError:
        raise Refused(400, "Unknown workspace.", code="workspace_unknown")


@contextmanager
def in_workspace(workspace_id):
    """Everything inside this block reads and writes that workspace's data."""
    workspace.bind(workspace_id)
    try:
        yield
    finally:
        workspace.unbind()


async def json_body(request: Request):
    try:
        return json.loads(await request.body() or b"{}")
    except ValueError as e:
        raise Refused(500, str(e))


def add_error_replies(app):
    @app.exception_handler(Refused)
    def refused(request, e):
        return Reply(e.body, e.status)

    @app.exception_handler(workspace.WorkspaceRequired)
    def which_workspace(request, e):
        return Reply({"error": "Say which workspace.", "code": "workspace_required"}, 400)

    @app.exception_handler(Exception)
    def went_wrong(request, e):
        return Reply({"error": str(e)}, 500)
