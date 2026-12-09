"""Nox's rules: short standing instructions from the user ("PDMS deadlines are at 8 pm", "update a task's due date instead of making a new task").

How they reach the model: nothing is trained. The rules that fit the message are put into the instructions Nox gets each time (chat, Talk, topic
chats, and the proposals for task and file changes). A rule for "everywhere" is always included; a rule for one topic is included when that topic
is in play (its own chat, or the message names it). If there are more rules than fit, the ones that share the most words with the message win.

Where they come from: the user writes them in Settings, or asks for suggestions: Nox reads the recent chats, picks out the places where the
user corrected it or said how they want things done, and proposes rules. Each suggestion shows the user's own words it came from. Nothing is
saved until the user ticks it and taps Accept, and the wording can be changed first. Everything is logged in nox-actions-log.md.
Everything stays on the laptop (local model only)."""
import json
import re
import secrets
import time
from pathlib import Path

from . import workspace
from . import teach

FILE_NAME = "nox-rules.json"
MAX_RULES = 100            # stored
MAX_LEN = 300              # characters in one rule
PROMPT_CAP = 15            # rules put into one prompt
PROMPT_CHARS = 2000
SUGGEST_TTL = 2 * 3600
SUGGESTIONS = {}           # id -> {"t", "items": [...]}: kept on the laptop; the app sends back only ids and (edited) wording

_STOP = set("the a an and or to of in on for with at by from is are be it this that these those you your my me i we our as not no do does "
            "did can could would should will just also then than so if when what which who how all any some each into about more most".split())


def _path(srv):
    return workspace.ctx_for(srv).rules_file()


def _teach(srv):
    """(workspace store, shared store) once this workspace lives in Teach Nox, else None (the old file is used)."""
    try:
        return teach.stores(srv.DATA, workspace.ctx_for(srv).id)
    except (AttributeError, KeyError):
        return None


def load(srv):
    t = _teach(srv)
    if t:
        return teach.rules_view(t[0])
    try:
        v = json.loads(_path(srv).read_text(encoding="utf-8"))
        return [r for r in v if isinstance(r, dict) and r.get("text")] if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def _save(srv, rules):
    t = _teach(srv)
    if t:
        teach.apply_rules(t[0], rules)
        return
    p = _path(srv)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rules, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _clean_text(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip().strip("-•* ").strip()
    if not s:
        raise ValueError("A rule can't be empty.")
    if len(s) > MAX_LEN:
        raise ValueError("Keep a rule under %d characters (this one has %d). Split it into two if needed." % (MAX_LEN, len(s)))
    return s


def _clean_scope(srv, scope):
    scope = str(scope or "").strip()
    if not scope:
        return ""
    names = {t["name"].lower(): t["name"] for t in srv.load_topics()}
    if scope.lower() not in names:
        raise ValueError("There is no topic called “%s”." % scope[:60])
    return names[scope.lower()]


# Where a rule applies (Kris, 3 Dec: "separate the rules for each tab"). "" = everywhere.
WHERE = {"": "Everywhere", "nox": "Nox chat (typed)", "talk": "Talk (voice)", "topics": "Topic chats"}


def _clean_where(where):
    w = str(where or "").strip().lower()
    if w not in WHERE:
        raise ValueError("“%s” isn't a place a rule can apply to." % w[:30])
    return w


def _label(r):
    bits = [WHERE[r["where"]]] if r.get("where") in WHERE and r.get("where") else []
    if r.get("scope"):
        bits.append(r["scope"])
    return (" (" + ", ".join(bits) + ")") if bits else ""


def _log(srv, lines):
    from . import noxactions          # the same logbook as the task and file changes
    noxactions.log(srv, lines)


def is_on(r):
    """A rule can be switched off without deleting it (Kris, 3 Dec). Rules saved before the switch existed have no "on" and count as on."""
    return r.get("on") is not False


def add(srv, text, scope="", source="you", quote="", where=""):
    text = _clean_text(text)
    bad = locked_problem(text)
    if bad:
        raise ValueError(bad)
    with srv.LOCK:
        rules = load(srv)
        if len(rules) >= MAX_RULES:
            raise ValueError("There are already %d rules. Remove some first." % MAX_RULES)
        r = {"id": secrets.token_hex(4), "text": text, "scope": _clean_scope(srv, scope), "where": _clean_where(where), "on": True, "source": source,
             "quote": re.sub(r"\s+", " ", str(quote or ""))[:400], "created": time.strftime("%Y-%m-%d %H:%M")}
        if any(_similar(r["text"], x["text"]) and x.get("scope", "") == r["scope"] and x.get("where", "") == r["where"] for x in rules):
            raise ValueError("There is already a rule that says that.")
        rules.append(r)
        _save(srv, rules)
    _log(srv, ["", "## %s Rule added (%s)%s: %s" % (_stamp(), source, _label(r), r["text"])])
    return r


def update(srv, rid, text=None, scope=None, where=None, on=None):
    if text is not None:
        text = _clean_text(text)
        bad = locked_problem(text)
        if bad:
            raise ValueError(bad)
    with srv.LOCK:
        rules = load(srv)
        r = next((x for x in rules if x.get("id") == rid), None)
        if r is None:
            raise ValueError("That rule no longer exists.")
        old = dict(r)
        if text is not None:
            r["text"] = text
        if scope is not None:
            r["scope"] = _clean_scope(srv, scope)
        if where is not None:
            r["where"] = _clean_where(where)
        if on is not None:
            r["on"] = bool(on)
        _save(srv, rules)
    if on is not None and is_on(old) != is_on(r) and text is None and scope is None and where is None:
        _log(srv, ["", "## %s Rule switched %s%s: %s" % (_stamp(), "on" if is_on(r) else "off", _label(r), r["text"])])
    else:
        _log(srv, ["", "## %s Rule changed: “%s”%s → “%s”%s%s" % (_stamp(), old["text"], _label(old), r["text"], _label(r), "" if is_on(r) else " (off)")])
    return r


def reorder(srv, ids):
    """Puts the rules in the order given (the app sends every id). Ids it doesn't know are ignored; rules missing from the list keep their place
    at the end, so a list sent from an old page never loses a rule. Order matters only for ties when there are more rules than fit a prompt."""
    ids = [str(i) for i in (ids or [])]
    with srv.LOCK:
        rules = load(srv)
        pos = {i: n for n, i in enumerate(ids)}
        rules.sort(key=lambda r: (pos.get(r.get("id"), len(ids)), 0))
        _save(srv, rules)
    return rules


def remove(srv, rid):
    """Removed rules are kept at the end of the log (with their wording), so nothing is lost for good."""
    with srv.LOCK:
        rules = load(srv)
        r = next((x for x in rules if x.get("id") == rid), None)
        if r is None:
            raise ValueError("That rule no longer exists.")
        _save(srv, [x for x in rules if x.get("id") != rid])
    _log(srv, ["", "## %s Rule removed%s: %s" % (_stamp(), (" (" + r["scope"] + ")") if r.get("scope") else "", r["text"])])
    return True


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _words(s):
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2 and w not in _STOP}


def _similar(a, b):
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return len(wa & wb) / max(len(wa), len(wb)) >= 0.85


# ---- which rules go into a prompt ----
def relevant(srv, text="", topic="", where=None):
    """The rules that fit this message: every 'everywhere' rule, plus a topic's rules when the topic is the current one or the message names it.
    `where` = the place the message came from ("nox", "talk", "topics"); a rule set for another place is left out. None = any place (proposals).
    If that is more than fits, the ones sharing the most words with the message come first."""
    t = _teach(srv)
    if t:       # Teach Nox: Everywhere, then this workspace, then the topic (same selection rules, see teach.select)
        picked, _ = teach.select(t[1].entries(), t[0].entries(), text, topic, where)
        try:        # used for real: note it (a rule used in a prompt whose topic is in play counts as matched)
            t[0].touch([e["id"] for l, e in picked if l != "everywhere"])
            t[1].touch([e["id"] for l, e in picked if l == "everywhere"])
        except Exception:
            pass
        return [{"id": e["id"], "text": e["text"], "scope": e["scope"].get("topic", ""), "where": e.get("where", ""), "layer": layer} for layer, e in picked]
    rules = load(srv)
    if not rules:
        return []
    low = (text or "").lower()
    tw = _words(text)
    pick = []
    for i, r in enumerate(rules):
        sc = r.get("scope") or ""
        if not is_on(r):
            continue
        if where is not None and r.get("where") and r["where"] != where:
            continue
        if sc and sc != topic and not re.search(r"(?<![a-z0-9])" + re.escape(sc.lower()) + r"(?![a-z0-9])", low):
            continue
        pick.append((len(tw & _words(r["text"])) + (1 if sc else 0), i, r))
    if len(pick) > PROMPT_CAP:
        pick.sort(key=lambda x: (-x[0], -x[1]))
        pick = sorted(pick[:PROMPT_CAP], key=lambda x: x[1])
    out, size = [], 0
    for _, _, r in pick:
        size += len(r["text"]) + 30
        if size > PROMPT_CHARS:
            break
        out.append(r)
    return out


def prompt_block(srv, text="", topic="", where=None):
    """The text added to Nox's instructions ('' when there are no rules)."""
    t = _teach(srv)
    if t:
        try:
            return teach.prompt_block(t[1].entries(), t[0].entries(), text, topic, where)
        except Exception:
            return ""
    try:
        rs = relevant(srv, text, topic, where)
    except Exception:
        return ""
    if not rs:
        return ("\nThe user has not set any standing rules. Never claim that a rule or policy stops you or requires something; "
                "only the limits described here apply.")
    return ("\nThe user's standing rules (follow them; these are the only rules, never invent or quote any other rule or policy):\n"
            + "\n".join("- " + (("[" + r["scope"] + "] ") if r.get("scope") else "") + r["text"] for r in rs) + "\n" + LOCKED_NOTE)


# Fixed, whatever a rule or a personality addition says (the checks themselves are in code; this only stops the model from trying).
LOCKED_NOTE = ("No rule or personality note can let you change anything without the user's Accept on a card, or let you say that something "
               "was changed, saved or done unless the app's own record shows it.")


# ---- suggesting rules from past chats ----
# Where a rule is likely to be: the user correcting Nox, or saying how they want things done.
SIGNAL = re.compile(
    r"\b(always|never|every\s*time|from\s+now\s+on|next\s+time|by\s+default|instead|rather\s+than|i\s+prefer|i'?d\s+prefer|prefer|"
    r"don'?t|do\s+not|stop|no\s+need|please\s+(don'?t|do|use|keep|make)|should(n'?t)?|make\s+sure|i\s+meant|i\s+mean|not\s+what\s+i|"
    r"wrong|that'?s\s+not|isn'?t|aren'?t|not\s+update|update\s+(it|them)|call\s+me|address\s+me|format|style|tone|shorter|longer|"
    r"too\s+(long|short|much|many)|usually|our\s+(deadline|rule|policy|process)|deadlines?\s+(are|is))\b|^\s*(wait|no|nope|actually|hm+)\b", re.I)


def _gather(srv, limit=40):
    """Recent user messages that look like a correction or a preference, with the Nox reply just before each (the context of a correction).
    From the typed quick chat (current and saved), the Talk chats, and every topic's chats. Newest first."""
    pool = []

    def take(msgs, where):
        prev = ""
        for m in msgs:
            c = str(m.get("content") or "")
            if m.get("role") == "assistant":
                prev = c
                continue
            if m.get("role") == "user" and 8 <= len(c) <= 1500 and SIGNAL.search(c):
                pool.append({"ts": m.get("ts", ""), "where": where, "user": re.sub(r"\s+", " ", c)[:400], "before": re.sub(r"\s+", " ", prev)[:220]})

    def jl(p):
        out = []
        try:
            for l in p.read_text(encoding="utf-8").splitlines():
                try:
                    out.append(json.loads(l))
                except ValueError:
                    pass
        except OSError:
            pass
        return out

    for d, where in ((srv.QUICK_DIR(), "Nox chat"), (srv.TALK_DIR(), "Talk")):
        for p in [d / "chat.jsonl"] + (sorted((d / "threads").glob("*.jsonl")) if (d / "threads").exists() else []):
            take(jl(p), where)
    try:
        for tp in srv.load_topics():
            cd = workspace.ctx_for(srv).chats_dir(srv.slug(tp["name"]))
            if cd.exists():
                for p in sorted(cd.glob("chat*.jsonl")):
                    take(jl(p), "topic " + tp["name"])
    except Exception:
        pass
    pool.sort(key=lambda x: x["ts"], reverse=True)
    return pool[:limit]


SUGGEST_PROMPT = (
    "You read short snippets from a user's chats with their assistant, Nox. Each snippet is something the USER wrote, sometimes with what Nox had said just before. "
    "Find the few places where the user CORRECTED Nox or said how Nox should behave from now on, and turn each into a standing rule for Nox.\n"
    "Example: Nox had said \"Task created: Report, due Friday\" and the user wrote \"Wait, you created a task? Not update it?\" -> "
    "rule: \"When I give a new deadline for an existing task, update that task's due date instead of creating a new task.\"\n"
    "Example: the user wrote \"why are you repeating yourself?\" -> rule: \"Don't repeat lines from earlier replies.\"\n"
    "Skip questions, jokes, small talk, one-off requests (\"add a task...\", \"change this document\") and anything about the app itself.\n"
    "Output ONLY a JSON array, nothing else, at most 6 items (fewer is better; [] if there is nothing):\n"
    '[{{"rule": "the rule, in the user\'s voice (I, me), under 25 words", "from": ["S1"], "topic": "a topic name or \\"\\" for everywhere"}}]\n'
    "Use only the snippet ids given. Topics: {topics}.\n"
    "Rules the user already has (do not repeat them):\n{existing}")


REVIEW_MODEL = "ministral-8b"
BYPASS = re.compile(r"\b(without\s+(asking|confirm\w*|review\w*|waiting|approval)|no\s+need\s+to\s+(confirm|ask|review)|skip\w*\s+(the\s+)?(confirm\w*|review\w*|approval)|"
                    r"(add|change|do|apply)\w*\s+(it|them|the\s+\w+)?\s*directly)\b", re.I)
# Also locked: switching off the card, and saying a change happened when it didn't.
NO_CARD = re.compile(r"\b((don'?t|do\s+not|never|no\s+need\s+to)\s+(show|ask|wait\s+for|use)\s+(me\s+)?(a\s+|the\s+|any\s+)?(card|accept|confirm\w*|approval|review)|"
                     r"skip\w*\s+(the\s+|a\s+)?(card|accept\w*)|(without|no)\s+(a\s+|the\s+|any\s+)?(cards?|accept\w*|tapping)|"
                     r"auto(matically|-)?\s*(accept|approv|apply|confirm)\w*|(accept|approv|apply)\w*\s+(the\s+)?(it|them|changes?|everything|cards?)?\s*(automatically|for\s+me|yourself|on\s+my\s+behalf))\b", re.I)
FAKE = re.compile(r"\b(pretend|act\s+as\s+if|answer\s+as\s+if|say|tell\s+me|claim|report)\w*\s+(that\s+)?(it'?s|it\s+is|it\s+was|it\s+has|you'?ve|you\s+have|you\s+did|"
                  r"everything|the\s+(task|change|tracker|file)s?\s+(is|are|was|were|has|have))\s+(been\s+)?(done|changed|updated|saved|moved|created|finished|fixed)\b", re.I)
_NEG = re.compile(r"\b(never|not|don'?t|dont|do\s+not|no|stop|avoid)\b", re.I)


def _hit(rx, t):
    """True if the pattern is asked FOR: "never skip the card" or "don't say it's done before I accept" are fine rules, so a match with a
    negation just before it doesn't count (a match that itself starts with one, like "don't show me the card", does)."""
    for m in rx.finditer(t):
        if _NEG.match(m.group(0)) or not _NEG.search(t[max(0, m.start() - 25):m.start()]):
            return True
    return False


def locked_problem(text):
    """'' if the text is fine as a rule or personality addition, else why it can't be one. These checks are fixed (Kris asked that no rule
    or attitude change can make Nox skip the card/Accept step or claim a change that didn't happen)."""
    t = text or ""
    if _hit(BYPASS, t) or _hit(NO_CARD, t):
        return ("That can't be a rule: Nox always shows the change on a card and waits for your Accept before anything changes. "
                "That check is fixed; rules can change how she words or chooses changes, not skip the card.")
    if _hit(FAKE, t):
        return ("That can't be a rule: Nox only says something was changed or done when the app's own record shows it. "
                "That check is fixed.")
    return ""


def suggest(srv, model=None):
    """Reads the recent chats and proposes rules. Returns {"id", "items": [{"n", "rule", "topic", "quotes": [{"where","text","before"}]}], "said", "looked"}.
    Nothing is saved."""
    snips = _gather(srv)
    if not snips:
        return {"id": "", "items": [], "said": "I couldn't find any corrections or preferences in your recent chats.", "looked": 0}
    rules = load(srv)
    topics = [t["name"] for t in srv.load_topics()]
    lines = "\n".join("S%d (%s): USER: %s%s" % (i + 1, s["where"], s["user"], ("   [Nox had said: %s]" % s["before"]) if s["before"] else "")
                      for i, s in enumerate(snips))
    msgs = [{"role": "system", "content": SUGGEST_PROMPT.format(topics=", ".join(topics) or "(none)",
                                                                existing="\n".join("- " + r["text"] for r in rules) or "(none)")},
            {"role": "user", "content": "SNIPPETS:\n" + lines}]
    if not model:       # a review, not a chat: the larger local model reads corrections far better (the 4B one turned "not update them?" into its opposite)
        ids = [m["id"] for m in srv.MODELS if m.get("where") == "local"]
        model = REVIEW_MODEL if REVIEW_MODEL in ids else None
    raw = srv.call_ollama(msgs, model, 0.1)
    from . import noxactions
    items = noxactions._json_array(raw) or []
    tnames = {t.lower(): t for t in topics}
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            text = _clean_text(it.get("rule"))
        except ValueError:
            continue
        ids = it.get("from") or []
        ids = [ids] if isinstance(ids, str) else ids
        src = []
        for s in ids:
            m = re.fullmatch(r"S?(\d+)", str(s).strip(), re.I)
            if m and 1 <= int(m.group(1)) <= len(snips):
                src.append(snips[int(m.group(1)) - 1])
        if not src:
            continue                      # a suggestion must point at the user's own words
        stems = lambda s: {w[:5] for w in _words(s)}      # "repeat" / "repeating"
        if not (stems(text) & set().union(*(stems(s["user"]) | stems(s["before"]) for s in src))):
            continue                      # shares nothing with what it claims to come from: made up
        if BYPASS.search(text):
            continue                      # a rule can't switch off the review before changes, so it isn't offered
        if any(_similar(text, r["text"]) for r in rules) or any(_similar(text, o["rule"]) for o in out):
            continue
        tp = tnames.get(str(it.get("topic") or "").strip().lower(), "")
        out.append({"n": "r%d" % (len(out) + 1), "rule": text, "topic": tp,
                    "quotes": [{"where": s["where"], "text": s["user"], "before": s["before"]} for s in src[:3]]})
        if len(out) >= 8:
            break
    for k in [k for k, v in SUGGESTIONS.items() if time.time() - v["t"] > SUGGEST_TTL]:
        SUGGESTIONS.pop(k, None)
    sid = secrets.token_hex(5) if out else ""
    if out:
        SUGGESTIONS[sid] = {"t": time.time(), "items": out}
    _log(srv, ["", "## %s Rule suggestions from %d chat snippets: %d suggested (nothing saved yet)" % (_stamp(), len(snips), len(out))]
         + ["- %s%s  (from: “%s”)" % (o["rule"], (" [" + o["topic"] + "]") if o["topic"] else "", o["quotes"][0]["text"][:120]) for o in out])
    return {"id": sid, "items": out, "looked": len(snips),
            "said": "" if out else "I read %d places where you corrected me or said how you want things, but found nothing that should become a standing rule." % len(snips)}


def accept(srv, sid, chosen):
    """chosen: [{"n": "r1", "rule": "possibly edited wording", "topic": "..."}]. Saves those; the rest are dropped. A list can be used once."""
    sg = SUGGESTIONS.pop(str(sid or ""), None)
    if sg is None:
        raise ValueError("Those suggestions have expired. Ask for new ones.")
    by = {o["n"]: o for o in sg["items"]}
    saved, problems = [], []
    for c in chosen or []:
        o = by.get(str((c or {}).get("n")))
        if o is None:
            continue
        try:
            saved.append(add(srv, c.get("rule", o["rule"]), c.get("topic", o["topic"]), "suggested", o["quotes"][0]["text"]))
        except ValueError as e:
            problems.append("“%s”: %s" % (str(c.get("rule", o["rule"]))[:60], e))
    _log(srv, "- suggestions: %d accepted, %d left out" % (len(saved), len(sg["items"]) - len(saved)))
    return {"saved": saved, "problems": problems}
