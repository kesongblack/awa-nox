"""The web app itself (the built Vue files in static/), and the answer for addresses that do not exist.

This must be the last group added: it catches everything.
"""
import gzip

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ... import server
from ..common import Refused, workspace_router

unknown = workspace_router()       # an unknown /api/ address still says "locked" first to a device that has not signed in
site = APIRouter()                 # the page itself is not data, so it needs no sign-in
routers = [unknown, site]

TEXT = (".js", ".css", ".html", ".svg", ".json", ".webmanifest")


@unknown.api_route("/{rest:path}", methods=["GET", "POST"])
def not_found(rest: str):
    raise Refused(404, "Not found.")


@site.get("/{path:path}")
def web_file(path: str, request: Request):
    root = (server.HERE / "static").resolve()
    try:
        f = (root / (path or "index.html")).resolve()
        f.relative_to(root)          # nothing outside static/
        data = f.read_bytes()
    except Exception:
        return Response("Not found.", 404, media_type="text/plain")
    headers = {"Content-Type": server.MIME.get(f.suffix, "application/octet-stream"), "Vary": "Accept-Encoding"}
    # Phones on a slow Tailscale relay: compress text files, and let the browser keep the
    # hashed build files (their names change on every deploy, so a kept copy is never stale).
    if f.suffix in TEXT and len(data) > 1024 and "gzip" in request.headers.get("Accept-Encoding", ""):
        data = gzip.compress(data, 6)
        headers["Content-Encoding"] = "gzip"
    headers["Cache-Control"] = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
    return Response(data, headers=headers)
