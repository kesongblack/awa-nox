"""What the ONLYOFFICE container talks to: it fetches the working copy of a file and posts its saves. Nothing else is
answered, and every request needs a signed link that expires (see oo.py). No cookies, no other Nox data, no other paths.

It is a separate app on a separate port, so none of Nox's own routes can be reached through it.
"""
import json
import urllib.error

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from .. import oo


def _reply(code, body, content_type="application/json"):
    return Response(body, code, {"Content-Type": content_type, "Cache-Control": "no-store"})


def create_editor_bridge():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @app.get("/oo/file/{sid}")
    def working_copy(sid: str, t: str = ""):
        if not oo.link_ok(sid, "file", t):
            return _reply(403, b'{"error":"no"}')
        try:
            data = oo.work_file(sid).read_bytes()
        except (oo.OOError, OSError):
            return _reply(404, b'{"error":"gone"}')
        return _reply(200, data, "application/octet-stream")

    @app.post("/oo/callback/{sid}")
    async def saved(sid: str, request: Request, t: str = ""):
        if not oo.link_ok(sid, "callback", t):
            return _reply(403, b'{"error":"no"}')
        try:
            if int(request.headers.get("Content-Length") or 0) > 1024 * 1024:
                return _reply(413, b'{"error":1}')
            body = json.loads(await request.body() or b"{}")
            result = await run_in_threadpool(oo.handle_callback, sid, body, request.headers.get("Authorization", ""))
        except (ValueError, oo.OOError, OSError, urllib.error.URLError):
            result = {"error": 1}
        return _reply(200, json.dumps(result).encode())

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    def anything_else(path: str):
        return _reply(403, b'{"error":"no"}')

    return app
