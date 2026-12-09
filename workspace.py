"""Workspaces, step 1: the one place that knows where a workspace's data lives.

Today there is exactly one workspace ("current-job") and its data folder IS the old data folder, so nothing moves and the app behaves
exactly as before. Later steps add more workspaces; code that asks this module for a path will not need to change again.

Two kinds of path:
  * workspace paths (tasks, topics, quick chat, rules, routing words, review, jobs, trash...) come from workspace_ctx().
  * device paths (settings, PIN, tokens, caches, drop folder, backup status, cloud log) stay on the data root: workspace_root().
"""
from pathlib import Path

DEFAULT_ID = "current-job"


def workspace_root():
    """The device-wide data root (the AWA_DATA folder). files.DATA is its single source of truth, set once at start-up by files.init()."""
    import files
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


def workspace_ctx(ws_id=None, root=None):
    """Paths for a workspace. Step 1: only the default workspace exists, pointing at the existing data folder.
    `root` overrides the data root (modules that are handed the server object, or a test stand-in for it, pass srv.DATA)."""
    if ws_id not in (None, DEFAULT_ID):
        raise KeyError("unknown workspace: %r" % (ws_id,))
    r = Path(root) if root is not None else workspace_root()
    return Ctx(DEFAULT_ID, r, _data_dir(r))


_cache = {}


def _data_dir(root):
    """Before the migration (or if anything is off) the data folder is the root itself, as it always was. After it, the workspace record says
    where the data is (for Current job: an absolute pointer to the same folder). Cached by file time so this stays cheap."""
    import wsstore
    idx = root / wsstore.FILE
    try:
        key = (str(root), idx.stat().st_mtime_ns, (root / wsstore.DIR / DEFAULT_ID / "workspace.json").stat().st_mtime_ns, (root / "migration.json").stat().st_mtime_ns)
    except OSError:
        return root
    if key not in _cache:
        try:
            _cache.clear()
            _cache[key] = wsstore.data_path(root, DEFAULT_ID)
        except Exception:
            _cache[key] = root
    return _cache[key]


def ctx_for(srv):
    """The current workspace's paths for a module that is given the server object (`srv`)."""
    return workspace_ctx(root=srv.DATA)     # strict, as before: an object without DATA is an error, never a silent fall-back to the real folder
