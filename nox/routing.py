"""AWA: the words that decide where a message to Nox goes, which the user can edit.

Until now these were fixed word lists inside noxtasks.py and noxactions.py (and a copy in the app, ui/src/lib/taskintent.js). Now a small file,
routing.json in the data folder, can ADD phrases that send a message to a route and BLOCK phrases that keep it from one. The built-in lists
stay as the default; nothing here replaces them.

  * Routes (so far): "task" = add a task to the Tracker; "action" = change existing tasks, topics or files (it ends in a card to accept).
  * A phrase is plain words, any capitals. "*" stands for a few words in between ("move * to Friday"). It matches whole words only.
  * BLOCK beats ADD, and both beat the built-in lists. A message that is a question about what Nox did ("wait, you created a task?") is
    never routed, whatever the phrases say: that check stays first.
  * The laptop checks again whatever the app decides, so a phrase here only changes WHERE a message goes; every change still ends in a card.

The same matching is in the app (ui/src/lib/taskintent.js, setRouting); test_routing.py and test_intent.mjs use the same examples.
Standard library only."""
import json, os, re, threading
from pathlib import Path

from . import files
from . import workspace
from . import teach

ROUTES = {
    "task": {"label": "Add a task", "help": "Messages that ask Nox to put a new task in the Tracker."},
    "action": {"label": "Change tasks, topics or files", "help": "Messages that ask Nox to change something that already exists. Nox answers with a card to accept."},
}
MAX_PHRASES = 100
MIN_LEN, MAX_LEN = 2, 80
FILE_NAME = "routing.json"


def path():
    return workspace.workspace_ctx().routing_file()


def empty():
    return {r: {"add": [], "block": []} for r in ROUTES}


def _clean_list(v):
    out, seen = [], set()
    for p in (v if isinstance(v, list) else []):
        if not isinstance(p, str):
            continue
        p = re.sub(r"\s+", " ", p).strip()
        if MIN_LEN <= len(p) <= MAX_LEN and p.lower() not in seen and re.search(r"\w", p):
            seen.add(p.lower())
            out.append(p)
    return out[:MAX_PHRASES]


def clean(data):
    out = empty()
    if isinstance(data, dict):
        for r in ROUTES:
            d = data.get(r)
            if isinstance(d, dict):
                out[r] = {"add": _clean_list(d.get("add")), "block": _clean_list(d.get("block"))}
    return out


def _teach():
    try:
        return teach.stores(workspace.workspace_root(), workspace.current_id())
    except (KeyError, OSError):
        return None


def load():
    t = _teach()
    if t:
        return clean(teach.phrases_view(t[0], ROUTES))
    try:
        return clean(json.loads(path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return empty()


def save(data):
    d = clean(data)
    t = _teach()
    if t:
        teach.apply_phrases(t[0], d)
        return d
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return d


def phrase_regex(phrase):
    """"move * to friday" -> a regex that matches those words, whole words only, "*" = up to 40 characters of other words."""
    parts = []
    for tok in re.split(r"\s+", phrase.strip()):
        parts.append(".{0,40}?" if tok == "*" else re.escape(tok))
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.I)


def _first(phrases, text):
    for p in phrases:
        try:
            if phrase_regex(p).search(text):
                return p
        except re.error:
            continue
    return None


_NOCOUNT = threading.local()      # the Test box looks without counting: a test run is not a use


def _count(kind, phrase, route):
    """A phrase fired for real: note it on its Teach Nox entry (for the unused-rule flags)."""
    if getattr(_NOCOUNT, "on", False):
        return
    try:
        t = _teach()
        if t:
            want = "route_phrase" if kind == "add" else "block_phrase"
            ids = [e["id"] for e in t[0].entries() if e["kind"] == want and e.get("route") == route and e.get("phrase") == phrase]
            t[0].touch(ids[:1])
    except Exception:
        pass


def decide(route, text, data=None):
    """(result, phrase, kind): result is False if a BLOCK phrase matches, True if an ADD phrase matches, None if the user's phrases say nothing."""
    d = (data or load()).get(route) or {"add": [], "block": []}
    t = text or ""
    p = _first(d["block"], t)
    if p:
        if data is None:
            _count("block", p, route)
        return False, p, "block"
    p = _first(d["add"], t)
    if p:
        if data is None:
            _count("add", p, route)
        return True, p, "add"
    return None, None, None


def explain(text):
    """For the Settings test box: for each route, what the user's phrases say, what the built-in lists say, and what really happens."""
    from . import noxactions, noxtasks   # here, not at the top: both of them import this file
    _NOCOUNT.on = True
    try:
        return _explain(text)
    finally:
        _NOCOUNT.on = False


def _explain(text):
    from . import noxactions, noxtasks
    data = load()
    fns = {"task": noxtasks.wants_task, "action": noxactions.wants_actions}
    out = {}
    for r, fn in fns.items():
        res, phrase, kind = decide(r, text, data)
        out[r] = {"label": ROUTES[r]["label"], "builtin": bool(fn(text, (), False)), "final": bool(fn(text)), "phrase": phrase, "phrase_kind": kind}
    return out
