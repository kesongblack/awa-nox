"""Builds the FastAPI app: the moved routes first, then everything else through the bridge to the old handler."""
import sys
import time

from fastapi import FastAPI, Request

from . import bridge, common
from .routes import device, history


class RequestLog:
    """One line per request with how long it took (a slow screen: is it the laptop or the connection?)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start = time.monotonic()

        async def logged(message):
            if message["type"] == "http.response.start":
                query = scope.get("query_string", b"").decode("latin-1")
                sys.stderr.write('%s "%s %s HTTP/1.1" %d - %dms\n' % (
                    (scope.get("client") or ("-",))[0], scope["method"], scope["path"] + ("?" + query if query else ""),
                    message["status"], (time.monotonic() - start) * 1000))
            await send(message)

        await self.app(scope, receive, logged)


def create_app(handler_class):
    # No automatic /docs pages: they would list every route to a device that has not signed in.
    app = FastAPI(title="Nox", docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False,
                  default_response_class=common.Reply)
    common.add_error_replies(app)

    app.include_router(history.router)
    app.include_router(device.router)

    # Must stay last: it catches every address no route above has claimed (including the web app's own files).
    legacy = bridge.legacy_endpoint(handler_class)

    @app.api_route("/{path:path}", methods=["GET", "POST"], include_in_schema=False)
    async def not_moved_yet(request: Request):
        return await legacy(request)

    app.add_middleware(RequestLog)
    return app
