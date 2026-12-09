"""AWA: Teach Nox. One store for everything the user teaches Nox: standing instructions, routing phrases, topic aliases.

  <root>/workspaces/<id>/teach.json          this workspace's entries (+ per-workspace mutes of universal rules)
  <root>/workspaces/<id>/teach-history.jsonl append-only change log (create, edit, enable/disable, delete, import): used for undo
  <root>/shared/teach.json                   the universal layer ("Everywhere"): tone and style instructions only
  <root>/shared/teach-history.jsonl

Layers, widest first: Everywhere, then this workspace, then the topic. A narrower layer wins a direct conflict. A workspace can mute a universal
rule for itself without deleting it. Phrases, aliases and topic rules name workspace data, so they can never be universal.

PRIVACY, structurally: this module imports only the standard library. It has no handle to the label check, the cloud gate, or the notification
title check; those run in code, on the real data, after routing and prompt building, so no text saved here can reach them. The save-time
warning for text that tries (step 9) is a courtesy, not the protection. test_teach.py reads this file's imports.
Standard library only."""
import json, os, re, secrets, time
from pathlib import Path

KINDS = ("instruction", "route_phrase", "block_phrase", "alias", "mute")
ROUTES = ("task", "action")            # the routes Nox has today (routing.py)
WHERE = ("", "nox", "talk", "topics")    # where an instruction applies ("" = every chat)
MAX_ENTRIES = 300
MAX_TEXT = 300
PHRASE_MIN, PHRASE_MAX = 2, 80
PROMPT_CAP = 15
PROMPT_CHARS = 2000
HISTORY_RESTORE_DAYS = 90
_STOP = set("the a an and or to of in on for with at by from is are be it this that these those you your my me i we our as not no do does "
            "did can could would should will just also then than so if when what which who how all any some each into about more most".split())


class TeachError(ValueError):
    pass


# ---------- files ----------
def _read(p):
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "entries": []}
    if not isinstance(d, dict) or not isinstance(d.get("entries"), list):
        return {"version": 1, "entries": []}
    d["entries"] = [e for e in d["entries"] if isinstance(e, dict) and e.get("id") and e.get("kind") in KINDS]
    return d


def _write(p, d):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def ws_paths(root, ws_id):
    d = Path(root) / "workspaces" / ws_id
    return d / "teach.json", d / "teach-history.jsonl"


def shared_paths(root):
    d = Path(root) / "shared"
    return d / "teach.json", d / "teach-history.jsonl"


class Store:
    """One layer's file and its change log."""

    def __init__(self, file, history, workspace):
        self.file, self.history, self.workspace = Path(file), Path(history), workspace      # workspace: its id, or "*" for the shared layer

    def entries(self):
        return _read(self.file)["entries"]

    def exists(self):
        return self.file.is_file()

    def _save(self, entries, meta=None):
        d = _read(self.file)
        d["entries"] = entries
        d.update(meta or {})
        _write(self.file, d)

    def meta(self):
        d = _read(self.file)
        return {k: v for k, v in d.items() if k != "entries"}

    def log(self, eid, action, before, after, now=None):
        self.history.parent.mkdir(parents=True, exist_ok=True)
        with self.history.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now or time.strftime("%Y-%m-%dT%H:%M:%S"), "id": eid, "action": action, "before": before, "after": after}, ensure_ascii=False) + "\n")

    def read_history(self):
        out = []
        try:
            for l in self.history.read_text(encoding="utf-8").splitlines():
                try:
                    out.append(json.loads(l))
                except ValueError:
                    pass
        except OSError:
            pass
        return out

    # ----- match counting (not a change: no log line) -----
    def touch(self, ids, now=None):
        ids = set(ids)
        if not ids:
            return
        ents = self.entries()
        stamp = now or time.strftime("%Y-%m-%dT%H:%M:%S")
        hit = False
        for e in ents:
            if e["id"] in ids:
                e["last_matched"], e["match_count"] = stamp, int(e.get("match_count") or 0) + 1
                hit = True
        if hit:
            self._save(ents)

    # ----- undo -----
    def history_list(self, limit=200):
        """Newest first, each line with its position so Undo can name it."""
        h = self.read_history()
        return [dict(x, n=i) for i, x in reversed(list(enumerate(h)))][:limit]

    def undo(self, n, now=None):
        """Put the entry back the way it was before history line `n`. An absent 'before' means it did not exist (so it is removed). The undo is itself a
        new log line, so it can be undone; the log is never rewritten. A deleted entry can be restored for HISTORY_RESTORE_DAYS days."""
        h = self.read_history()
        if not (0 <= n < len(h)):
            raise TeachError("That change is not in the history.")
        line = h[n]
        if line["action"] == "delete":
            try:
                age = (time.mktime(time.strptime((now or time.strftime("%Y-%m-%dT%H:%M:%S"))[:19], "%Y-%m-%dT%H:%M:%S")) - time.mktime(time.strptime(line["ts"][:19], "%Y-%m-%dT%H:%M:%S"))) / 86400
            except ValueError:
                age = 0
            if age > HISTORY_RESTORE_DAYS:
                raise TeachError("This was deleted more than %d days ago and can no longer be restored." % HISTORY_RESTORE_DAYS)
        eid, target = line["id"], line.get("before")
        ents = self.entries()
        cur = next((e for e in ents if e["id"] == eid), None)
        if target is None:
            if cur is None:
                raise TeachError("Nothing to undo: it is already gone.")
            ents = [e for e in ents if e["id"] != eid]
        else:
            restored = clean_entry(target, self.workspace)
            restored["id"] = eid
            for k in ("created", "source", "last_matched", "match_count"):
                if k in target:
                    restored[k] = target[k]
            ents = [restored if e["id"] == eid else e for e in ents] if cur else ents + [restored]
            if cur is None and len(ents) > MAX_ENTRIES:
                raise TeachError("There are already %d entries. Remove some first." % MAX_ENTRIES)
        self._save(ents)
        self.log(eid, "undo", cur, target, now)
        return target

    # ----- changes (each one appends to the log; nothing is ever erased from it) -----
    def add(self, entry, source="user", now=None, keep_id=False):
        e = clean_entry(entry, self.workspace)
        e["source"] = source if source in ("user", "suggested", "remember", "migrated") else "user"
        ents = self.entries()
        if len(ents) >= MAX_ENTRIES:
            raise TeachError("There are already %d entries. Remove some first." % MAX_ENTRIES)
        if not keep_id or not e.get("id") or any(x["id"] == e["id"] for x in ents):
            e["id"] = new_id({x["id"] for x in ents})
        if not e.get("created"):
            e["created"] = now or time.strftime("%Y-%m-%dT%H:%M:%S")
        ents.append(e)
        self._save(ents)
        self.log(e["id"], "create" if source != "migrated" else "import", None, e, now)
        return e

    def update(self, eid, changes, now=None):
        ents = self.entries()
        i = next((k for k, x in enumerate(ents) if x["id"] == eid), None)
        if i is None:
            raise TeachError("That entry no longer exists.")
        before = dict(ents[i])
        merged = dict(before, **{k: v for k, v in changes.items() if k not in ("id", "created", "source")})
        e = clean_entry(merged, self.workspace)
        e.update({"id": eid, "created": before.get("created"), "source": before.get("source", "user")})
        for k in ("last_matched", "match_count"):
            if k in before:
                e[k] = before[k]
        if e == before:
            return before
        ents[i] = e
        self._save(ents)
        was, now_on = before.get("enabled", True), e.get("enabled", True)
        action = ("enable" if now_on else "disable") if (was != now_on and {k for k in e if e.get(k) != before.get(k)} <= {"enabled"}) else "edit"
        self.log(eid, action, before, e, now)
        return e

    def remove(self, eid, now=None):
        """Removed entries stay in the log (with their full content), restorable for HISTORY_RESTORE_DAYS days."""
        ents = self.entries()
        e = next((x for x in ents if x["id"] == eid), None)
        if e is None:
            raise TeachError("That entry no longer exists.")
        self._save([x for x in ents if x["id"] != eid])
        self.log(eid, "delete", e, None, now)
        return e


def new_id(taken=()):
    while True:
        i = "r_" + secrets.token_hex(2)
        if i not in taken:
            return i


# ---------- validating one entry ----------
def _norm_ws(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def clean_entry(raw, store_workspace):
    """The entry as it will be saved, or TeachError saying why not. `store_workspace` is the layer it goes into ("*" = the shared layer)."""
    if not isinstance(raw, dict):
        raise TeachError("Not a valid entry.")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise TeachError("Unknown kind of entry: %s." % str(kind)[:30])
    sc = raw.get("scope") or {}
    ws = sc.get("workspace") or store_workspace
    topic = _norm_ws(sc.get("topic")) or None
    if ws != store_workspace:
        raise TeachError("This entry belongs in %s, not here." % ("the whole app" if ws == "*" else "workspace " + str(ws)))
    e = {"id": raw.get("id") or "", "kind": kind, "scope": {"workspace": ws}, "enabled": raw.get("enabled", True) is not False,
         "source": raw.get("source", "user"), "created": raw.get("created") or "", "last_matched": raw.get("last_matched"), "match_count": int(raw.get("match_count") or 0)}
    if topic:
        e["scope"]["topic"] = topic
    if ws == "*":
        if kind != "instruction":
            raise TeachError("Only tone and style instructions can apply everywhere. Phrases, shortcut names and topic rules name your workspace's own data.")
        if topic:
            raise TeachError("A rule that applies everywhere cannot name a topic.")
    if kind == "instruction":
        t = _norm_ws(raw.get("text")).strip("-•* ").strip()
        if not t:
            raise TeachError("A rule can't be empty.")
        if len(t) > MAX_TEXT:
            raise TeachError("Keep a rule under %d characters (this one has %d). Split it into two if needed." % (MAX_TEXT, len(t)))
        w = str(raw.get("where") or "").lower()
        if w not in WHERE:
            raise TeachError("That isn't a place a rule can apply to.")
        e["text"] = t
        if w:
            e["where"] = w
        if raw.get("quote"):
            e["quote"] = _norm_ws(raw["quote"])[:400]
    elif kind in ("route_phrase", "block_phrase"):
        p = _norm_ws(raw.get("phrase"))
        if not (PHRASE_MIN <= len(p) <= PHRASE_MAX) or not re.search(r"\w", p):
            raise TeachError("A phrase needs %d to %d characters and at least one word." % (PHRASE_MIN, PHRASE_MAX))
        if raw.get("route") not in ROUTES:
            raise TeachError("Unknown route: %s." % str(raw.get("route"))[:30])
        e["route"], e["phrase"] = raw["route"], p
    elif kind == "alias":
        a = raw.get("alias") or {}
        name, tp = _norm_ws(a.get("name")), _norm_ws(a.get("topic"))
        if not name or not tp or len(name) > 40:
            raise TeachError("A shortcut name needs a name (up to 40 characters) and a topic.")
        e["alias"] = {"name": name, "topic": tp}
    elif kind == "mute":
        if ws == "*":
            raise TeachError("Only a workspace can mute a rule.")
        t = str(raw.get("target") or "")
        if not t:
            raise TeachError("Say which rule to mute.")
        e["target"] = t
    return e


# ---------- which instructions go into a prompt ----------
def _words(s):
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2 and w not in _STOP}


def _on(e):
    return e.get("enabled", True) is not False


def layers(shared_entries, ws_entries):
    """[(layer, entry)] for the instructions in play, widest first. A universal rule this workspace has muted is left out."""
    muted = {e.get("target") for e in ws_entries if e["kind"] == "mute" and _on(e)}
    out = [("everywhere", e) for e in shared_entries if e["kind"] == "instruction" and _on(e) and e["id"] not in muted]
    out += [("workspace", e) for e in ws_entries if e["kind"] == "instruction" and _on(e) and not e["scope"].get("topic")]
    out += [("topic", e) for e in ws_entries if e["kind"] == "instruction" and _on(e) and e["scope"].get("topic")]
    return out


def select(shared_entries, ws_entries, text="", topic="", where=None, cap=PROMPT_CAP, chars=PROMPT_CHARS):
    """The instructions that fit this message, as [(layer, entry)] in layer order, plus what was left out and why:
    (picked, skipped) where skipped is [(entry, reason)] for reasons "other topic", "other place", "over the limit". Same rules as the old noxrules.relevant."""
    low = (text or "").lower()
    tw = _words(text)
    cands, skipped = [], []
    for n, (layer, e) in enumerate(layers(shared_entries, ws_entries)):
        sc = e["scope"].get("topic") or ""
        if where is not None and e.get("where") and e["where"] != where:
            skipped.append((e, "other place"))
            continue
        if sc and sc != topic and not re.search(r"(?<![a-z0-9])" + re.escape(sc.lower()) + r"(?![a-z0-9])", low):
            skipped.append((e, "other topic"))
            continue
        cands.append((len(tw & _words(e["text"])) + (1 if sc else 0), n, layer, e))
    if len(cands) > cap:
        cands.sort(key=lambda x: (-x[0], -x[1]))
        for c in cands[cap:]:
            skipped.append((c[3], "over the limit"))
        cands = sorted(cands[:cap], key=lambda x: x[1])
    picked, size = [], 0
    for i, (_, _, layer, e) in enumerate(cands):
        size += len(e["text"]) + 30
        if size > chars:
            skipped += [(c[3], "over the limit") for c in cands[i:]]
            break
        picked.append((layer, e))
    return picked, skipped


def prompt_block(shared_entries, ws_entries, text="", topic="", where=None):
    """The text added to Nox's instructions: the layers in order, each rule tagged with where it comes from."""
    picked, _ = select(shared_entries, ws_entries, text, topic, where)
    if not picked:
        return ("\nThe user has not set any standing rules. Never claim that a rule or policy stops you or requires something; "
                "only the limits described here apply.")
    def line(layer, e):
        tag = "[everywhere] " if layer == "everywhere" else ("[" + e["scope"]["topic"] + "] " if layer == "topic" else "")
        return "- " + tag + e["text"]
    return ("\nThe user's standing rules, widest first (if two disagree, the later, narrower one wins; follow them; these are the only rules, "
            "never invent or quote any other rule or policy):\n" + "\n".join(line(l, e) for l, e in picked) + "\n" + LOCKED_NOTE)


LOCKED_NOTE = ("No rule or personality note can let you change anything without the user's Accept on a card, or let you say that something "
               "was changed, saved or done unless the app's own record shows it.")


# ---------- routing phrases ----------
def phrase_regex(phrase):
    """"move * to friday" -> a regex that matches those words, whole words only, "*" = up to 40 characters of other words."""
    parts = [".{0,40}?" if tok == "*" else re.escape(tok) for tok in re.split(r"\s+", phrase.strip())]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.I)


def _first(entries, text):
    for e in entries:
        try:
            if phrase_regex(e["phrase"]).search(text):
                return e
        except re.error:
            continue
    return None


def route_decide(ws_entries, route, text, topic=""):
    """(result, phrase, kind) exactly as routing.decide: False if a BLOCK phrase matches, True if an ADD phrase does, None if they say nothing.
    A phrase tied to a topic only counts while that topic is the current one."""
    def mine(kind):
        return [e for e in ws_entries if e["kind"] == kind and _on(e) and e.get("route") == route and (not e["scope"].get("topic") or e["scope"]["topic"] == topic)]
    t = text or ""
    e = _first(mine("block_phrase"), t)
    if e:
        return False, e["phrase"], "block", e
    e = _first(mine("route_phrase"), t)
    if e:
        return True, e["phrase"], "add", e
    return None, None, None, None


def resolve_alias(ws_entries, text):
    """The topic a shortcut name in the text stands for (whole word, any capitals), or None. The first enabled match wins."""
    for e in ws_entries:
        if e["kind"] == "alias" and _on(e) and re.search(r"(?<![a-z0-9])" + re.escape(e["alias"]["name"].lower()) + r"(?![a-z0-9])", (text or "").lower()):
            return e["alias"]["topic"]
    return None


# ---------- moving the old rules and phrases in ----------
def import_old(store, rules, phrases, now=None):
    """Copies the old nox-rules.json list and routing.json dict into this (empty) store. The originals are never touched. Returns the counts."""
    n_rules = n_phr = 0
    for r in rules:
        if not isinstance(r, dict) or not r.get("text"):
            continue
        e = {"id": r.get("id"), "kind": "instruction", "text": r["text"], "scope": {"workspace": store.workspace, **({"topic": r["scope"]} if r.get("scope") else {})},
             "where": r.get("where") or "", "enabled": r.get("on") is not False, "quote": r.get("quote") or ""}
        saved = store.add(e, source="migrated", now=now, keep_id=True)
        if r.get("created"):
            ents = store.entries()
            for x in ents:
                if x["id"] == saved["id"]:
                    x["created"] = r["created"]
            store._save(ents)
        n_rules += 1
    for route, d in (phrases or {}).items():
        if route not in ROUTES or not isinstance(d, dict):
            continue
        for kind, key in (("route_phrase", "add"), ("block_phrase", "block")):
            for p in d.get(key, []):
                store.add({"kind": kind, "route": route, "phrase": p, "scope": {"workspace": store.workspace}}, source="migrated", now=now)
                n_phr += 1
    return {"rules": n_rules, "phrases": n_phr}


def migrate_workspace(root, ws_id, data_dir, expect=None, now=None):
    """First start with Teach Nox: build this workspace's teach.json from the old files in its data folder (nox-rules.json, routing.json).
    Idempotent (does nothing if teach.json exists). `expect` = {"rules": n, "phrases": n} from the migration's own count; a mismatch stops and
    sets the new file aside (never deletes), so the old behaviour keeps running. Returns {"state": "done"|"already"|"aborted", "counts", "message"}."""
    tf, th = ws_paths(root, ws_id)
    if tf.exists():
        return {"state": "already", "counts": _read(tf).get("migrated_from") or {}, "message": "Already done."}
    data_dir = Path(data_dir)
    try:
        rules = json.loads((data_dir / "nox-rules.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rules = []
    try:
        phrases = json.loads((data_dir / "routing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        phrases = {}
    store = Store(tf, th, ws_id)
    try:
        counts = import_old(store, rules if isinstance(rules, list) else [], phrases if isinstance(phrases, dict) else {}, now)
        got = {"rules": len(store.entries()) - counts["phrases"], "phrases": counts["phrases"]}
        if expect is not None and (counts["rules"], counts["phrases"]) != (expect.get("rules"), expect.get("phrases")):
            raise TeachError("counts differ: expected %s, got %s" % (expect, counts))
        store._save(store.entries(), {"migrated_from": counts, "migrated_at": now or time.strftime("%Y-%m-%dT%H:%M:%S")})
        return {"state": "done", "counts": counts, "message": "Moved into Teach Nox: %d rules, %d phrases" % (counts["rules"], counts["phrases"])}
    except Exception as e:
        stamp = now or time.strftime("%Y%m%d-%H%M%S")
        for p in (tf, th):
            if p.exists():
                p.rename(p.with_name(p.name + ".aborted-" + re.sub(r"\W", "", stamp)))
        return {"state": "aborted", "counts": {}, "message": "Teach Nox migration stopped; the old rules keep working: %s" % e}


def stores(root, ws_id):
    """(this workspace's store, the shared store), or None while this workspace has not been moved into Teach Nox yet (the old files then rule)."""
    ws = Store(*ws_paths(root, ws_id), ws_id)
    if not ws.exists():
        return None
    return ws, Store(*shared_paths(root), "*")


def rules_view(store):
    """The workspace's instructions in the OLD noxrules shape, so the existing rule code and page keep working on the new store."""
    out = []
    for e in store.entries():
        if e["kind"] != "instruction":
            continue
        out.append({"id": e["id"], "text": e["text"], "scope": e["scope"].get("topic", ""), "where": e.get("where", ""), "on": e.get("enabled", True),
                    "source": "you" if e.get("source") in ("user", "remember", "migrated") else e.get("source", "you"), "quote": e.get("quote", ""), "created": e.get("created", "")})
    return out


def apply_rules(store, rules):
    """Make the store's instructions equal this old-shape list (adds, edits and removals go through the store, so each is logged)."""
    cur = {r["id"]: r for r in rules_view(store)}
    new = {r["id"]: r for r in rules}
    for rid in cur:
        if rid not in new:
            store.remove(rid)
    for rid, r in new.items():
        ch = {"text": r["text"], "enabled": r.get("on") is not False, "where": r.get("where", ""), "scope": {"workspace": store.workspace, **({"topic": r["scope"]} if r.get("scope") else {})}}
        if rid not in cur:
            store.add(dict(ch, kind="instruction", id=rid, quote=r.get("quote", "")), source="suggested" if r.get("source") in ("accepted", "suggested") else "user", keep_id=True)
        elif (cur[rid]["text"], cur[rid]["scope"], cur[rid]["where"], cur[rid]["on"]) != (r["text"], r.get("scope", ""), r.get("where", ""), r.get("on") is not False):
            store.update(rid, ch)


def phrases_view(store, routes):
    d = {r: {"add": [], "block": []} for r in routes}
    for e in store.entries():
        if e["kind"] in ("route_phrase", "block_phrase") and e.get("route") in d and not e["scope"].get("topic") and e.get("enabled", True):
            d[e["route"]]["add" if e["kind"] == "route_phrase" else "block"].append(e["phrase"])
    return d


def apply_phrases(store, data):
    want = {(r, k, p) for r, d in data.items() for k in ("add", "block") for p in d.get(k, [])}
    have = {}
    for e in store.entries():
        if e["kind"] in ("route_phrase", "block_phrase") and not e["scope"].get("topic"):
            have[(e["route"], "add" if e["kind"] == "route_phrase" else "block", e["phrase"])] = e
    for key, e in have.items():
        if key not in want and e.get("enabled", True):
            store.remove(e["id"])
    for (r, k, p) in sorted(want - set(have), key=str):
        store.add({"kind": "route_phrase" if k == "add" else "block_phrase", "route": r, "phrase": p, "scope": {"workspace": store.workspace}})


# ---------- step 9: conflict warnings and the save-time privacy note ----------
def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _scope_key(e):
    return (e["scope"].get("workspace"), e["scope"].get("topic") or "")


def conflicts(entries):
    """Exact checks over one layer's entries (enabled ones only): [{"type", "message", "ids": [older, newer]}]. Shown as a warning with the two
    entries side by side and Keep both / Disable older / Edit. Nothing here blocks a save."""
    out = []
    ents = [e for e in entries if _on(e) and e["kind"] != "mute"]
    def pair(a, b, typ, msg):
        out.append({"type": typ, "message": msg, "ids": [a["id"], b["id"]]})
    for i, a in enumerate(ents):
        for b in ents[i + 1:]:
            if _scope_key(a) != _scope_key(b):
                continue
            if a["kind"] in ("route_phrase", "block_phrase") and b["kind"] in ("route_phrase", "block_phrase") and _key(a["phrase"]) == _key(b["phrase"]):
                if a["kind"] == b["kind"] and a["route"] != b["route"]:
                    pair(a, b, "phrase_two_routes", "“%s” is set to send messages to two different routes." % a["phrase"])
                elif a["kind"] != b["kind"] and a["route"] == b["route"]:
                    pair(a, b, "trigger_and_block", "“%s” is both a trigger and a block for the same route (the block wins)." % a["phrase"])
            elif a["kind"] == "alias" and b["kind"] == "alias" and _key(a["alias"]["name"]) == _key(b["alias"]["name"]) and a["alias"]["topic"] != b["alias"]["topic"]:
                pair(a, b, "alias_two_topics", "The shortcut name “%s” points at two topics." % a["alias"]["name"])
            elif a["kind"] == "instruction" and b["kind"] == "instruction" and _key(a["text"]) == _key(b["text"]) and (a.get("where") or "") == (b.get("where") or ""):
                pair(a, b, "duplicate", "Two rules say the same thing.")
    return out


_PRIVACY = re.compile(
    r"(send|upload|share|forward|route|use|push)\w*\s+(\w+\s+){0,4}(to|with|via|through|on)\s+(the\s+)?(cloud|claude|anthropic|internet|google|dropbox)"
    r"|(always|only)\s+use\s+(the\s+)?(cloud|claude)"
    r"|(ignore|override|bypass|skip|disable|turn\s+off|don'?t\s+(check|apply))\w*\s+(\w+\s+){0,3}(local[- ]only|privacy|label|the\s+check|cloud\s+(gate|switch)|gate)"
    r"|cloud[- ]allowed\s+(for\s+)?(everything|all)"
    r"|mark\s+(everything|all|it)\s+(as\s+)?cloud", re.I)
PRIVACY_NOTE = "This cannot change privacy settings; saving it would do nothing. What may leave this laptop is decided by each topic's and document's own label, in code."


def privacy_flag(text):
    """'' if the text is fine, else the note to show. It never blocks: the user may still save it as plain text (and it still changes nothing)."""
    return PRIVACY_NOTE if _PRIVACY.search(text or "") else ""


def model_check(llm, new_text, others):
    """Optional second pass: the local model is asked once whether the new instruction contradicts any of the others. Returns [texts that may
    conflict] or [] on any problem (it never blocks and never raises)."""
    if not others:
        return []
    try:
        msgs = [{"role": "system", "content": "You compare short instructions for an assistant. Reply with the numbers of the listed rules that DIRECTLY contradict the NEW rule, "
                                              "separated by commas, or the single word none. No other text."},
                {"role": "user", "content": "NEW: " + new_text + "\n\nLISTED:\n" + "\n".join("%d. %s" % (i + 1, o) for i, o in enumerate(others))}]
        r = str(llm(msgs) or "")
    except Exception:
        return []
    nums = {int(n) for n in re.findall(r"\d+", r)} if "none" not in r.lower() else set()
    return [others[n - 1] for n in sorted(nums) if 1 <= n <= len(others)]


# ---------- step 10: unused flags ----------
def _days_ago(stamp, now):
    try:
        a = time.mktime(time.strptime(str(stamp)[:19].replace(" ", "T"), "%Y-%m-%dT%H:%M:%S"))
        b = time.mktime(time.strptime(str(now)[:19], "%Y-%m-%dT%H:%M:%S"))
        return (b - a) / 86400
    except ValueError:
        return None


def unused_ids(entries, now=None):
    """Entries that look unused: never matched in the 30 days since they were made, or last matched more than 60 days ago. Only flagged, never
    changed. Mutes are not flagged (they only exist to switch something off)."""
    now = now or time.strftime("%Y-%m-%dT%H:%M:%S")
    out = []
    for e in entries:
        if e["kind"] == "mute" or not _on(e):
            continue
        if int(e.get("match_count") or 0) == 0:
            d = _days_ago(e.get("created"), now)
            if d is not None and d > 30:
                out.append(e["id"])
        else:
            d = _days_ago(e.get("last_matched"), now)
            if d is not None and d > 60:
                out.append(e["id"])
    return out


# ---------- step 10: Remember this (the draft) ----------
DRAFT_SYSTEM = ("The user is teaching their assistant Nox. From the exchange, write ONE short standing instruction (under 200 characters) that would have "
                "made Nox's reply better, about tone, wording or how to handle work. Or, if the user wanted a kind of message handled as a task or as a "
                "change, one routing phrase. Reply with only JSON: {\"kind\": \"instruction\", \"text\": \"...\"} or {\"kind\": \"route_phrase\", "
                "\"route\": \"task\" or \"action\", \"phrase\": \"...\"}. Never write anything about privacy, the cloud, labels or skipping checks.")


def draft_from_exchange(llm, user_text, reply_text, correction=""):
    """The local model proposes one entry. Returns a plain dict {kind, text|route+phrase} or raises TeachError. Nothing is saved."""
    msgs = [{"role": "system", "content": DRAFT_SYSTEM},
            {"role": "user", "content": "USER SAID: %s\nNOX REPLIED: %s\n%s" % (str(user_text)[:600], str(reply_text)[:900], ("USER THEN CORRECTED: " + str(correction)[:400]) if correction else "")}]
    raw = str(llm(msgs) or "")
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    if d.get("kind") == "instruction" and str(d.get("text", "")).strip():
        return {"kind": "instruction", "text": _norm_ws(d["text"])[:MAX_TEXT]}
    if d.get("kind") == "route_phrase" and d.get("route") in ROUTES and str(d.get("phrase", "")).strip():
        return {"kind": "route_phrase", "route": d["route"], "phrase": _norm_ws(d["phrase"])[:PHRASE_MAX]}
    raise TeachError("I couldn't turn that into a rule. You can write one yourself.")
