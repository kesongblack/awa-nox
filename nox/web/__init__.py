"""The web layer: Nox served by FastAPI.

    app.py      builds the FastAPI app
    common.py   what every route shares: the PIN lock, workspaces, JSON replies
    routes/     one file per group of routes (written the FastAPI way)
    bridge.py   routes not moved yet: handed to the old handler in nox/server.py
    runner.py   starts and stops the server (uvicorn)

FastAPI and uvicorn live in weblib/ inside the project (see requirements.txt), so the system Python stays untouched.
"""
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parents[2] / "weblib"
if _LIB.is_dir() and str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from .runner import Server  # noqa: E402

__all__ = ["Server"]
