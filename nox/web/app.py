"""Builds the FastAPI app out of the route files."""
import sys
import time

from fastapi import FastAPI

from .. import workspace
from . import common
from .routes import (auth, chat, claude, documents, editor, files, google, history, meetings, nox, pages, settings, topics, whole_device)

# Order matters only for pages.py: it catches every address nobody else has claimed, so it stays last.
GROUPS = (auth, whole_device, history, chat, topics, documents, files, editor, meetings, nox, settings, claude, google, pages)


class EveryRequest:
    """Starts each request outside any workspace, and logs one line with how long it took
    (a slow screen: is it the laptop or the connection?)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        workspace.unbind()      # a connection that is reused must not keep the previous request's workspace
        start = time.monotonic()

        async def logged(message):
            if message["type"] == "http.response.start":
                query = scope.get("query_string", b"").decode("latin-1")
                sys.stderr.write('%s "%s %s HTTP/1.1" %d - %dms\n' % (
                    (scope.get("client") or ("-",))[0], scope["method"], scope["path"] + ("?" + query if query else ""),
                    message["status"], (time.monotonic() - start) * 1000))
            await send(message)

        await self.app(scope, receive, logged)


def create_app():
    # No automatic /docs pages: they would list every route to a device that has not signed in.
    app = FastAPI(title="Nox", docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False,
                  default_response_class=common.Reply)
    common.add_error_replies(app)
    for group in GROUPS:
        for router in group.routers:
            app.include_router(router)
    app.add_middleware(EveryRequest)
    return app
