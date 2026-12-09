"""Workspaces, step 2: the store. Plain files, nothing else.

  <root>/workspaces.json                   {"version": 1, "order": ["current-job", ...]}
  <root>/workspaces/<id>/workspace.json    one record per workspace (see DEFAULTS)

Everything this module writes is inside <root>/workspaces.json or <root>/workspaces/<id>/ . Ids are checked before they are turned into a path,
so nothing can be written outside the root. Nothing is ever deleted here: a workspace is archived, not removed.
Standard library only."""
import json, os, re, time
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")
RESERVED = {"all", "venting", "shared", "new", "manage", "settings"}      # names used by screens and folders
LABELS = ("local-only", "cloud-allowed")
RET_KEYS = ("chats_days", "transcripts_days", "audio_days", "trash_days", "venting_days")
DEFAULT_RETENTION = {"chats_days": None, "transcripts_days": None, "audio_days": 90, "trash_days": 30, "venting_days": 30}
FILE = "workspaces.json"
DIR = "workspaces"


class WorkspaceError(ValueError):
    pass


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:40].strip("-")
    return s


def check_id(ws_id):
    if not isinstance(ws_id, str) or not ID_RE.match(ws_id) or ws_id in RESERVED:
        raise WorkspaceError("Not a valid workspace id: %r" % (ws_id,))
    return ws_id


def _index_path(root): return Path(root) / FILE
def _dir(root, ws_id): return Path(root) / DIR / check_id(ws_id)
def _rec_path(root, ws_id): return _dir(root, ws_id) / "workspace.json"


def _write_json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _read_json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _order(root):
    o = _read_json(_index_path(root), {}).get("order")
    return [i for i in o if isinstance(i, str)] if isinstance(o, list) else []


def _save_order(root, order):
    _write_json(_index_path(root), {"version": 1, "order": order})


def validate_retention(r):
    out = dict(DEFAULT_RETENTION)
    for k, v in (r or {}).items():
        if k not in RET_KEYS:
            raise WorkspaceError("Unknown retention setting: %s" % k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 36500):
            raise WorkspaceError("%s must be a number of days (1 or more) or empty for keep forever." % k)
        out[k] = v
    return out


def exists(root):
    return _index_path(root).is_file()


def get(root, ws_id):
    rec = _read_json(_rec_path(root, ws_id), None)
    if not isinstance(rec, dict) or rec.get("id") != ws_id:
        raise WorkspaceError("No such workspace: %s" % ws_id)
    return rec


def list_all(root, include_archived=False):
    out = []
    for i in _order(root):
        try:
            rec = get(root, i)
        except WorkspaceError:
            continue
        if include_archived or not rec.get("archived"):
            out.append(rec)
    return out


def create(root, name, ws_id=None, color="#4f7", icon="briefcase", default_label="local-only", retention=None, data_dir="data", today=None):
    name = str(name or "").strip()
    if not name or len(name) > 60:
        raise WorkspaceError("A workspace needs a name of 1 to 60 characters.")
    if default_label not in LABELS:
        raise WorkspaceError("default_label must be one of: " + ", ".join(LABELS))
    ws_id = check_id(ws_id or slug(name))
    order = _order(root)
    if ws_id in order or _rec_path(root, ws_id).exists():
        raise WorkspaceError("A workspace called %s already exists." % ws_id)
    if any(r["name"].lower() == name.lower() for r in list_all(root, True)):
        raise WorkspaceError("A workspace named %s already exists." % name)
    data_dir = str(data_dir)
    if not os.path.isabs(data_dir):          # a relative data folder must stay inside the workspace's own folder
        if ".." in Path(data_dir).parts or not data_dir.strip():
            raise WorkspaceError("The data folder must stay inside the workspace folder.")
    rec = {"id": ws_id, "name": name, "color": str(color)[:20], "icon": str(icon)[:30], "data_dir": data_dir, "default_label": default_label,
           "retention": validate_retention(retention), "template_dir": "templates", "archived": False,
           "created": today or time.strftime("%Y-%m-%d")}
    _write_json(_rec_path(root, ws_id), rec)
    _save_order(root, order + [ws_id])
    return rec


def update(root, ws_id, **changes):
    """Change name, color, icon, default_label, retention or template_dir. Id, data_dir and created are fixed."""
    rec = get(root, ws_id)
    for k, v in changes.items():
        if k == "name":
            v = str(v or "").strip()
            if not v or len(v) > 60:
                raise WorkspaceError("A workspace needs a name of 1 to 60 characters.")
            if any(r["name"].lower() == v.lower() and r["id"] != ws_id for r in list_all(root, True)):
                raise WorkspaceError("A workspace named %s already exists." % v)
            rec["name"] = v
        elif k in ("color", "icon"):
            rec[k] = str(v)[:30]
        elif k == "default_label":
            if v not in LABELS:
                raise WorkspaceError("default_label must be one of: " + ", ".join(LABELS))
            rec[k] = v
        elif k == "retention":
            rec["retention"] = validate_retention(dict(rec.get("retention") or {}, **(v or {})))
        elif k == "template_dir":
            v = str(v)
            if os.path.isabs(v) or ".." in Path(v).parts or not v.strip():
                raise WorkspaceError("The template folder must stay inside the workspace folder.")
            rec[k] = v
        else:
            raise WorkspaceError("Cannot change %s." % k)
    _write_json(_rec_path(root, ws_id), rec)
    return rec


def set_archived(root, ws_id, archived=True):
    rec = get(root, ws_id)
    if archived and not any(r["id"] != ws_id for r in list_all(root)):
        raise WorkspaceError("The last workspace cannot be archived.")
    rec["archived"] = bool(archived)
    _write_json(_rec_path(root, ws_id), rec)
    return rec


def reorder(root, ids):
    cur = _order(root)
    if sorted(ids) != sorted(cur) or len(set(ids)) != len(ids):
        raise WorkspaceError("The new order must list every workspace exactly once.")
    _save_order(root, list(ids))
    return list(ids)


def data_path(root, ws_id):
    """The workspace's data folder: an absolute pointer is used as is; a relative one lives inside the workspace's own folder."""
    rec = get(root, ws_id)
    d = Path(rec["data_dir"])
    return d if d.is_absolute() else _dir(root, ws_id) / d
