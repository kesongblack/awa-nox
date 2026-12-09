"""The web layer: Nox served by FastAPI.

    app.py            builds the app
    common.py         what every route shares: the PIN lock, workspaces, errors
    routes/           the routes, one file per subject
    editor_bridge.py  the small second server the document editor talks to
    runner.py         starts and stops a server (uvicorn)

FastAPI and uvicorn live in weblib/ inside the project (see requirements.txt), so the system Python stays untouched.
"""
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parents[2] / "weblib"
if _LIB.is_dir() and str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from .editor_bridge import create_editor_bridge  # noqa: E402
from .runner import Server  # noqa: E402

__all__ = ["Server", "create_editor_bridge"]
