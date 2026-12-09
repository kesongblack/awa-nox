"""Routes that have not been moved to FastAPI yet are answered by the old handler class (H in nox/server.py).

The handler thinks it is talking to a socket. Here it gets stand-ins: `rfile` reads the request body as the handler asks
for it, and whatever it writes is passed to the browser piece by piece (so Nox's reply still appears as it is written).
This file can be deleted once every route lives in routes/.
"""
import asyncio
import http.client
import sys
import threading
import traceback

from fastapi import Request
from fastapi.responses import Response, StreamingResponse
from starlette.requests import ClientDisconnect


class Body:
    """The request body as a file. Nothing is read until the handler asks, so an upload that is too large is refused unread."""

    def __init__(self, request, loop):
        self._chunks = request.stream().__aiter__()
        self._loop = loop
        self._buffer = bytearray()
        self._done = False

    async def _next(self):
        try:
            return await self._chunks.__anext__()
        except StopAsyncIteration:
            return None
        except ClientDisconnect:
            raise ConnectionResetError("the browser went away")

    def read(self, n=-1):
        while not self._done and (n < 0 or len(self._buffer) < n):
            chunk = asyncio.run_coroutine_threadsafe(self._next(), self._loop).result(timeout=600)
            if chunk is None:
                self._done = True
            else:
                self._buffer += chunk
        n = len(self._buffer) if n < 0 else n
        data = bytes(self._buffer[:n])
        del self._buffer[:n]
        return data


class Output:
    def __init__(self, put, gone):
        self._put, self._gone = put, gone

    def write(self, data):
        if self._gone.is_set():
            raise BrokenPipeError("the browser went away")     # the handler stops writing the reply
        if data:
            self._put(("data", bytes(data)))
        return len(data)

    def flush(self):
        pass


def legacy_endpoint(handler_class):
    class Bridged(handler_class):
        def __init__(self, request, body, put, gone):          # (no socket, so the base class setup is skipped)
            query = request.scope.get("query_string", b"").decode("latin-1")
            raw = request.scope.get("raw_path") or request.scope["path"].encode()
            self.command = request.method
            self.path = raw.decode("latin-1") + ("?" + query if query else "")
            self.request_version = "HTTP/1.1"
            self.requestline = "%s %s HTTP/1.1" % (self.command, self.path)
            self.client_address = tuple(request.client) if request.client else ("-", 0)
            self.headers = http.client.HTTPMessage()
            for name, value in request.headers.raw:
                self.headers[name.decode("latin-1")] = value.decode("latin-1")
            self.rfile = body
            self.wfile = Output(put, gone)
            self.close_connection = True
            self._put = put
            self._status, self._headers = 200, []

        def send_response(self, code, message=None):
            self._status, self._headers = int(code), []

        def send_header(self, name, value):
            if name.lower() not in ("connection", "transfer-encoding"):    # uvicorn looks after the connection
                self._headers.append((name.lower().encode("latin-1"), str(value).encode("latin-1")))

        def end_headers(self):
            self._put(("start", (self._status, self._headers)))

        def log_message(self, fmt, *args):                     # app.py logs every request
            pass

    async def endpoint(request: Request):
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()
        gone = threading.Event()

        def put(item):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:                               # the server is shutting down
                gone.set()

        handler = Bridged(request, Body(request, loop), put, gone)

        def run():
            try:
                getattr(handler, "do_" + handler.command)()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                traceback.print_exc(file=sys.stderr)
            finally:
                put(("end", None))

        threading.Thread(target=run, daemon=True).start()
        kind, value = await queue.get()
        if kind != "start":                                    # the handler failed before answering
            return Response(status_code=500)
        status, headers = value

        async def pieces():
            try:
                while True:
                    kind, value = await queue.get()
                    if kind == "end":
                        return
                    if kind == "data":
                        yield value
            finally:
                gone.set()

        response = StreamingResponse(pieces(), status_code=status)
        response.raw_headers = headers
        return response

    return endpoint
