"""Routes that receive raw bytes (audio, files). Nothing is read until the route asks, so one that is too large is refused unread:

    def upload(request: Request, read=body_reader):
        if declared_size(request) > LIMIT:
            raise Refused(413, "Too large.")
        data = read()
"""
import anyio
from fastapi import Depends, Request


def declared_size(request: Request):
    return int(request.headers.get("Content-Length") or 0)


def _reader(request: Request):
    return lambda: anyio.from_thread.run(request.body)


body_reader = Depends(_reader)
