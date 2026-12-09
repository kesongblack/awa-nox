"""Runs a FastAPI app with uvicorn: Server(address), serve_forever(), shutdown()."""
import socket
import threading

import uvicorn

from .app import create_app


class Server:
    def __init__(self, address, app=None):
        """app: which FastAPI app to run; Nox itself when not given."""
        # The socket is opened here, so the port is known (and taken) before serve_forever is called.
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(address)
        self.socket.listen(128)
        self.server_address = self.socket.getsockname()
        self.server_port = self.server_address[1]
        self._uvicorn = uvicorn.Server(uvicorn.Config(
            app or create_app(),
            http="h11", h11_max_incomplete_event_size=65536,   # long search addresses are allowed
            loop="asyncio", ws="none", lifespan="off",
            log_level="warning", access_log=False, server_header=False,
            proxy_headers=False,
            timeout_graceful_shutdown=3,                       # a reply still streaming must not hold up a restart
        ))
        self._running = False
        self._stopped = threading.Event()

    def serve_forever(self):
        self._running = True
        try:
            self._uvicorn.run(sockets=[self.socket])
        finally:
            self._stopped.set()

    def shutdown(self):
        self._uvicorn.should_exit = True
        if self._running:
            self._stopped.wait(10)

    def server_close(self):
        self.socket.close()
