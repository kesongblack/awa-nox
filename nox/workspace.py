"""Workspaces, step 1: the one place that knows where a workspace's data lives.

Today there is exactly one workspace ("current-job") and its data folder IS the old data folder, so nothing moves and the app behaves
exactly as before. Later steps add more workspaces; code that asks this module for a path will not need to change again.

Two kinds of path:
  * workspace paths (tasks, topics, quick chat, rules, routing words, review, jobs, trash...) come from workspace_ctx().
  * device paths (settings, PIN, tokens, caches, drop folder, backup status, cloud log) stay on the data root: workspace_root().
"""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

DEFAULT_ID = "current-job"


def workspace_root():
    """The device-wide data root (the AWA_DATA folder). files.DATA is its single source of truth, set once at start-up by files.init()."""
    from . import files
    return Path(files.DATA)


class Ctx:
    """The resolved paths of one workspace."""

    def __init__(self, ws_id, root, data):
        self.id = ws_id
        self.root = Path(root)      # the device-wide data root
        self.data = Path(data)      # this workspace's data folder

    # files at the top of the workspace's data folder
    def tasks_file(self): return self.data / "TASKS.md"
    def tasks_prev(self): return self.data / "TASKS.md.prev"
    def tasks_tmp(self): return self.data / "TASKS.md.tmp"
    def completions(self): return self.data / "completions.jsonl"
    def jobs_file(self): return self.data / "jobs.json"
    def routing_file(self): return self.data / "routing.json"
    def rules_file(self): return self.data / "nox-rules.json"
    def review_file(self): return self.data / "nox-review.json"
    def topics_meta(self): return self.data / "topics-meta.json"
    def actions_log(self): return self.data / "nox-actions-log.md"
    # folders
    def topics_dir(self): return self.data / "topics"
    def topic_dir(self, slug): return self.data / "topics" / slug
    def chats_dir(self, slug): return self.data / "topics" / slug / "chats"
    def docs_dir(self, slug): return self.data / "topics" / slug / "docs"
    def meetings_dir(self, slug): return self.data / "topics" / slug / "meetings"
    def quick_dir(self): return self.data / "quick"
    def trash_dir(self): return self.data / "trash"

    # per-workspace settings (workspace.json); before the migration there is one workspace with the built-in defaults
    def record(self):
        from . import wsstore
        try:
            return wsstore.get(self.root, self.id)
        except wsstore.WorkspaceError:
            return {"id": self.id, "default_label": "local-only", "template_dir": "templates", "retention": dict(wsstore.DEFAULT_RETENTION)}

    def default_label(self):
        """Label for a NEW topic or document. It never changes an existing one."""
        v = self.record().get("default_label")
        return v if v in ("local-only", "cloud-allowed") else "local-only"

    def templates_dir(self):
        from . import wsstore
        return self.root / wsstore.DIR / self.id / (self.record().get("template_dir") or "templates")


class WorkspaceError(KeyError):
    """A workspace id that does not exist (or is archived)."""


class WorkspaceRequired(RuntimeError):
    """Data of a workspace was asked for, but the request did not say which one and there is more than one."""


# The workspace of the request being handled (or of a background loop pass): (has one been chosen?, which).
# A ContextVar follows a request into the thread that serves it; a new thread of our own starts empty (see carry).
_current = ContextVar("nox_workspace", default=(False, None))
_cache = {}


def _store_ids(root, include_archived=False):
    from . import wsstore
    if not (Path(root) / "migration.json").is_file():
        return None            # not migrated: the single hard-wired workspace
    return [r["id"] for r in wsstore.list_all(root, include_archived)]


def _data_dir(root, ws_id):
    """Before the migration the data folder is the root itself, as it always was. After it, the workspace record says where the data is
    (for Current job: an absolute pointer to the same folder). Cached by file times so this stays cheap."""
    from . import wsstore
    ids = _store_ids(root, True)
    if ids is None:
        if ws_id != DEFAULT_ID:
            raise WorkspaceError("unknown workspace: %r" % (ws_id,))
        return root
    if ws_id not in ids:
        raise WorkspaceError("unknown workspace: %r" % (ws_id,))
    try:
        key = (str(root), ws_id, (root / wsstore.FILE).stat().st_mtime_ns, (root / wsstore.DIR / ws_id / "workspace.json").stat().st_mtime_ns,
               (root / "migration.json").stat().st_mtime_ns)
    except OSError:
        raise WorkspaceError("unknown workspace: %r" % (ws_id,))
    if key not in _cache:
        if len(_cache) > 64:
            _cache.clear()
        _cache[key] = wsstore.data_path(root, ws_id)
    return _cache[key]


def active_ids(root=None):
    """The ids of the workspaces that are in use (not archived), in order. Before the migration: just the one."""
    r = Path(root) if root is not None else workspace_root()
    ids = _store_ids(r)
    return [DEFAULT_ID] if ids is None else ids


def resolve(requested, root=None):
    """The workspace id a request means. An id that is named must exist and not be archived. If none is named and only one workspace
    is in use there is nothing to guess; with several, the request must say which (returns None: the caller decides how to refuse)."""
    ids = active_ids(root)
    if requested:
        if requested not in ids:
            raise WorkspaceError("unknown workspace: %r" % (requested,))
        return requested
    return ids[0] if len(ids) == 1 else None


def bind(ws_id):
    """Work in a workspace from here on (None = the request did not say, and there are several: workspace data is then refused)."""
    _current.set((True, ws_id))


def unbind():
    _current.set((False, None))


@contextmanager
def using(ws_id):
    """For background loops: do one pass inside a workspace."""
    before = _current.set((True, ws_id))
    try:
        yield
    finally:
        _current.reset(before)


def carry(fn):
    """Wrap a function that will run in another thread so it works in the SAME workspace as the code that is starting it now."""
    state = _current.get()
    if state[0] and state[1] is None:
        raise WorkspaceRequired("Say which workspace (send X-Workspace).")      # refuse at the start, in the request, not later in the background

    def run(*a, **k):
        _current.set(state)
        try:
            return fn(*a, **k)
        finally:
            unbind()
    return run


def current_id():
    bound, ws_id = _current.get()
    if bound:
        if ws_id is None:
            raise WorkspaceRequired("Say which workspace (send X-Workspace).")
        return ws_id
    return DEFAULT_ID


def workspace_ctx(ws_id=None, root=None):
    """Paths for a workspace: the one named, else the one this thread is working in (a request binds it), else Current job.
    `root` overrides the data root (modules handed the server object, or a test stand-in for it, pass srv.DATA)."""
    r = Path(root) if root is not None else workspace_root()
    ws_id = ws_id or current_id()
    return Ctx(ws_id, r, _data_dir(r, ws_id))


def ctx_for(srv):
    """The current workspace's paths for a module that is given the server object (`srv`)."""
    return workspace_ctx(root=srv.DATA)     # strict, as before: an object without DATA is an error, never a silent fall-back to the real folder
