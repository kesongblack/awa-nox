"""AWA: Nox proposes a BATCH of actions on your tasks, your topics and the files in the Files (drop) folder. Nothing here runs by itself:

* propose()  asks the LOCAL model (never the cloud) for a list of actions, then checks every one against the real tasks and files and rebuilds it
  from what it finds (task ids must exist, paths must resolve inside the drop folder, names and dates are cleaned). The result is a PLAN with a
  before/after line for each action. The plan is kept on the laptop (PLANS); the app only ever sends back the plan's id and which rows were ticked,
  so nobody can slip in an action the laptop did not propose.
* apply()    runs only the ticked rows, in order, and only after the user pressed Accept. Each row is checked again just before it runs: if the task or
  file changed since the proposal it is skipped. Tasks go through the Tracker's own rules (server.task_save); files go through dropbox.py, which keeps
  everything inside the drop folder and refuses programs and scripts.
* Deleting: files are only ever MOVED to the drop folder's hidden .trash (dropbox.delete). Deleting a task is not offered at all (it stays manual; archiving is possible). A topic can only go to the topic trash, which can be restored.
* Every proposal, accept, decline and per-row result is appended to nox-actions-log.md in the data folder."""
import copy, datetime as dt, json, re, secrets, time
from pathlib import Path

from . import dropbox, files, noxledger, routing, taskrules, workspace

LOG_NAME = "nox-actions-log.md"
MAX_ACTIONS = 30
PLAN_TTL = 2 * 3600
PLANS = {}                      # plan id -> {"t", "actions", "text", "state"}

FILE_VERBS = r"(move|rename|organi[sz]e|sort|tidy|clean\s*up|file|put|trash|bin|delete|get\s+rid\s+of|remove|group|rearrange|re-?name)"
FILE_NOUNS = r"(file|files|folder|folders|document|documents|pdf|pdfs|photo|photos|picture|pictures|download|downloads|drop|invoice|invoices|report|reports|spreadsheet|spreadsheets)"
TASK_VERBS = (r"(mark|tick|check\s+off|complete|finish|close|reschedule|postpone|push\s+back|move|change|update|set|rename|reorder|re-?order|prioriti[sz]e|"
              r"put|bump|rearrange|sort|start|begin)")
TASK_NOUNS = r"(task|tasks|to-?do|to-?dos|tracker|list|priority|due\s+date|deadline)"
# changing deadlines: "they allow an extension until tonight at 8, can you revise it?", "move the PDMS deadlines to Friday"
DEADLINE = (r"\b(revise|extend|update|change|move|adjust|shift|fix|correct|edit|set)\b[^.?!\n]{0,60}\b(deadlines?|due(\s+dates?)?)\b"
            r"|\b(extension|extended|extend)\b[^.?!\n]{0,80}\b(until|till|to|by)\b"
            r"|\bcan\s+you\s+(revise|update|extend|edit|fix|correct)\s+(it|them|those|these|that)\b")
FILENAME = r"[\w\-]+\.(?:docx?|xlsx?|pptx?|pdf|txt|md|csv|png|jpe?g|gif|zip|mp3|m4a|wav|webm|drawio)\b"
INTENT = re.compile(
    r"\b(move|rename|re-?name|trash|bin|delete|remove|get\s+rid\s+of|put|file)\b[^.?!\n]{0,80}" + FILENAME +
    r"|\b(trash|organi[sz]e|tidy|sort)\b[^.?!\n]{0,40}\b(my\s+)?(files?|folders?|drop|downloads?)\b"
    r"|\b" + FILE_VERBS + r"\b[^.?!\n]{0,80}\b" + FILE_NOUNS + r"\b"
    r"|\b" + FILE_NOUNS + r"\b[^.?!\n]{0,60}\b(into|to|in)\s+(a\s+|the\s+)?(new\s+)?(folder|trash)\b"
    r"|\b(mark|tick|check\s+off)\b[^.?!\n]{0,60}\b(done|complete|completed|finished)\b"
    r"|\b(complete|finish|close)\b[^.?!\n]{0,40}\b(task|tasks)\b"
    r"|\b(reschedule|postpone|push\s+back|bump)\b"
    r"|\b" + TASK_VERBS + r"\b[^.?!\n]{0,60}\b" + TASK_NOUNS + r"\b[^.?!\n]{0,60}\b(to|as|from|by|above|below|before|after|top|first|last|bottom|done|doing|waiting|high|medium|low)\b"
    r"|\b(archive|unarchive|restore|rename|create|make|add|new|trash|delete|remove|label|mark|set|change)\b[^.?!\n]{0,50}\btopics?\b"
    r"|\b(archive|unarchive)\b"
    r"|\b(copy|duplicate|clone|copies)\b[^.?!\n]{0,40}\b(task|tasks)\b"
    r"|\b(organi[sz]e|tidy|clean\s*up|sort\s+out)\b[^.?!\n]{0,40}\b(tasks?|tracker)\b"
    r"|\b(make|set|change|turn)\b[^.?!\n]{0,50}\b(repeat|repeating|recurring|weekly|daily|monthly|depend|dependency|group|estimate|compliance|type|kind)\b"
    r"|\b(move|put|add|place|transfer|shift|assign)\b[^.?!\n]{0,80}\b(to|into|under|in)\s+(the\s+)?[^.?!\n]{0,40}\bgroups?\b"
    r"|\b(wait|waits|waiting)\s+(on|for)\b|\bdepends?\s+on\b|\bprerequisite\b|\bblocked\s+by\b"
    r"|\b(move|transfer|put)\b[^.?!\n]{0,60}\b(task|tasks)\b[^.?!\n]{0,40}\b(to|into|under)\b[^.?!\n]{0,30}\btopic\b"
    r"|\bre-?order\b|\bput\b[^.?!\n]{0,40}\b(at\s+the\s+(top|bottom|end)|first|last|above|below|before|after)\b[^.?!\n]{0,40}\b(task|tasks|list)\b"
    r"|\b(reviv\w*|restore|bring\w*\s+(\w+\s+){0,3}back|un-?hide|un-?archive)\b[^.?!\n]{0,60}\b(tasks?|archived|hidden)\b"
    r"|\b(transfer|move|put|place|add)\b[^.?!\n]{0,80}\bgroups?\b"      # "transfer X under a new group named Features"
    r"|\b(trash|bin|delete|remove|get\s+rid\s+of|throw\s+away|discard)\b[^.?!\n]{0,60}\b(tasks?|topics?)\b"     # (a task delete is refused with a reason;
    r"|\b(tasks?|topics?)\b[^.?!\n]{0,40}\b(in|into|to)\s+(the\s+)?(trash|bin)\b"                                 #  "put that Features task in the Trash")
    # "How about moving that Finalize presentation feature into a new task named Features?" (3 Dec: "moving" matched nothing and "new task"
    # went to the Add card). Kris calls a group a "task" and a task a "sub-task".
    r"|\b(mov(e|es|ed|ing)|transfer\w*|relocat\w*|shift\w*|plac(e|es|ed|ing)|put(s|ting)?)\b[^.?!\n]{0,80}\b(to|into|under|in)\s+(a\s+|an\s+|the\s+|its\s+own\s+)?"
    r"(new\s+|separate\s+|different\s+)?(sub-?tasks?|tasks?|groups?|headings?|sections?)\b"
    r"|\b(mov(e|es|ed|ing)|transfer\w*|relocat\w*|shift\w*|plac(e|es|ed|ing)|put(s|ting)?)\b[^.?!\n]{0,80}\b(into|under)\s+(the\s+)?[^.?!\n]{1,40}?\s(task|group|heading|section)\b"   # "under the Weekly Monitoring task"
    r"|" + DEADLINE, re.I)
# the words for "move" in any form, for the group-name checks in propose()
MOVE_WORDS = re.compile(r"\b(mov(e|es|ed|ing)|transfer\w*|relocat\w*|shift\w*|plac(e|es|ed|ing)|put(s|ting)?)\b", re.I)

QUESTION = re.compile(r"^(how\s+(much|many|do|does|can)|what|which|why|when|where|who)\b", re.I)
# "Wait, you created a task? Not update them?" is a question about what Nox did, not a request (it ends with a question mark and is about "you").
ABOUT_ME = re.compile(r"^\W*((wait|so|hm+|huh|oh|hold\s+on)\W+)*(you|did\s+you|didn'?t\s+you|why\s+did\s+you|have\s+you|you'?ve|you\s+just)\b[\s\S]*\?\s*$", re.I)


def _rules(srv, text):
    """The user's standing rules that fit this request (e.g. "PDMS deadlines are at 8 pm"), as extra facts for the model. Only the rules
    they wrote or accepted; the safety checks in this file apply whatever a rule says."""
    try:
        from . import noxrules
        rs = noxrules.relevant(srv, text)
    except Exception:
        return ""
    return ("\n\nTHE USER'S STANDING RULES (follow them when they apply):\n" + "\n".join("- " + r["text"] for r in rs)) if rs else ""


def about_me(text):
    return bool(ABOUT_ME.match((text or "").strip()))

# ---- what the model is told ----
PROMPT = (
    "You turn the user's LAST request into a batch of actions on their tasks and files. Today is {today} ({weekday}).\n"
    "Output ONLY a JSON array, nothing else. Each item is ONE of these (use the exact ids and paths listed below; never invent any):\n"
    '{{"do":"move_file","path":"folder/file.ext","to":"existing or new folder (\\"\\" = the top folder)"}}\n'
    '{{"do":"rename_file","path":"folder/file.ext","name":"New name.ext"}}\n'
    '{{"do":"make_folder","path":"parent folder (\\"\\" = top)","name":"New folder"}}\n'
    '{{"do":"trash_file","path":"folder/file.ext"}}   (only when the user clearly asks to delete or get rid of a file; it goes to the trash, not erased)\n'
    '{{"do":"add_task","topic":"one of the topics","title":"...","due":"YYYY-MM-DD or \\"\\"","priority":"high|medium|low or \\"\\"","notes":"..."}}\n'
    '{{"do":"update_task","task":"task id","title":"new title or \\"\\"","due":"YYYY-MM-DD or \\"\\"","priority":"high|medium|low or \\"\\"","status":"todo|doing|waiting|done or \\"\\"","notes":"..."}}\n'
    '{{"do":"done_task","task":"task id"}}\n'
    '{{"do":"reorder_task","task":"task id","before":"id of the task it should come just before, or \\"\\" to put it last"}}\n'
    '{{"do":"update_task", ...it may also set: "kind":"dev|meeting|doc|compliance","repeat":"daily|weekly|monthly","estimate":"text","depends":["ids of tasks of the SAME topic that must be done first"]}}  (the word "none" clears a field)\n'
    '{{"do":"copy_task","task":"task id"}}   (a fresh copy: same details, status todo, new id)\n'
    '{{"do":"archive_cascade","task":"task id"}}   (archive a task AND everything unfinished that waits for it: only when the user says "and everything that depends on it" or similar)\n'
    '{{"do":"archive_task","task":"task id"}}   {{"do":"unarchive_task","task":"task id"}}   (archived tasks are hidden but kept)\n'
    '{{"do":"move_task","task":"task id","topic":"another topic"}}   (only to another TOPIC)\n'
    '{{"do":"make_topic","name":"..."}}   {{"do":"rename_topic","topic":"...","name":"new name"}}   {{"do":"archive_topic","topic":"..."}}   {{"do":"unarchive_topic","topic":"..."}}\n'
    '{{"do":"trash_topic","topic":"..."}}   (goes to the topic trash and can be restored)   {{"do":"set_topic_label","topic":"...","label":"local-only|cloud-allowed"}}\n'
    "Rules: do only what the user asked, at most {cap} items. Only change a field the user mentioned (leave the others as \\\"\\\"). "
    "Deleting a task is not possible: never output it. Never change a topic label unless the user clearly asks. Dates only if the user gave one (a weekday name means the NEXT such day). "
    "To move a file into a folder that does not exist yet, first output make_folder, then move_file. "
    "When the request names no task, 'it', 'them' or 'those' mean the tasks the conversation was just about (for example 'my overdues' = the unfinished tasks due before today); "
    "a new deadline for them is an update_task of each one's due date, never a new task. Jokes the user takes back ('wipe them out, kidding') are not something to do. "
    "To bring back ARCHIVED tasks, output unarchive_task with their ids from the ARCHIVED TASKS list, then any update_task for them. "
    "If the request cannot be done with the items listed, output [].")


def wants_actions(text, history=(), custom=True):
    """Does the message look like a request to move/rename/trash files or to change/complete/reorder existing tasks?
    `custom`: the user's own phrases (routing.py) are applied first; the test box turns it off to show the built-in answer."""
    t = re.sub(r"^(nox|hey nox|ok nox)[,:]?\s+", "", (text or "").strip(), flags=re.I)
    if about_me(t):
        return False
    if custom:
        r = routing.decide("action", t)[0]
        if r is not None:
            return r
    if history and noxledger.is_followup(t, history):   # "I only need the Ozamiz CPS memo" / "show the card again" right after a card
        return True
    if QUESTION.match(t):      # "how much can you archive?" / "wait, you created a task?" are questions about me, not requests
        return False
    return bool(t) and bool(INTENT.search(t))


# ---- the logbook ----
def log(srv, lines):
    """Append to the data folder's nox-actions-log.md. `lines` is one string or a list. Never raises (a full disk must not undo a finished action)."""
    try:
        if isinstance(lines, str):
            lines = [lines]
        p = workspace.ctx_for(srv).actions_log()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def read_log(srv, tail=60):
    p = workspace.ctx_for(srv).actions_log()
    try:
        rows = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return "\n".join(rows[-tail:])


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _one_line(s, n=200):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


# ---- the facts the model is shown ----
def _active_topics(srv):
    arch = set(srv.topics_admin._meta(srv)["archived"])
    return [t for t in srv.load_topics() if t["name"] not in arch]


def _names(srv):
    """Topic and group names (a message's "PDMS" or "Weekly Monitoring" names a topic or group, not a task)."""
    tps = srv.load_topics()
    return [t["name"] for t in tps] + sorted({x.get("group") for t in tps for x in t["tasks"] if x.get("group")})


# Groups (headings inside a topic) were removed on 10 Dec 2026: tasks sit directly under their topic. Old group values stay in TASKS.md, unused,
# so this switch brings them back.
GROUPS = False


def _group(t):
    return (t.get("group") if GROUPS else "") or ""


def _task_lines(srv, cap=60):
    rows = []
    for tp in _active_topics(srv):
        for t in tp["tasks"]:
            if t.get("archived"):
                continue
            late = t.get("due") and t["due"][:10] < dt.date.today().isoformat() and t.get("status") != "done"
            rows.append("- id %s | %s | %s | %s | %s | due %s%s | priority %s" % (t["id"], tp["name"], _group(t) or "-", t["title"], t["status"], t.get("due") or "none",
                                                                            " (OVERDUE)" if late else "", t.get("priority") or "none"))
    return "\n".join(rows[:cap]) or "(no tasks)", len(rows) - cap


REVIVE = re.compile(r"\b(archiv\w*|reviv\w*|restor\w*|bring\w*\s+(\w+\s+){0,3}back|unhid\w*|un-?archiv\w*|hidden)\b", re.I)


def _archived_lines(srv, cap=60):
    rows = ["- id %s | %s | %s | %s | %s" % (t["id"], tp["name"], _group(t) or "-", t["title"], t["status"])
            for tp in _active_topics(srv) for t in tp["tasks"] if t.get("archived") and t.get("status") != "done"]
    return "\n".join(rows[:cap]) or "(none)"


def _file_lines(cap=120):
    out, n = [], 0
    root = dropbox.root()

    def walk(d, depth):
        nonlocal n
        for e in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if e.name.startswith(".") or e.is_symlink():
                continue
            n += 1
            if len(out) < cap:
                out.append("- %s%s" % (dropbox.rel_of(e), "/" if e.is_dir() else ""))
            if e.is_dir() and depth < 3:
                walk(e, depth + 1)
    try:
        walk(root, 0)
    except OSError:
        pass
    return "\n".join(out) or "(the drop folder is empty)", n - cap


def _json_array(text):
    v = _json_array_strict(text)
    return v if v is not None else _loose_items(text)


def _loose_items(text):
    """Last resort for a broken answer such as ["trash_topic","topic":"Features"] (3 Dec): each known action name followed by "key":"value" pairs.
    Every item still goes through build(), which checks it against the real tasks, topics and files."""
    names = sorted(KINDS, key=len, reverse=True)
    hits = list(re.finditer(r'"(?:do"\s*:\s*")?(' + "|".join(names) + r')"', text or ""))
    out = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        it = {"do": m.group(1)}
        for k, val in re.findall(r'"(\w+)"\s*:\s*"([^"]*)"', text[m.end():end]):
            if k != "do":
                it[k] = val
        out.append(it)
    return out or None


def _json_array_strict(text):
    a, b = text.find("["), text.rfind("]")
    if a < 0 or b <= a:
        a, b = text.find("{"), text.rfind("}")      # the small model sometimes answers with ONE object (or several, one per line) instead of a list
        if a < 0 or b <= a:
            return None
        try:
            v = json.loads("[" + re.sub(r"\}\s*,?\s*\{", "},{", text[a:b + 1]) + "]")
            return v if all(isinstance(x, dict) for x in v) else None
        except ValueError:
            return None
    try:
        v = json.loads(text[a:b + 1])
        return v if isinstance(v, list) else None
    except ValueError:
        return None


# ---- turning the model's items into checked actions ----
def _date(v):
    try:
        return dt.date.fromisoformat(str(v or "")[:10]).isoformat()
    except ValueError:
        return ""


def _sig(p):
    """A fingerprint of a file or folder, so Accept can tell it changed since the proposal."""
    try:
        st = p.stat()
        return [st.st_size, int(st.st_mtime)]
    except OSError:
        return None


def _show(v):
    return v if v not in ("", None) else "(none)"


class Problem(ValueError):
    pass


def _folder(rel, virt):
    """The real folder `rel` (inside the drop folder), or None if an earlier action of this batch makes it. Problem if it is neither."""
    if rel in virt["dirs"]:
        return None
    try:
        d = dropbox.resolve(rel)
    except FileNotFoundError:
        raise Problem("the folder “%s” doesn't exist" % rel)
    if not d.is_dir():
        raise Problem("“%s” isn't a folder" % rel)
    return d


def _build_file(it, kind, virt):
    """virt = {"dirs": folders made earlier in this batch, "gone": paths already moved/renamed/trashed in this batch}."""
    rel = str(it.get("path") or "").replace("\\", "/").strip("/")
    if kind == "make_folder":
        parent = _folder(rel, virt)
        name = dropbox.clean_name(it.get("name"))
        newrel = (rel + "/" + name).strip("/")
        if (parent is not None and (parent / name).exists()) or newrel in virt["dirs"]:
            raise Problem("“%s” already exists" % newrel)
        virt["dirs"].add(newrel)
        return {"kind": kind, "path": rel, "name": name, "label": "Make a folder", "before": "(no folder)", "after": "📁 " + newrel}
    p = dropbox.resolve(rel)           # raises if it escapes the drop folder or doesn't exist
    if p == dropbox.root():
        raise Problem("the drop folder itself can't be changed")
    if rel in virt["gone"]:
        raise Problem("“%s” is already used by another action in this batch" % rel)
    isdir = p.is_dir()
    shown = ("📁 " if isdir else "📄 ") + rel
    if kind == "trash_file":
        virt["gone"].add(rel)
        return {"kind": kind, "path": rel, "label": "Move to the trash", "before": shown, "after": "🗑 hidden trash (kept, not erased)", "sig": _sig(p)}
    if kind == "rename_file":
        name = dropbox.clean_name(it.get("name"))
        if not isdir and Path(name).suffix.lower() in dropbox.BLOCKED_EXT:
            raise Problem("programs and scripts (%s) can't be used here" % Path(name).suffix.lower())
        if name == p.name:
            raise Problem("that is already its name")
        if p.with_name(name).exists():
            raise Problem("“%s” already exists" % name)
        virt["gone"].add(rel)
        newrel = "/".join([x for x in (str(Path(rel).parent).replace("\\", "/"), name) if x and x != "."])
        return {"kind": kind, "path": rel, "name": name, "label": "Rename", "before": shown, "after": ("📁 " if isdir else "📄 ") + newrel, "sig": _sig(p)}
    if kind == "move_file":
        to = str(it.get("to") or "").replace("\\", "/").strip("/")
        dest = _folder(to, virt)            # None = a folder this batch makes first
        if dest is not None and (dest == p or p in dest.parents):
            raise Problem("a folder can't be moved into itself")
        if dest is not None and dest == p.parent:
            raise Problem("it is already in that folder")
        if dest is None and (to == rel or to.startswith(rel + "/")):
            raise Problem("a folder can't be moved into itself")
        taken = dest is not None and (dest / p.name).exists()
        virt["gone"].add(rel)
        after = "%s %s" % ("📁" if isdir else "📄", (to + "/" if to else "") + p.name) + ("  (a number is added: that name is taken)" if taken else "")
        return {"kind": kind, "path": rel, "to": to, "label": "Move", "before": shown, "after": after, "sig": _sig(p)}
    raise Problem("unknown action")


def _task_ref(topics, tid, archived=False):
    """The (topic, task) for an id. A small model sometimes writes the task's TITLE (or half of it) instead of its id, so a title is accepted too,
    but only when exactly one matching task exists: a guess between two tasks is never made. `archived=True` looks only at archived tasks (to bring one back)."""
    tid = str(tid or "").strip()
    live = [(tp, t) for tp in topics for t in tp["tasks"] if bool(t.get("archived")) == archived]
    for tp, t in live:
        if t["id"] == tid:
            return tp, t
    low = tid.lower().strip(" .\"'")
    if len(low) >= 3:
        for hits in ([x for x in live if x[1]["title"].lower() == low],
                     [x for x in live if low in x[1]["title"].lower() or x[1]["title"].lower() in low]):
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise Problem("“%s” matches more than one task" % tid[:60])
    other = [t for tp in topics for t in tp["tasks"] if bool(t.get("archived")) != archived and (t["id"] == tid or t["title"].lower() == low)]
    if other:
        raise Problem("“%s” is %s" % (other[0]["title"][:60], "not archived" if archived else "archived: bring it back first"))
    raise Problem("there is no %stask “%s”" % ("archived " if archived else "", tid[:60]))


def _fields_changed(old, new_vals):
    """{field: (old, new)} for the fields that really differ."""
    return {k: (old.get(k, ""), v) for k, v in new_vals.items() if str(old.get(k, "") or "") != str(v or "")}


NONE_WORDS = ("none", "clear", "remove", "no", "n/a")
FIELD_NAMES = {"title": "title", "due": "due date", "priority": "priority", "status": "status", "notes": "notes", "kind": "type", "repeat": "repeat",
               "estimate": "estimate", "group": "group", "depends": "waits for"}


def _clearable(it, key):
    """('set', value) / ('clear', '') / (None, '') for a field the model may fill in; the word none clears it."""
    v = it.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, ""
    if isinstance(v, str) and v.strip().lower() in NONE_WORDS:
        return "clear", ""
    return "set", v


def _shown(tp, field, v):
    if field == "depends":
        t = {x["id"]: x["title"] for x in tp["tasks"]}
        return ", ".join("“%s”" % t.get(i, i) for i in taskrules.deps_of({"depends": v})) or "(nothing)"
    return _show(v)


def _move_task_between(topics, tid, target):
    """Moves a task to another topic (the end of its list). Used for the dry run AND the real thing, so they cannot differ."""
    src, cur = _task_ref(topics, tid)
    tgt = next((t for t in topics if t["name"] == target), None)
    if tgt is None:
        raise Problem("that topic doesn't exist")
    if tgt is src:
        raise Problem("“%s” is already in %s%s, so there is nothing to move" % (cur["title"], src["name"],
                                                                            (", in the %s group" % cur["group"]) if cur.get("group") else ""))
    taskrules.check_remove(src, cur["id"], "moved")
    if any(x["id"] == cur["id"] for x in tgt["tasks"]):
        raise Problem("that topic already has a task with the same id")
    src["tasks"] = [x for x in src["tasks"] if x["id"] != cur["id"]]
    taskrules.forget(src, cur["id"])
    moved = dict(cur, depends="")                 # its prerequisites belong to the old topic
    tgt["tasks"].append(moved)
    return src["name"], moved


def _build_task(srv, it, kind, scratch, names, virt):
    """Builds one task action and checks it by really running it on `scratch` (a deep copy of the tracker): the Tracker's own rules decide."""
    if kind == "add_task":
        topic = names.get(str(it.get("topic") or "").strip().lower())
        if not topic:
            raise Problem("unknown topic")
        title = re.sub(r"\s+", " ", str(it.get("title") or "")).strip(" .")[:120]
        if len(title) < 3:
            raise Problem("no title")
        tp = next(t for t in scratch if t["name"] == topic)
        if any(x["title"].lower() == title.lower() for x in tp["tasks"] if not x.get("archived")):
            raise Problem("a task called “%s” already exists in %s" % (title, topic))
        pr = str(it.get("priority") or "").lower()
        task = {"title": title, "status": "todo", "due": _date(it.get("due")), "priority": pr if pr in ("high", "medium", "low") else "",
                "notes": _one_line(it.get("notes"))}
        tid = secrets.token_hex(3)
        srv.task_save(scratch, topic, dict(task, id=tid), side_effects=False)
        bits = ["due " + task["due"] if task["due"] else "", task["priority"] + " priority" if task["priority"] else ""]
        return {"kind": kind, "topic": topic, "task": dict(task, id=tid), "label": "Add a task", "before": "(no such task)",
                "after": "➕ %s / %s%s" % (topic, title, (" — " + ", ".join(b for b in bits if b)) if any(bits) else "")}
    tp, cur = _task_ref(scratch, it.get("task"), archived=(kind == "unarchive_task"))
    tname = tp["name"]
    where = "%s / %s" % (tname, cur["title"])
    if kind == "done_task":
        if cur["status"] == "done":
            raise Problem("it is already done")
        prev = cur["status"]            # (the dry run below changes `cur` itself)
        new = dict(cur, status="done")
        srv.task_save(scratch, tname, new, side_effects=False)
        return {"kind": kind, "topic": tname, "tid": cur["id"], "changes": {"status": "done"}, "snap": {"status": prev},
                "label": "Mark done", "before": "%s — %s" % (where, prev),
                "after": "%s — done ✓%s" % (where, ("  (it repeats %s: the next one is created too)" % cur["repeat"]) if cur.get("repeat") else "")}
    if kind == "copy_task":
        fresh = dict(cur, id=secrets.token_hex(3), status="todo", archived="", depends="")
        srv.task_save(scratch, tname, fresh, side_effects=False)
        return {"kind": kind, "topic": tname, "task": fresh, "label": "Copy a task", "before": where,
                "after": "➕ %s / %s — a fresh copy (status todo%s)" % (tname, cur["title"], ", due " + fresh["due"] if fresh.get("due") else "")}
    if kind in ("archive_task", "unarchive_task"):
        arch = kind == "archive_task"
        srv.task_save(scratch, tname, dict(cur, archived="1" if arch else ""), side_effects=False)    # the Tracker refuses it if unfinished work waits on it
        return {"kind": kind, "topic": tname, "tid": cur["id"], "changes": {"archived": "1" if arch else ""}, "snap": {"archived": "" if arch else "1"},
                "label": "Archive" if arch else "Bring back", "before": "%s — %s" % (where, "visible" if arch else "archived (hidden)"),
                "after": "%s — %s" % (where, "archived (hidden, kept)" if arch else "visible again")}
    if kind == "move_task":
        target = names.get(str(it.get("topic") or "").strip().lower())
        if not target:
            raise Problem("unknown topic")
        before_waits = taskrules.deps_of(cur)
        src_name, moved = _move_task_between(scratch, cur["id"], target)
        return {"kind": kind, "tid": cur["id"], "target": target, "snap": {"topic": src_name}, "label": "Move task to another topic",
                "before": "%s / %s" % (src_name, cur["title"]),
                "after": "%s / %s%s" % (target, cur["title"], "  (its “waits for” link is removed)" if before_waits else "")}
    if kind == "update_task":
        want, notes = {}, []
        title = re.sub(r"\s+", " ", str(it.get("title") or "")).strip(" .")[:120]
        if title:
            want["title"] = title
        mode, v = _clearable(it, "due")
        if mode == "clear":
            want["due"] = ""
        elif mode:
            d = _date(v)
            if not d:
                raise Problem("that date isn't valid")
            want["due"] = d
        mode, v = _clearable(it, "priority")
        if mode == "clear":
            want["priority"] = ""
        elif mode and str(v).lower() in ("high", "medium", "low"):
            want["priority"] = str(v).lower()
        st = str(it.get("status") or "").lower()
        if st in srv.STATUS:
            want["status"] = st
        mode, v = _clearable(it, "notes")
        if mode == "set":
            want["notes"] = _one_line(v, 400)
        mode, v = _clearable(it, "kind")
        if mode == "clear":
            want["kind"] = ""
        elif mode and str(v).lower() in [k for k in srv.KIND if k]:
            want["kind"] = str(v).lower()
        mode, v = _clearable(it, "repeat")
        if mode == "clear":
            want["repeat"] = ""
        elif mode and str(v).lower() in ("daily", "weekly", "monthly"):
            want["repeat"] = str(v).lower()
        mode, v = _clearable(it, "estimate")
        if mode == "clear":
            want["estimate"] = ""
        elif mode:
            want["estimate"] = _one_line(v, 30)
        mode, v = _clearable(it, "group")
        if mode == "clear":
            want["group"] = ""
        elif mode and not GROUPS:
            raise Problem("groups were removed: tasks sit directly under their topic")
        elif mode:
            want["group"] = _one_line(v, 40).replace("|", " ")
        if "depends" in it and it["depends"] is not None:
            raw = it["depends"]
            raw = [raw] if isinstance(raw, str) and raw.strip().lower() not in NONE_WORDS and raw.strip() else raw
            if isinstance(raw, str) or raw is None:
                raw = []
            ids = []
            for r in raw[:6]:
                ptp, pre = _task_ref(scratch, r)
                if ptp["name"] != tname:
                    raise Problem("a task can only wait for tasks of its own topic")
                if pre["id"] != cur["id"] and pre["id"] not in ids:
                    ids.append(pre["id"])
            want["depends"] = ",".join(ids)
        diff = _fields_changed(cur, want)
        if not diff:
            raise Problem("“%s” already has %s" % (cur["title"][:60], ", ".join("%s %s" % (FIELD_NAMES.get(k, k), _show(v) if k != "depends" else "as asked")
                                                                              for k, v in want.items() if v not in ("", None)) or "those settings"))
        old_vals = {k: v[0] for k, v in diff.items()}
        before = "; ".join("%s: %s" % (FIELD_NAMES[k], _shown(tp, k, v[0])) for k, v in diff.items())
        srv.task_save(scratch, tname, dict(cur, **{k: v[1] for k, v in diff.items()}), side_effects=False)
        after = "; ".join("%s: %s" % (FIELD_NAMES[k], _shown(tp, k, v[1])) for k, v in diff.items())
        return {"kind": kind, "topic": tname, "tid": cur["id"], "changes": {k: v[1] for k, v in diff.items()}, "snap": old_vals,
                "label": "Change a task", "before": "%s — %s" % (where, before), "after": "%s — %s" % (where, after)}
    if kind == "reorder_task":
        before_id = str(it.get("before") or "").strip()
        if before_id:
            tp2, other = _task_ref(scratch, before_id)
            if tp2["name"] != tname:
                raise Problem("tasks can only be reordered inside the same topic")
            if other["id"] == cur["id"]:
                raise Problem("a task can't go before itself")
            before_id = other["id"]
        order = [t["id"] for t in tp["tasks"]]
        taskrules.move(tp, cur["id"], before_id)
        new_order = [t["id"] for t in tp["tasks"]]
        if new_order == order:
            raise Problem("it is already there")
        titles = {t["id"]: t["title"] for t in tp["tasks"]}
        visible = [i for i in order if not next(t for t in tp["tasks"] if t["id"] == i).get("archived")]
        pos = visible.index(cur["id"]) + 1 if cur["id"] in visible else 0
        vis_new = [i for i in new_order if not next(t for t in tp["tasks"] if t["id"] == i).get("archived")]
        return {"kind": kind, "topic": tname, "tid": cur["id"], "to_before": before_id, "snap": {"order": order},
                "label": "Reorder", "before": "%s — position %d of %d" % (where, pos, len(visible)),
                "after": "%s — position %d of %d%s" % (where, vis_new.index(cur["id"]) + 1, len(vis_new),
                                                      (" (just before “%s”)" % titles.get(before_id, "?")) if before_id else " (last)")}
    raise Problem("unknown action")


# ---- topics ----
def _topic_by_name(scratch, name, virt):
    n = str(name or "").strip().lower()
    hits = [t for t in scratch if t["name"].lower() == n]
    if not hits:
        raise Problem("there is no topic called “%s”" % str(name or "")[:60])
    return hits[0]


def _build_topic(srv, it, kind, scratch, names, virt):
    """Topic actions. `names` (active topics, lowercase) and `virt["archived"]` are kept up to date so later actions in the batch see the result."""
    ta = srv.topics_admin
    if kind == "make_topic":
        name = ta._clean_name(it.get("name"))
        if any(t["name"].lower() == name.lower() for t in scratch):
            raise Problem("a topic called “%s” already exists" % name)
        scratch.append({"name": name, "label": "local-only", "features": [], "tasks": []})
        names[name.lower()] = name
        return {"kind": kind, "name": name, "label": "Make a topic", "before": "(no such topic)", "after": "📂 %s (local-only)" % name}
    t = _topic_by_name(scratch, it.get("topic"), virt)
    old = t["name"]
    if kind == "rename_topic":
        new = ta._clean_name(it.get("name"))
        if new == old:
            raise Problem("that is already its name")
        if any(x["name"].lower() == new.lower() for x in scratch if x is not t):
            raise Problem("a topic called “%s” already exists" % new)
        if srv.slug(old) != srv.slug(new) and ta._folder(srv, new).exists():
            raise Problem("a folder for “%s” is left over from an earlier topic" % new)
        t["name"] = new
        names.pop(old.lower(), None)
        if old not in virt["archived"]:
            names[new.lower()] = new
        virt["archived"] = {new if n == old else n for n in virt["archived"]}
        return {"kind": kind, "topic": old, "name": new, "snap": {"exists": True}, "label": "Rename a topic", "before": "📂 " + old, "after": "📂 " + new}
    if kind == "archive_topic":
        if old in virt["archived"]:
            raise Problem("it is already archived")
        virt["archived"].add(old)
        names.pop(old.lower(), None)
        return {"kind": kind, "topic": old, "snap": {"archived": False}, "label": "Archive a topic", "before": "📂 %s (active)" % old,
                "after": "🗄 %s (archived: hidden, its scheduled jobs paused, nothing erased)" % old}
    if kind == "unarchive_topic":
        if old not in virt["archived"]:
            raise Problem("it isn't archived")
        virt["archived"].discard(old)
        names[old.lower()] = old
        return {"kind": kind, "topic": old, "snap": {"archived": True}, "label": "Bring a topic back", "before": "🗄 %s (archived)" % old, "after": "📂 %s (active)" % old}
    if kind == "trash_topic":
        scratch.remove(t)
        names.pop(old.lower(), None)
        virt["archived"].discard(old)
        return {"kind": kind, "topic": old, "snap": {"exists": True}, "label": "Move a topic to the trash", "before": "📂 " + old,
                "after": "🗑 topic trash (all its documents and chats are kept there and can be restored; its scheduled jobs are paused)"}
    if kind == "set_topic_label":
        lab = str(it.get("label") or "").strip().lower()
        if lab not in srv.LABELS:
            raise Problem("unknown label")
        if t.get("label") == lab:
            raise Problem("it already has that label")
        prev = t.get("label")
        t["label"] = lab
        warn = "  ⚠ lets the Cloud switch send this topic's items to Claude, each time after you approve a preview" if lab == "cloud-allowed" else ""
        return {"kind": kind, "topic": old, "label_to": lab, "snap": {"label": prev}, "label": "Change a topic's cloud label",
                "before": "📂 %s — %s" % (old, prev), "after": "📂 %s — %s%s" % (old, lab, warn)}
    raise Problem("unknown action")


KINDS = {"move_file": "file", "rename_file": "file", "make_folder": "file", "trash_file": "file",
         "add_task": "task", "copy_task": "task", "update_task": "task", "done_task": "task", "reorder_task": "task", "archive_task": "task", "unarchive_task": "task", "move_task": "task",
         "archive_cascade": "task",
         "make_topic": "topic", "rename_topic": "topic", "archive_topic": "topic", "unarchive_topic": "topic", "trash_topic": "topic", "set_topic_label": "topic"}

OFFERS = {}                     # offer id -> {"t", "task"}: "also archive the tasks waiting on it", offered when the Tracker refused an archive


def _cascade_ids(tp, tid):
    """The unfinished, unarchived tasks that wait on `tid`, directly or through others, deepest first (so each can be archived before what it waits for)."""
    order, seen = [], {tid}

    def visit(i):
        for d in taskrules.active_dependents(tp, i):
            if d["id"] in seen:
                continue
            seen.add(d["id"])
            visit(d["id"])
            order.append(d["id"])
    visit(tid)
    return order


def build(srv, items):
    """-> (actions, skipped, offers). `skipped` = plain-language reasons for items that could not be used; `offers` = [{"task", "title", "n"}] for archives the
    Tracker refused only because other work waits on the task (the app can offer to archive that work too)."""
    topics = srv.load_topics()
    archived = set(srv.topics_admin._meta(srv)["archived"])
    names = {t["name"].lower(): t["name"] for t in topics if t["name"] not in archived}
    scratch = copy.deepcopy(topics)
    virt = {"dirs": set(), "gone": set(), "archived": set(archived)}
    out, skipped, offers = [], [], []
    titles = {x["id"]: x["title"] for tp in topics for x in tp["tasks"]}

    def add(a):
        a["id"] = "a%d" % (len(out) + 1)
        a.setdefault("title", titles.get(a.get("tid")) or (a.get("task") or {}).get("title", ""))   # for Nox's one-line summary (intro)
        out.append(a)

    # bringing a task back comes before changing it ("revive these and set the deadline to tomorrow")
    items = sorted([x for x in items if isinstance(x, dict)], key=lambda x: 0 if str(x.get("do", "")).strip().lower() == "unarchive_task" else 1)
    for it in items[:MAX_ACTIONS * 2]:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("do") or "").strip().lower()
        if kind in ("delete_task", "remove_task"):
            skipped.append("Deleting tasks isn't something I can do: that stays manual (archiving is possible).")
            continue
        if kind in ("delete_file", "remove_file"):
            kind = "trash_file"
        if kind in ("delete_topic", "remove_topic"):
            kind = "trash_topic"
        if kind not in KINDS:
            continue
        if kind == "move_task" and it.get("as_group") and str(it.get("topic") or "").strip():
            # "move X to the Features group" (the user said group, not topic): it is the task's group (see propose()).
            it, kind = {"do": "update_task", "task": it.get("task"), "group": str(it["topic"]).strip()}, "update_task"
        try:
            if kind == "archive_cascade":
                # a task and everything unfinished that waits on it, each as its own row (dependents first, so the Tracker's rule is satisfied)
                tp, top = _task_ref(scratch, it.get("task"))
                chain = _cascade_ids(tp, top["id"])
                if len(out) + len(chain) + 1 > MAX_ACTIONS:
                    raise Problem("that would archive %d tasks, more than one list can hold (%d). Archive part of it first" % (len(chain) + 1, MAX_ACTIONS))
                for i in chain + [top["id"]]:
                    dep = next(t for t in tp["tasks"] if t["id"] == i)
                    prev_status = dep["status"]
                    a = _build_task(srv, {"task": i}, "archive_task", scratch, names, virt)
                    if i != top["id"]:
                        a["label"] = "Archive (it waits for “%s”)" % top["title"]
                        if prev_status == "doing":
                            a["after"] += "  ⚠ this one is in progress"
                    add(a)
                continue
            if KINDS[kind] == "file":
                a = _build_file(it, kind, virt)
            elif KINDS[kind] == "topic":
                a = _build_topic(srv, it, kind, scratch, names, virt)
            else:
                a = _build_task(srv, it, kind, scratch, names, virt)
        except FileNotFoundError as e:
            skipped.append("Left out (%s): “%s” doesn't exist." % (kind.replace("_", " "), _one_line(e, 80)))
            continue
        except (Problem, ValueError, OSError, StopIteration, taskrules.TaskRuleError) as e:
            skipped.append("Left out (%s): %s." % (kind.replace("_", " "), _one_line(e, 400).rstrip(".") or "not possible"))
            if kind == "archive_task" and isinstance(e, taskrules.TaskRuleError):
                try:                    # refused because other work waits on it: offer to take that work along (never done without a tap and a review)
                    tp, t0 = _task_ref(scratch, it.get("task"))
                    n = len(_cascade_ids(tp, t0["id"]))
                    if n and not any(o["task"] == t0["id"] for o in offers):
                        offers.append({"task": t0["id"], "title": t0["title"], "n": n})
                except Problem:
                    pass
            continue
        add(a)
        if len(out) >= MAX_ACTIONS:
            break
    return out, list(dict.fromkeys(skipped)), offers


def _prune():
    now = time.time()
    for k in [k for k, v in PLANS.items() if now - v["t"] > PLAN_TTL]:
        PLANS.pop(k, None)
    while len(PLANS) > 20:
        PLANS.pop(min(PLANS, key=lambda k: PLANS[k]["t"]), None)
    for k in [k for k, v in OFFERS.items() if now - v["t"] > PLAN_TTL]:
        OFFERS.pop(k, None)
    while len(OFFERS) > 40:
        OFFERS.pop(min(OFFERS, key=lambda k: OFFERS[k]["t"]), None)


def public(plan_id):
    pl = PLANS[plan_id]
    keep = ("id", "kind", "label", "before", "after")
    return {"id": plan_id, "actions": [{k: a[k] for k in keep} for a in pl["actions"]], "state": pl["state"], "notes": pl.get("notes", [])}


def _offers_public(offers):
    out = []
    for o in offers:
        oid = secrets.token_hex(5)
        OFFERS[oid] = {"t": time.time(), "task": o["task"]}
        out.append({"id": oid, "button": "Also archive the %d task%s waiting on “%s”" % (o["n"], "" if o["n"] == 1 else "s", o["title"][:50]), "n": o["n"]})
    return out


def _make_plan(srv, actions, skipped, offers, text, how="Proposed", notes=()):
    """Keeps the plan on the laptop and returns what the app may see. `actions` must not be empty."""
    _prune()
    pid = secrets.token_hex(5)
    PLANS[pid] = {"t": time.time(), "actions": actions, "text": _one_line(text), "state": "proposed", "notes": list(notes)}
    log(srv, ["", "## %s %s %d action%s (plan %s) for: “%s”" % (_stamp(), how, len(actions), "" if len(actions) == 1 else "s", pid, _one_line(text))]
        + ["- [%s] %s: %s → %s" % (a["id"], a["label"], a["before"], a["after"]) for a in actions] + ["- (nothing has run)"]
        + ["- left out: " + s for s in skipped] + ["- note: " + n for n in notes])
    return {"plan": public(pid), "skipped": skipped, "offers": _offers_public(offers), "said": ""}


def propose(srv, text, history, model):
    """Returns {"plan": {...} or None, "skipped": [...], "offers": [...], "said": str}. Nothing is changed."""
    if not wants_actions(text, history):
        return {"plan": None, "skipped": [], "offers": [], "said": ""}
    today = dt.date.today()
    tasks, more_t = _task_lines(srv)
    fl, more_f = _file_lines()
    facts = ("TOPICS: %s\nTASKS (id | topic | group | title | status | due | priority; a group is the heading a task sits under in its topic, \"-\" = none. "
             "The user may call a group a \"task\" and a task a \"sub-task\", and may use a topic's short name, e.g. the letters in brackets):\n%s%s\n\nFILES AND FOLDERS in the drop folder (paths):\n%s%s") % (
        ", ".join(t["name"] for t in _active_topics(srv)) or "(none)", tasks, ("\n(+%d more not shown)" % more_t) if more_t > 0 else "",
        fl, ("\n(+%d more not shown)" % more_f) if more_f > 0 else "")
    # A topic named in the request is pointed out: "put that Features task in the Trash" meant the (empty) TOPIC Features (3 Dec)
    titles_low = {x["title"].lower() for tp in _active_topics(srv) for x in tp["tasks"]}
    named_topics = [tp for tp in _active_topics(srv) if re.search(r"(?<![\w-])" + re.escape(tp["name"].lower()) + r"(?![\w-])", (text or "").lower())
                    and tp["name"].lower() not in titles_low]
    if named_topics:
        facts += "\n\nNOTE: " + "; ".join("“%s” is a TOPIC with %d task%s, not a task (use the topic actions for it)" % (
            tp["name"], len([x for x in tp["tasks"] if not x.get("archived")]), "" if len([x for x in tp["tasks"] if not x.get("archived")]) == 1 else "s")
            for tp in named_topics) + "."
    if REVIVE.search(text or ""):
        facts += "\n\nARCHIVED TASKS (hidden; id | topic | group | title | status):\n" + _archived_lines(srv)
    recent = [{"role": m["role"], "content": m["content"][:500]} for m in list(history)[-6:]]   # (includes the "(Tracker card)" lines: what was proposed/declined)
    follow = bool(history) and noxledger.is_followup(text, history)
    when_text = text        # where the date and time come from: a follow-up ("only the memo") keeps the date of the request it corrects
    if follow:
        try:
            from . import noxtasks
            if noxtasks.date_mentions(text) == 0:
                when_text = noxledger.request_before_card(history) or text
        except Exception:
            pass
    msgs = ([{"role": "system", "content": PROMPT.format(today=today.isoformat(), weekday=today.strftime("%A"), cap=MAX_ACTIONS)}]
            + recent + [{"role": "user", "content": facts + _rules(srv, text) + "\n\nLAST REQUEST: " + text}])
    raw = srv.call_ollama(msgs, model, 0.1)
    items = _json_array(raw)
    if items is None:
        log(srv, ["", "## %s Nox could not read the model's answer for: %s" % (_stamp(), _one_line(text))])
        return {"plan": None, "skipped": [], "offers": [], "said": "I couldn't turn that into a safe list of actions. Try saying it more simply, one thing at a time."}
    # Dates are what the user said, worked out in code: with one date in the message ("until tonight at 8"), every new due date is that date
    # (the model once turned "tonight" into a date five days later).
    try:
        from . import noxtasks
        said_due = noxtasks.stated_due(when_text, today) if noxtasks.date_mentions(when_text) == 1 else ""
    except Exception:
        said_due = ""
    if said_due:
        for it in items:
            if isinstance(it, dict) and str(it.get("do", "")).lower() in ("update_task", "add_task") and str(it.get("due") or "").strip().lower() not in ("", "none"):
                it["due"] = said_due
    # Priority too: only when the user mentioned one (the model added "medium" to a plain deadline change).
    try:
        said_pr = noxtasks.stated_priority(text)
    except Exception:
        said_pr = ""
    for it in items:
        if isinstance(it, dict) and str(it.get("do", "")).lower() in ("update_task", "add_task") and str(it.get("priority") or "").strip().lower() in ("high", "medium", "low") + NONE_WORDS and not said_pr \
                and not re.search(r"\b(priorit\w*|urgent|important)\b", text or "", re.I):
            it["priority"] = ""
    g = re.search(r"\b(?:to|into|under|in)\s+(?:the\s+)?[“\"']?([^.?!\n“”\"']{1,40}?)[”\"']?\s+group\b", text or "", re.I)
    if g and not re.search(r"\btopic\b", text, re.I):
        # "move X to the Features group": the small model sometimes makes this a move to another topic (even the task's own). The group name is taken
        # from the user's own words, never from the model.
        for it in items:
            if isinstance(it, dict) and str(it.get("do", "")).lower() == "move_task":
                it["topic"], it["as_group"] = g.group(1).strip(), True
    # a made-up task id ("f65863" for f654fa) when the user named exactly one task: that task is meant
    one = noxledger.only_named(text, [x for tp in srv.load_topics() for x in tp["tasks"] if not x.get("archived")], _names(srv))
    if one:
        live = {x["id"] for tp in srv.load_topics() for x in tp["tasks"]}
        for it in items:
            if isinstance(it, dict) and str(it.get("do", "")).lower() in ("update_task", "done_task") and str(it.get("task", "")).strip() not in live:
                it["task"] = one
    # "put X under a new group named Features": a GROUP inside the topic, never a new topic (3 Dec: the model made a topic "Features" instead).
    # The name comes from the user's words.
    # A topic is only made when THIS message says topic: a follow-up ("No, it's not in RITC. It should still be under PDMS") once got a
    # "make topic Features" from the earlier "move it into a new task named Features" in the history (3 Dec replay).
    if not re.search(r"\btopics?\b", text or "", re.I):
        items = [it for it in items if not (isinstance(it, dict) and str(it.get("do", "")).lower() == "make_topic")]
    # a follow-up that names no group keeps the group of the request it corrects
    gtext = text or ""
    if follow and not re.search(r"\bgroup\b|(?<!sub-)(?<!sub)\btask\s+(named|called|titled)\b", gtext, re.I):
        gtext = gtext + "\n" + (noxledger.request_before_card(history) or "")
    gn = re.search(r"\bgroup\s+(?:named|called|titled)\s+[“\"']?([^.?!\n“”\"']{1,40}?)[”\"']?(?:[.?!,\n]|$)", gtext, re.I)
    gname = (gn.group(1).strip() if gn else (g.group(1).strip() if g else ""))
    if not gname and MOVE_WORDS.search(gtext) and not re.search(r"\btopic\b", text or "", re.I):
        # Kris's words: a group is a "task" ("move that Finalize presentation feature into a new task named Features", 3 Dec; the request went
        # to the Add card and then to plain chat, which said it couldn't find the sub-task). A "sub-task named X" is a task, not a group.
        tn = re.search(r"(?<!sub-)(?<!sub)\b(?:task|heading|section)\s+(?:named|called|titled)\s+[“\"']?([^.?!\n“”\"']{1,40}?)[”\"']?(?:[.?!,\n]|$)", gtext, re.I)
        if tn:
            gname = tn.group(1).strip()
        else:     # "move it into Weekly Monitoring" / "under the Features task": a group that already exists (only after the move word:
                  # "it's under Weekly Monitoring, move it to Features" means Features)
            tail = gtext[MOVE_WORDS.search(gtext).start():]
            known = sorted({x.get("group") for tp in _active_topics(srv) for x in tp["tasks"] if x.get("group")}, key=len, reverse=True)
            for name in known:
                if re.search(r"\b(?:to|into|under|in)\s+(?:the\s+)?[“\"']?" + re.escape(name) + r"\b", tail, re.I):
                    gname = name
                    break
    if gname and not re.search(r"\btopic\b", text, re.I):
        target = one or next((str(it.get("task")) for it in items if isinstance(it, dict) and str(it.get("do", "")).lower() == "move_task"), "")
        if not target and (follow or re.search(r"\b(it|that|this)\b", text or "", re.I)):     # "move it into a new task named Features": the task named just before
            live_tasks = [x for tp in srv.load_topics() for x in tp["tasks"] if not x.get("archived")]
            for m in [m for m in list(history) if m.get("role") == "user"][::-1][:3]:
                target = noxledger.only_named(m.get("content", ""), live_tasks, _names(srv))
                if target:
                    break
        fixed = []
        live_ids = {x["id"] for tp in srv.load_topics() for x in tp["tasks"]}
        for it in items:
            kind = str(it.get("do", "")).lower() if isinstance(it, dict) else ""
            if target and kind in ("update_task", "move_task") and str(it.get("task") or "").strip() not in live_ids:
                it["task"] = target           # a made-up id ("f65863" for f654fa) in a follow-up
            if kind == "make_topic":
                continue                      # a group needs no "make" step: it exists once a task is in it
            if kind == "add_task" and (str(it.get("title") or "").strip().lower() == gname.lower()
                                       or not re.search(r"\b(add|create|make|new\s+sub-?task)\b", text or "", re.I)):
                continue                      # ...nor a new task ("a new task named Features" = the group), unless the user asked to add one
            if kind == "update_task" and target and str(it.get("group") or "").strip() and str(it.get("task") or "") != target:
                it["task"] = target           # the model put the group change on another task (3 Dec: on "Create memo for Ozamiz CPS")
            if kind == "move_task":
                it["topic"], it["as_group"] = gname, True
            elif kind == "update_task" and str(it.get("group") or "").strip():
                it["group"] = gname           # the group name is the user's, never the model's
            fixed.append(it)
        if target and not any(isinstance(it, dict) and (it.get("as_group") or str(it.get("do", "")).lower() == "update_task" and it.get("group")) for it in fixed):
            fixed.append({"do": "update_task", "task": target, "group": gname})
        items = fixed
    actions, skipped, offers = build(srv, items)
    if not actions and len(named_topics) == 1 and re.search(r"\b(trash|bin|delete|remove|get\s+rid\s+of|throw\s+away|discard)\b", text or "", re.I):
        # the small model answered [] to "put that Features task in the Trash" (Features being a topic): the one topic named is meant.
        # Still only a card; the topic trash can be restored.
        actions, skipped, offers = build(srv, [{"do": "trash_topic", "topic": named_topics[0]["name"]}])
    # only the tasks the user named ("move the Ozamiz CPS memo to Monday" once also moved "Finalize presentation feature")
    actions, left = noxledger.scope(text, actions, [x for tp in srv.load_topics() for x in tp["tasks"]], _names(srv))
    skipped = skipped + left
    for i, a in enumerate(actions):
        a["id"] = "a%d" % (i + 1)
    notes = [n for n in [noxledger.time_note(when_text, actions)] if n]      # "the Tracker keeps dates only, so 8 pm won't be saved"
    if not actions:
        log(srv, ["", "## %s Nox proposed nothing for: %s" % (_stamp(), _one_line(text))] + ["- " + s for s in skipped])
        already = [re.sub(r"^Left out \([^)]*\):\s*", "", s) for s in skipped if "nothing to move" in s]
        if already and not offers:     # not a dead end: say where it is and ask
            return {"plan": None, "skipped": skipped, "offers": [],
                    "said": already[0][0].upper() + already[0][1:].rstrip(".") + ". Where should it go instead? Name the group (or topic) and I'll put up a card."}
        return {"plan": None, "skipped": skipped, "offers": _offers_public(offers),
                "said": "I couldn't find anything I can do safely with that." + ((" " + skipped[0]) if skipped and not offers else "")}
    return _make_plan(srv, actions, skipped, offers, text, notes=notes)


def cascade(srv, offer_id):
    """The button on a refused archive: builds a NEW plan that archives the task and everything unfinished waiting on it (nothing runs until Accept)."""
    _prune()
    o = OFFERS.pop(str(offer_id), None)
    if o is None:
        raise ValueError("That offer has expired. Ask me again.")
    actions, skipped, offers = build(srv, [{"do": "archive_cascade", "task": o["task"]}])
    if not actions:
        return {"plan": None, "skipped": skipped, "offers": [], "said": "I couldn't build that list" + ((": " + skipped[0]) if skipped else ".")}
    return _make_plan(srv, actions, skipped, offers, "archive a task and the tasks waiting on it", how="Proposed (cascade)")


# ---- Nox's one-line reply above the card ----
# Built in code from the plan itself (never by the model), so it can only describe what the card really holds, and it never claims a change
# was made: every line says the change waits for the user's Accept. Kept short and varied so it doesn't read like boilerplate.
# Setting "nox_change_intro": "describe" (default: say what will change) or "short" (one plain line, no details).
INTRO_MODES = ("describe", "short")
_OPEN = ["Sure.", "On it.", "Got it.", "Okay.", "Right.", "Easy enough.", "Can do.", ""]
_ONE = ["I'll {x} once you tap Accept.", "Ready to {x}: check the card {where}.", "Here's the plan: {x}. Your call on the card {where}.",
        "Want me to {x}? Tap Accept if so.", "Lined up: {x}. Nothing changes until you accept it."]
_FEW = ["Here's the plan: {x}. Check the card {where}.", "I'll {x}, once you tap Accept.", "Lined up: {x}. Untick anything you don't want, then Accept.",
        "Ready to {x}. Nothing changes until you accept."]
_MANY = ["That's {n} changes, starting with: {x}, and {more} more. All on the card {where}; nothing changes until you accept.",
         "{n} changes lined up: {x}, plus {more} more. Have a look {where} and untick what you don't want.",
         "Here's the plan, {n} changes in all: {x}, and {more} more. Your call on the card {where}."]
_SHORT = ["Here's what I'd change. Nothing happens until you tap Accept.", "The changes are on the card {where}. Your call.",
          "Check the card {where}; nothing changes until you accept.", "Lined up for your OK {where}."]


def _when(d):
    try:
        day = dt.date.fromisoformat(str(d))
    except ValueError:
        return str(d)
    delta = (day - dt.date.today()).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if 1 < delta < 7:
        return day.strftime("%A")
    return day.strftime("%b ") + str(day.day)


def _q(s, n=50):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return "“%s”" % (s if len(s) <= n else s[:n - 1].rstrip() + "…")


def describe(a):
    """A short verb phrase for one action, e.g. 'move “Finalize presentation” to the Features group'."""
    k, t = a.get("kind"), _q(a.get("title"))
    if k == "add_task":
        task = a.get("task") or {}
        return "add %s to %s%s" % (t, a.get("topic", ""), (", due " + _when(task["due"])) if task.get("due") else "")
    if k == "copy_task":
        return "make a fresh copy of " + t
    if k == "done_task":
        return "mark %s done" % t
    if k == "archive_task":
        return "archive " + t
    if k == "unarchive_task":
        return "bring back " + t
    if k == "move_task":
        return "move %s to the %s topic" % (t, a.get("target", ""))
    if k == "reorder_task":
        m = re.search(r"position (\d+) of", a.get("after", ""))
        return "move %s %s" % (t, ("to position " + m.group(1)) if m else "in the list")
    if k == "update_task":
        ch = a.get("changes") or {}
        if list(ch) == ["group"]:
            return ("move %s to the %s group" % (t, ch["group"])) if ch["group"] else "take %s out of its group" % t
        if list(ch) == ["due"]:
            return ("move %s to %s" % (t, _when(ch["due"]))) if ch["due"] else "clear the due date on " + t
        if list(ch) == ["title"]:
            return "rename %s to %s" % (t, _q(ch["title"]))
        if list(ch) == ["status"]:
            return "set %s to %s" % (t, ch["status"])
        if list(ch) == ["priority"]:
            return ("make %s %s priority" % (t, ch["priority"])) if ch["priority"] else "clear the priority on " + t
        bits = []
        for f, v in ch.items():
            if f == "due":
                bits.append(("due " + _when(v)) if v else "no due date")
            elif f == "priority":
                bits.append((v + " priority") if v else "no priority")
            elif f in ("status", "group", "repeat", "kind", "estimate"):
                bits.append(("%s %s" % (FIELD_NAMES[f], v)) if v else "no " + FIELD_NAMES[f])
            else:
                bits.append("new " + FIELD_NAMES.get(f, f))
        return "update %s (%s)" % (t, ", ".join(bits))
    if k == "make_folder":
        return "make a folder " + _q(a.get("name"))
    if k == "trash_file":
        return "move %s to the trash" % _q(a.get("path"))
    if k == "rename_file":
        return "rename %s to %s" % (_q(a.get("path")), _q(a.get("name")))
    if k == "move_file":
        return "move %s to %s" % (_q(a.get("path")), _q(a.get("to") or "the top folder"))
    if k == "make_topic":
        return "make a topic " + _q(a.get("name"))
    if k == "rename_topic":
        return "rename the %s topic to %s" % (_q(a.get("topic")), _q(a.get("name")))
    if k == "archive_topic":
        return "archive the %s topic" % _q(a.get("topic"))
    if k == "unarchive_topic":
        return "bring back the %s topic" % _q(a.get("topic"))
    if k == "trash_topic":
        return "move the %s topic to the trash" % _q(a.get("topic"))
    if k == "set_topic_label":
        return "mark the %s topic %s" % (_q(a.get("topic")), a.get("label_to", ""))
    return (a.get("label") or "make a change").lower()


def _pick(options, recent, rnd):
    """A random option, avoiding ones that start the same way as Nox's last few replies."""
    seen = " ".join(r[:40].lower() for r in (recent or [])[-3:])
    fresh = [o for o in options if not o.split("{")[0].strip() or o.split("{")[0][:18].lower().strip() not in seen] or options
    return rnd.choice(fresh)


def intro(result, mode="describe", recent=None, spoken=False, rnd=None):
    """Nox's reply line for a proposal result (from propose/cascade). Only describes rows that are really on the card."""
    import random
    rnd = rnd or random
    where = "on the screen" if spoken else "below"
    pl = PLANS.get(((result or {}).get("plan") or {}).get("id") or "")
    acts = pl["actions"] if pl else []
    if not acts:
        if (result or {}).get("offers"):
            return "I can't do that on its own: other tasks wait on it. The card %s can take those along too, if you want." % where
        return (result or {}).get("said") or "I couldn't find anything I can do safely with that."
    if mode == "short":
        line = _pick(_SHORT, recent, rnd).format(where=where)
    else:
        xs = [describe(a) for a in acts]
        if len(xs) == 1:
            line = _pick(_ONE, recent, rnd).format(x=xs[0], where=where)
        elif len(xs) <= 3:
            line = _pick(_FEW, recent, rnd).format(x=", ".join(xs[:-1]) + " and " + xs[-1], where=where)
        else:
            line = _pick(_MANY, recent, rnd).format(n=len(xs), x=", ".join(xs[:2]), more=len(xs) - 2, where=where)
        op = _pick(_OPEN, recent, rnd)
        line = (op + " " + line) if op else line
        line = line[0].upper() + line[1:]
    if (result or {}).get("skipped"):
        line += " I left %s out; the card says why." % ("one thing" if len(result["skipped"]) == 1 else "%d things" % len(result["skipped"]))
    return line


# ---- running ----
def _run_file(a):
    if a["kind"] == "make_folder":
        r = dropbox.mkdir(a["path"], a["name"])
        return "made folder " + r["path"]
    p = dropbox.resolve(a["path"])
    if a.get("sig") is not None and _sig(p) != a["sig"]:
        raise Problem("it changed since I proposed this")
    if a["kind"] == "trash_file":
        r = dropbox.delete(a["path"])
        return "moved to the hidden trash as “%s”" % r["trashed"]
    if a["kind"] == "rename_file":
        r = dropbox.rename(a["path"], a["name"])
        return "renamed to " + r["path"]
    r = dropbox.move(a["path"], a["to"])
    return "moved to " + r["path"]


def _run_task(srv, a, topics):
    if a["kind"] in ("add_task", "copy_task"):
        tp = next((t for t in topics if t["name"] == a["topic"]), None)
        if tp is None:
            raise Problem("that topic no longer exists")
        if a["kind"] == "add_task" and any(x["title"].lower() == a["task"]["title"].lower() for x in tp["tasks"] if not x.get("archived")):
            raise Problem("a task with that title now exists")
        srv.task_save(topics, a["topic"], dict(a["task"]))
        return "added the task" if a["kind"] == "add_task" else "made the copy"
    tp, cur = _task_ref(topics, a["tid"], archived=(a["kind"] == "unarchive_task"))
    tname = tp["name"]                      # (looked up by id, so an earlier rename of the topic in this batch does not matter)
    if a["kind"] == "reorder_task":
        if [t["id"] for t in tp["tasks"]] != a["snap"]["order"]:
            raise Problem("the task order changed since I proposed this")
        taskrules.move(tp, cur["id"], a["to_before"])
        return "reordered"
    if a["kind"] == "move_task":
        if tname != a["snap"]["topic"]:
            raise Problem("the task is no longer in the topic I saw")
        _move_task_between(topics, cur["id"], a["target"])
        return "moved to " + a["target"]
    for k, v in a["snap"].items():
        if str(cur.get(k, "") or "") != str(v or ""):
            raise Problem("the task changed since I proposed this")
    srv.task_save(topics, tname, dict(cur, **a["changes"]))
    return {"done_task": "marked done", "archive_task": "archived", "unarchive_task": "brought back"}.get(a["kind"], "changed the task")


def _run_topic(srv, a):
    """Topic actions. topics_admin takes the data lock itself, so the caller must NOT hold it."""
    ta = srv.topics_admin
    if a["kind"] == "make_topic":
        with srv.LOCK:
            topics = srv.load_topics()
            if any(t["name"].lower() == a["name"].lower() for t in topics):
                raise Problem("a topic with that name now exists")
            topics.append({"name": a["name"], "label": "local-only", "features": [], "tasks": []})
            srv.save_topics(topics)
        return "made the topic"
    with srv.LOCK:
        topics = srv.load_topics()
        archived = set(ta._meta(srv)["archived"])
    t = next((x for x in topics if x["name"] == a["topic"]), None)
    if t is None:
        raise Problem("that topic no longer exists")
    if a["kind"] == "rename_topic":
        ta.rename(srv, a["topic"], a["name"])
        return "renamed"
    if a["kind"] == "archive_topic":
        if a["topic"] in archived:
            raise Problem("it was archived in the meantime")
        ta.set_archived(srv, a["topic"], True)
        return "archived"
    if a["kind"] == "unarchive_topic":
        if a["topic"] not in archived:
            raise Problem("it is no longer archived")
        ta.set_archived(srv, a["topic"], False)
        return "brought back"
    if a["kind"] == "trash_topic":
        ta.trash(srv, a["topic"])
        return "moved to the topic trash (restorable)"
    if a["kind"] == "set_topic_label":
        if t.get("label") != a["snap"]["label"]:
            raise Problem("its label changed since I proposed this")
        with srv.LOCK:
            topics = srv.load_topics()
            next(x for x in topics if x["name"] == a["topic"])["label"] = a["label_to"]
            srv.save_topics(topics)
        return "label set to " + a["label_to"]
    raise Problem("unknown action")


def apply(srv, plan_id, accept, said=""):
    """Runs the ticked rows of a plan, in order. The CALLER MUST NOT hold the server's data lock: each row takes it for itself (topic actions need that).
    Returns {"results": [{"id","ok","text"}], "state": ...}."""
    _prune()
    pl = PLANS.get(str(plan_id))
    if pl is None:
        raise ValueError("That list of changes has expired. Ask me again.")
    if pl["state"] != "proposed":
        raise ValueError("That list was already %s." % pl["state"])
    ids = set(str(i) for i in (accept or []))
    if said and pl.get("src"):          # accepted by a typed "go" / "yes" in the chat (the app decided that in code): keep the words in the chat history
        noxledger.user_note(srv, pl["src"], said)
    pl["state"] = "accepted"                    # a second tap can never run it twice, even if a row failed
    results, lines = [], ["", "## %s Accepted %d of %d action%s (plan %s): “%s”" % (_stamp(), len(ids & {a["id"] for a in pl["actions"]}), len(pl["actions"]),
                                                                              "" if len(pl["actions"]) == 1 else "s", plan_id, pl["text"])]
    for a in pl["actions"]:
        if a["id"] not in ids:
            results.append({"id": a["id"], "ok": None, "text": "Not done (you unticked it)."})
            lines.append("- [%s] skipped (unticked): %s → %s" % (a["id"], a["before"], a["after"]))
            continue
        try:
            group = KINDS[a["kind"]]
            if group == "file":
                with srv.LOCK:
                    msg = _run_file(a)
            elif group == "topic":
                msg = _run_topic(srv, a)
            else:
                with srv.LOCK:
                    topics = srv.load_topics()
                    msg = _run_task(srv, a, topics)
                    srv.save_topics(topics)
            seen, said = noxledger.verify(srv, a)      # read the task back from the SAVED tracker: the confirmation says what it really holds
            if seen is False:
                results.append({"id": a["id"], "ok": False, "text": "Not done: " + said})
                lines.append("- [%s] FAILED (read back) %s: %s → %s (%s)" % (a["id"], a["label"], a["before"], a["after"], said))
                continue
            results.append({"id": a["id"], "ok": True, "text": said or (msg[:1].upper() + msg[1:] + ".")})
            lines.append("- [%s] DONE %s: %s → %s (%s)" % (a["id"], a["label"], a["before"], a["after"], said or msg))
        except (Problem, ValueError, FileNotFoundError, OSError, StopIteration, taskrules.TaskRuleError) as e:
            why = _one_line(e, 160).rstrip(".") or "it could not be done"
            results.append({"id": a["id"], "ok": False, "text": "Not done: " + why + "."})
            lines.append("- [%s] FAILED %s: %s → %s (%s)" % (a["id"], a["label"], a["before"], a["after"], why))
    log(srv, lines)
    summary = noxledger.done_text(results, pl["actions"], " ".join(pl.get("notes", [])))
    if pl.get("src"):
        noxledger.note(srv, pl["src"], summary)
    return {"results": results, "state": "accepted", "summary": summary[summary.find(":") + 1:].strip()}


def decline(srv, plan_id, said=""):
    pl = PLANS.get(str(plan_id))
    if pl is None or pl["state"] != "proposed":
        return {"state": pl["state"] if pl else "expired"}
    pl["state"] = "declined"
    if said and pl.get("src"):
        noxledger.user_note(srv, pl["src"], said)
    if pl.get("src"):
        noxledger.note(srv, pl["src"], "Declined by you: nothing was changed.")
    log(srv, ["", "## %s Declined plan %s (nothing was changed): “%s”" % (_stamp(), plan_id, pl["text"])])
    return {"state": "declined"}
