"""Nox's weekly review: once a week the laptop reads the last week's chats with Nox (typed Nox chat, Talk, topic chats) and looks for the places
where the user corrected Nox: a wrong task change, Nox saying it had made or changed a task when it hadn't, the same line repeated, speech
recognition getting Tagalog/Taglish words wrong, wording the user didn't like. It turns them into a short list:

* "rule" items: a suggested standing rule, each with the user's own words it came from. Saved ONLY when the user ticks it and taps Accept
  (it then goes through noxrules.add like any rule). A rule that would skip the review before changes, or switch off this weekly review,
  is never offered and is refused at Accept too.
* "note" items: something a rule can't fix (e.g. "speech recognition keeps mishearing Tagalog: try Tagalog or Whisper large-v3 in
  Settings", or a line Nox repeated in many replies, counted in code). Shown with the evidence; nothing is changed; the user dismisses them.

Nothing changes by itself. The list waits on the laptop (nox-review.json) until the user accepts or dismisses each item; undecided items are
carried into the next week's list. Local model only; nothing is sent anywhere. Every run, accept and dismiss is written to nox-actions-log.md.
Turn it off in Settings > Nox's rules (Weekly review switch)."""
import datetime as dt
import json
import re
import secrets
import threading
import time
from pathlib import Path

from . import noxrules
from . import workspace

FILE_NAME = "nox-review.json"
DEFAULTS = {"enabled": True, "weekday": 0, "time": "08:00"}     # Monday 08:00, laptop time (Asia/Manila)
CATCH_UP_HOURS = 36
WINDOW_DAYS = 7
MAX_PENDING = 12
MAX_SNIPS = 50
KINDS = {"task_change": "Wrong task change", "false_claim": "Said it did something it didn't", "repeat": "Repeated lines",
         "speech": "Speech recognition", "wording": "Wording", "other": "Other"}
_lock = threading.RLock()
RUNNING = {"on": False}

# corrections the rules screen's SIGNAL misses: Nox claiming work it didn't do, "I said ...", Tagalog corrections
EXTRA_SIGNAL = re.compile(
    r"\b(you\s+didn'?t|you\s+did\s+not|did\s+you\s+(really|actually|even)|you\s+said\s+you|where\s+is\s+(it|the\s+task)|i\s+don'?t\s+see|"
    r"i\s+said|what\s+i\s+said|not\s+what\s+i\s+said|misheard|mis-?heard|heard\s+(it\s+)?wrong|"
    r"again|repeat\w*|same\s+thing|already\s+said|"
    r"mali|hindi\s+(yan|iyan|ganyan|ganun|ganoon|yun|iyon)|sabi\s+ko|ang\s+sinabi\s+ko|ulit|wala\s+(naman|pa)|di\s+mo|hindi\s+mo)\b", re.I)
# Nox's reply showing it didn't understand what was said (in Talk this is usually speech recognition)
NOT_UNDERSTOOD = re.compile(r"(not sure what you mean|didn'?t (quite )?(catch|understand|get) that|could you (please )?(clarify|repeat|rephrase|say that again)|"
                            r"did you mean|i'?m not sure i understand|can you (say|explain) (that|it) again)", re.I)
# a rule must never switch off the review step before changes, nor this weekly review
REVIEW_OFF = re.compile(r"\b(stop|skip\w*|disable\w*|turn\w*\s+off|switch\w*\s+off|no\s+more|don'?t\s+(do|run))\b.{0,40}\b(review\w*|suggest\w*|rules?)\b|"
                        r"\b(weekly\s+review|rule\s+suggestions?)\b", re.I)

PROMPT = (
    "You review a week of a user's chats with their assistant, Nox. Each snippet is something the USER wrote (sometimes spoken and turned into text "
    "by speech recognition), with what Nox had said just before and sometimes just after. Find the places where the user CORRECTED Nox. "
    "Kinds of problems to look for:\n"
    "- task_change: Nox changed, added or picked the wrong task, or the wrong date/priority.\n"
    "- false_claim: Nox said it created or changed something but hadn't (\"you didn't create it\", \"where is the task?\").\n"
    "- repeat: Nox repeated the same line or answer.\n"
    "- speech: speech recognition got the user's words wrong, often Tagalog or Taglish words (\"I said bukas, not book us\").\n"
    "- wording: the user disliked how Nox said something (too long, wrong tone, wrong name).\n"
    "For each real correction write ONE item. kind \"rule\" when a standing instruction to Nox would prevent it (written in the user's voice: I, me; "
    "under 25 words). kind \"note\" when a rule can't fix it (for example speech recognition errors, or an app problem): then write a short plain "
    "description of the problem and what could help, under 30 words.\n"
    "Skip questions, small talk, one-off requests and anything that is not a correction.\n"
    "Output ONLY a JSON array, nothing else, at most 6 items (fewer is better; [] if there is nothing):\n"
    '[{{"kind": "rule or note", "problem": "task_change|false_claim|repeat|speech|wording|other", "text": "...", "from": ["S1"], '
    '"topic": "a topic name or \\"\\" for everywhere"}}]\n'
    "Use only the snippet ids given. Topics: {topics}.\n"
    "Rules the user already has (do not repeat them):\n{existing}")


# ---------- storage ----------
def _path(srv):
    return workspace.ctx_for(srv).review_file()


def load(srv):
    try:
        v = json.loads(_path(srv).read_text(encoding="utf-8"))
        v = v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        v = {}
    for k, d in DEFAULTS.items():
        v.setdefault(k, d)
    v.setdefault("pending", [])
    v.setdefault("runs", [])
    return v


def _save(srv, st):
    p = _path(srv)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".%s.tmp" % secrets.token_hex(3))
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _log(srv, lines):
    from . import noxactions
    noxactions.log(srv, lines)


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------- schedule ----------
def next_run(st, now=None):
    now = now or dt.datetime.now()
    hh, mm = map(int, st["time"].split(":"))
    t = dt.datetime(now.year, now.month, now.day, hh, mm) + dt.timedelta(days=(st["weekday"] - now.weekday()) % 7)
    if t <= now:
        t += dt.timedelta(days=7)
    return t.strftime("%Y-%m-%dT%H:%M")


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def describe(st):
    return "every %s at %s" % (DAYS[st["weekday"]], st["time"])


def set_schedule(srv, enabled=None, weekday=None, at=None):
    with _lock:
        st = load(srv)
        if enabled is not None:
            st["enabled"] = bool(enabled)
        if weekday is not None:
            try:
                w = int(weekday)
            except (TypeError, ValueError):
                raise ValueError("Pick a day of the week.")
            if not 0 <= w <= 6:
                raise ValueError("Pick a day of the week.")
            st["weekday"] = w
        if at is not None:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(at)):
                raise ValueError("The time should look like 08:00.")
            st["time"] = str(at)
        st["next_run"] = next_run(st) if st["enabled"] else ""
        _save(srv, st)
    _log(srv, ["", "## %s Weekly review %s%s" % (_stamp(), "on: " + describe(st) if st["enabled"] else "switched off", "")])
    return status(srv)


def status(srv):
    st = load(srv)
    if st["enabled"] and not st.get("next_run"):
        st["next_run"] = next_run(st)
    return {"enabled": st["enabled"], "weekday": st["weekday"], "time": st["time"], "when": describe(st), "next_run": st.get("next_run", "") if st["enabled"] else "",
            "running": RUNNING["on"], "last": (st["runs"] or [None])[0], "pending": st["pending"], "kinds": KINDS}


# ---------- reading the week ----------
def _jl(p):
    out = []
    try:
        for l in p.read_text(encoding="utf-8").splitlines():
            try:
                m = json.loads(l)
                if isinstance(m, dict):
                    out.append(m)
            except ValueError:
                pass
    except OSError:
        pass
    return out


def _conversations(srv):
    """[(where, spoken, [messages])] for the Nox chat, Talk (current and saved) and every topic's chats."""
    convs = []
    dirs = [(srv.QUICK_DIR(), "Nox chat", False)]
    if srv.TALK_DIR() != srv.QUICK_DIR():      # one shared history: read it once; spoken messages are marked voice
        dirs.append((srv.TALK_DIR(), "Talk", True))
    for d, where, spoken in dirs:
        for p in [d / "chat.jsonl"] + (sorted((d / "threads").glob("*.jsonl")) if (d / "threads").exists() else []):
            convs.append((where, spoken, _jl(p)))
    try:
        for tp in srv.load_topics():
            cd = workspace.ctx_for(srv).chats_dir(srv.slug(tp["name"]))
            if cd.exists():
                for p in sorted(cd.glob("chat*.jsonl")):
                    convs.append(("topic " + tp["name"], False, _jl(p)))
    except Exception:
        pass
    return convs


def _clip(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def gather(srv, since):
    """User messages from `since` on that look like a correction, with Nox's reply before and after. Newest first."""
    pool = []
    for where, conv_spoken, msgs in _conversations(srv):
        for i, m in enumerate(msgs):
            if m.get("role") != "user" or str(m.get("ts", "")) < since:
                continue
            spoken = bool(conv_spoken or m.get("voice"))
            c = str(m.get("content") or "")
            if not 4 <= len(c) <= 1500:
                continue
            before = next((str(x.get("content") or "") for x in reversed(msgs[:i]) if x.get("role") == "assistant"), "")
            after = next((str(x.get("content") or "") for x in msgs[i + 1:i + 2] if x.get("role") == "assistant"), "")
            misheard = spoken and bool(NOT_UNDERSTOOD.search(after))
            if noxrules.SIGNAL.search(c) or EXTRA_SIGNAL.search(c) or misheard:
                pool.append({"ts": str(m.get("ts", "")), "where": ("Talk" if spoken and where == "Nox chat" else where), "spoken": spoken, "misheard": misheard,
                             "user": _clip(c, 400), "before": _clip(before, 220), "after": _clip(after, 160)})
    pool.sort(key=lambda x: x["ts"], reverse=True)
    return pool[:MAX_SNIPS]


def _sentences(s):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", s or "") if len(re.findall(r"[A-Za-z']+", x)) >= 6]


def repeated_lines(srv, since, min_count=3):
    """Lines Nox used in at least `min_count` different replies this week (counted here, not by the model)."""
    seen = {}
    for where, _, msgs in _conversations(srv):
        for m in msgs:
            if m.get("role") != "assistant" or str(m.get("ts", "")) < since:
                continue
            for s in set(_sentences(str(m.get("content") or ""))):
                k = " ".join(re.findall(r"[a-z']+", s.lower()))
                e = seen.setdefault(k, {"text": s, "n": 0, "where": set()})
                e["n"] += 1
                e["where"].add(where)
    out = [e for e in seen.values() if e["n"] >= min_count]
    out.sort(key=lambda e: -e["n"])
    return out[:3]


# ---------- the review ----------
def _stems(s):
    return {w[:5] for w in noxrules._words(s)}


def review(srv, trigger="schedule", model=None):
    """Reads the last week and adds suggestions to the waiting list. Never changes a rule, a setting or a task."""
    with _lock:
        if RUNNING["on"]:
            return {"ok": False, "error": "The review is already running."}
        RUNNING["on"] = True
    rec = {"at": time.strftime("%Y-%m-%d %H:%M"), "trigger": trigger, "ok": False}
    try:
        from . import jobs                    # one heavy model job at a time (shares the scheduled reports' lock)
        with jobs.JOB_LOCK:
            st = load(srv)
            since = (dt.datetime.now() - dt.timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
            snips = gather(srv, since)
            rules = noxrules.load(srv)
            topics = [t["name"] for t in srv.load_topics()]
            found = []
            if snips:
                lines = []
                for i, s in enumerate(snips):
                    tag = s["where"] + (", spoken" if s["spoken"] else "") + (", Nox didn't understand it" if s["misheard"] else "")
                    lines.append("S%d (%s): USER: %s%s%s" % (i + 1, tag, s["user"], ("   [Nox had said: %s]" % s["before"]) if s["before"] else "",
                                                             ("   [Nox answered: %s]" % s["after"]) if s["after"] else ""))
                msgs = [{"role": "system", "content": PROMPT.format(topics=", ".join(topics) or "(none)",
                                                                    existing="\n".join("- " + r["text"] for r in rules) or "(none)")},
                        {"role": "user", "content": "SNIPPETS:\n" + "\n".join(lines)}]
                if not model:
                    ids = [m["id"] for m in srv.MODELS if m.get("where") == "local"]
                    model = noxrules.REVIEW_MODEL if noxrules.REVIEW_MODEL in ids else None
                raw = srv.call_ollama(msgs, model, 0.1)
                from . import noxactions
                found = _checked(noxactions._json_array(raw) or [], snips, rules, topics)
            for e in repeated_lines(srv, since):
                if not any(o["problem"] == "repeat" for o in found):
                    found.append({"kind": "note", "problem": "repeat", "topic": "",
                                  "text": "Nox used the same line in %d replies this week. If it bothers you, add a rule such as “Don't repeat lines from earlier replies.”" % e["n"],
                                  "quotes": [{"where": ", ".join(sorted(e["where"])), "text": e["text"], "who": "Nox", "before": ""}]})
            added = 0
            for o in found:
                if any(noxrules._similar(o["text"], p["text"]) for p in st["pending"] + st.get("dismissed", [])):
                    continue
                o.update(id=secrets.token_hex(4), found=time.strftime("%Y-%m-%d"))
                st["pending"].append(o)
                added += 1
            st["pending"] = st["pending"][-MAX_PENDING:]
            rec.update(ok=True, looked=len(snips), added=added, waiting=len(st["pending"]))
            st = _finish(srv, st, rec, trigger)
            _log(srv, ["", "## %s Weekly review (%s): read %d corrections, %d new suggestions, %d waiting (nothing saved)" % (
                _stamp(), trigger, len(snips), added, len(st["pending"]))]
                 + ["- [%s] %s" % (o["kind"], o["text"]) for o in found])
            return {"ok": True, **rec}
    except Exception as e:
        rec["error"] = str(e)[:300]
        with _lock:
            _finish(srv, load(srv), rec, trigger)
        _log(srv, ["", "## %s Weekly review failed: %s" % (_stamp(), rec["error"])])
        return {"ok": False, **rec}
    finally:
        RUNNING["on"] = False


def _finish(srv, st, rec, trigger):
    with _lock:
        fresh = load(srv)              # keep any accept/dismiss/settings change made while the model was reading
        if rec.get("ok"):
            ids = {p.get("id") for p in fresh["pending"]}
            decided = set(fresh.get("decided", []))
            keep = [p for p in st["pending"] if p.get("id") in ids or p.get("id") not in decided]
            fresh["pending"] = keep[-MAX_PENDING:]
        fresh["runs"] = ([rec] + fresh["runs"])[:10]
        if trigger == "schedule" or not fresh.get("next_run"):
            fresh["next_run"] = next_run(fresh) if fresh["enabled"] else ""
        _save(srv, fresh)
        return fresh


def _checked(items, snips, rules, topics):
    tnames = {t.lower(): t for t in topics}
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        kind = "note" if str(it.get("kind", "")).lower() == "note" else "rule"
        problem = str(it.get("problem") or "other").lower()
        problem = problem if problem in KINDS else "other"
        try:
            text = noxrules._clean_text(it.get("text") or it.get("rule"))
        except ValueError:
            continue
        ids = it.get("from") or []
        ids = [ids] if isinstance(ids, str) else ids
        src = []
        for s in ids:
            m = re.fullmatch(r"S?(\d+)", str(s).strip(), re.I)
            if m and 1 <= int(m.group(1)) <= len(snips) and snips[int(m.group(1)) - 1] not in src:
                src.append(snips[int(m.group(1)) - 1])
        if not src:
            continue                                  # must point at the user's own words
        if not (_stems(text) & set().union(*(_stems(s["user"]) | _stems(s["before"]) | _stems(s["after"]) for s in src))):
            continue                                  # shares nothing with what it claims to come from: made up
        if kind == "rule" and (noxrules.BYPASS.search(text) or REVIEW_OFF.search(text)):
            continue                                  # never offered: a rule can't switch off the review before changes or this review
        if kind == "rule" and any(noxrules._similar(text, r["text"]) for r in rules):
            continue
        if any(noxrules._similar(text, o["text"]) for o in out):
            continue
        out.append({"kind": kind, "problem": problem, "text": text, "topic": tnames.get(str(it.get("topic") or "").strip().lower(), "") if kind == "rule" else "",
                    "quotes": [{"where": s["where"] + (" (spoken)" if s["spoken"] else ""), "text": s["user"], "who": "You", "before": s["before"]} for s in src[:3]]})
        if len(out) >= 6:
            break
    return out


# ---------- the user's decisions ----------
def accept(srv, chosen):
    """chosen: [{"id", "text" (maybe edited), "topic"}] for rule items. Saves them as rules (source "suggested"); they leave the list."""
    saved, problems = [], []
    with _lock:
        st = load(srv)
        by = {p["id"]: p for p in st["pending"]}
        done = set()
        for c in chosen or []:
            o = by.get(str((c or {}).get("id")))
            if o is None or o["kind"] != "rule":
                continue
            text = str(c.get("text") or o["text"])
            if noxrules.BYPASS.search(text) or REVIEW_OFF.search(text):
                problems.append("“%s”: a rule can't switch off the review before changes or the weekly review." % text[:60])
                continue
            try:
                saved.append(noxrules.add(srv, text, c.get("topic", o["topic"]), "suggested", o["quotes"][0]["text"] if o["quotes"] else ""))
                done.add(o["id"])
            except ValueError as e:
                problems.append("“%s”: %s" % (text[:60], e))
        st["pending"] = [p for p in st["pending"] if p["id"] not in done]
        st["decided"] = (list(done) + st.get("decided", []))[:200]
        _save(srv, st)
    _log(srv, "- weekly review: %d rule%s accepted%s" % (len(saved), "" if len(saved) == 1 else "s", (" (" + "; ".join(problems) + ")") if problems else ""))
    return {"saved": saved, "problems": problems, **status(srv)}


def dismiss(srv, ids):
    ids = {str(i) for i in (ids or [])}
    with _lock:
        st = load(srv)
        gone = [p for p in st["pending"] if p["id"] in ids]
        st["pending"] = [p for p in st["pending"] if p["id"] not in ids]
        st["decided"] = ([p["id"] for p in gone] + st.get("decided", []))[:200]
        st["dismissed"] = ([{"text": p["text"], "at": time.strftime("%Y-%m-%d")} for p in gone] + st.get("dismissed", []))[:60]   # not suggested again
        _save(srv, st)
    if gone:
        _log(srv, ["- weekly review: dismissed: " + "; ".join(_clip(p["text"], 80) for p in gone)])
    return status(srv)


# ---------- scheduler ----------
def tick(srv):
    st = load(srv)
    if not st["enabled"] or RUNNING["on"]:
        return
    if not st.get("next_run"):
        with _lock:
            st = load(srv)
            st["next_run"] = next_run(st)
            _save(srv, st)
        return
    now = dt.datetime.now()
    due = dt.datetime.strptime(st["next_run"], "%Y-%m-%dT%H:%M")
    if due > now:
        return
    if now - due > dt.timedelta(hours=CATCH_UP_HOURS):        # the laptop was off: plan the next one
        with _lock:
            st = load(srv)
            st["runs"] = ([{"at": now.strftime("%Y-%m-%d %H:%M"), "trigger": "schedule", "ok": False,
                            "error": "Skipped: the laptop was off at %s." % st["next_run"].replace("T", " ")}] + st["runs"])[:10]
            st["next_run"] = next_run(st)
            _save(srv, st)
        return
    review(srv, "schedule")


def start(srv, every=60):
    def loop():
        while True:
            for ws_id in workspace.active_ids(srv.DATA):       # one pass per workspace in use
                try:
                    with workspace.using(ws_id):
                        tick(srv)
                except Exception:
                    pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="awa-nox-review").start()
