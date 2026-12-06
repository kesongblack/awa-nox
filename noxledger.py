"""What really happened to Nox's change cards, kept where the chat model can see it.

Why this exists (Kris, 2026-12-03): Nox told him "Only the Ozamiz CPS memo deadline is updated to Monday" and then showed a list of
"updated" deadlines, although the card had been DECLINED and nothing had changed. The chat model never saw the card or its outcome,
so it improvised. Now:
- every card writes one line into the chat history it came from (typed Nox chat or Talk): proposed / declined / done, built from the
  plan and from the saved tracker (never from the model);
- after Accept each changed task is read back from the saved tracker, and the confirmation says what it now holds;
- a reply that claims a change which no "done" line backs is replaced (guard), and so is "I can't change the tracker";
- a follow-up to a card ("only the memo", "show the card again") goes back to the card, not to the chat model;
- a time of day the user asked for is called out, because the Tracker stores dates only;
- when the user names specific tasks, a card only changes those tasks.
"""
import datetime as dt
import json
import re
import time

MARK = "(Tracker card)"              # every ledger line starts with this, so the model, the app and the guard can find them

# ---- writing to the chat history ----

def _dir(srv, src):
    return srv.TALK_DIR() if src == "talk" else srv.QUICK_DIR()


def note(srv, src, text):
    """Appends one ledger line (as Nox's message) to the chat history of `src` ("quick" or "talk"). Never raises."""
    try:
        d = _dir(srv, src)
        d.mkdir(parents=True, exist_ok=True)
        with (d / "chat.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"role": "assistant", "content": MARK + " " + text, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "card": True},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def _day(d):
    try:
        x = dt.date.fromisoformat(str(d))
    except ValueError:
        return str(d) or "no date"
    return "%s (%s)" % (x.isoformat(), x.strftime("%A"))


def _row(a):
    return "%s → %s" % (a.get("before", ""), a.get("after", ""))


def proposed_text(actions, notes=()):
    rows = "; ".join(_row(a) for a in actions[:8]) + (" (+%d more)" % (len(actions) - 8) if len(actions) > 8 else "")
    return "Proposed, waiting for your Accept; nothing has changed yet: " + rows + "".join(" " + n for n in notes)


def user_note(srv, src, text):
    """The user's typed yes/no that answered a card (the app sent it with Accept/Decline instead of as a chat message)."""
    try:
        d = _dir(srv, src)
        d.mkdir(parents=True, exist_ok=True)
        with (d / "chat.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"role": "user", "content": str(text)[:200], "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ---- reading it back ----

def last_card(history, within=8):
    """("proposed"|"declined"|"done"|"partly"|"none", line) for the newest ledger line among the last `within` messages."""
    for m in list(history)[-within:][::-1]:
        c = m.get("content", "") if isinstance(m, dict) else ""
        if m.get("role") == "assistant" and m.get("card") and c.startswith(MARK):     # (only lines the app wrote: the model once faked one)
            body = c[len(MARK):].strip()
            state = ("proposed" if body.startswith("Proposed") else "declined" if body.startswith("Declined") else
                     "done" if body.startswith("Done") else "partly" if body.startswith("Partly") else "none")
            return state, c
    return None, ""


def request_before_card(history):
    """The user's message that led to the newest card (for a follow-up that gives no date of its own)."""
    h = list(history)
    for i in range(len(h) - 1, -1, -1):
        if h[i].get("role") == "assistant" and h[i].get("card") and h[i].get("content", "").startswith(MARK) and not h[i]["content"].startswith(MARK + " Done"):
            for j in range(i - 1, -1, -1):
                if h[j].get("role") == "user":
                    return h[j].get("content", "")
            return ""
    return ""


# ---- follow-ups that belong to the card ----
FOLLOW = re.compile(
    r"\b(only|just|instead|remain|remains|stay|stays|keep|unchanged|leave|except|not\s+the|exclude|rather|correction)\b"
    r"|\b(show|bring|give|put|send|display|pop)\b[^.?!\n]{0,40}\b(again|card|prompt|list|changes?|accept)\b"
    r"|\b(redo|retry|try\s+again|one\s+more\s+time|again)\b"
    r"|\b(accept|approve|confirm)\b[^.?!\n]{0,30}\b(it|them|changes?|card|this|that)\b"
    # corrections of where something is: "No, it's not in the Regional IT Center. It should still be under PDMS" (3 Dec, went to plain chat)
    r"|\bnot\s+(in|under|on)\b|\bshould\s+(still\s+)?(be|stay)\b|\b(it'?s|it\s+is|its)\s+(still\s+)?(in|under|on)\b|\bwrong\s+(topic|group|task|place|one)\b|\bstill\s+under\b", re.I)
SMALLTALK = re.compile(r"^\W*(thanks|thank\s+you|ty|ok(ay)?|cool|nice|great|lol|haha|good|perfect|got\s+it|alright)\W*$", re.I)


def is_followup(text, history):
    """A message that corrects or asks for the card Nox just proposed (still waiting, or declined), e.g. "I only need the Ozamiz CPS memo"
    or "show the prompt again so I can accept". Done cards don't count: a new change after a finished one is an ordinary request."""
    t = (text or "").strip()
    if not t or SMALLTALK.match(t):
        return False
    state, _ = last_card(history)
    return state in ("proposed", "declined", "none") and bool(FOLLOW.search(t))


# ---- time of day: the Tracker stores dates only ----
TIMES = [re.compile(p, re.I) for p in (
    r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:a\.?\s?m\.?|p\.?\s?m\.?)(?![a-z])",              # 8 pm, 5:00 PM, 11.59 p.m.
    r"\b\d{1,2}:\d{2}\b",                                                          # 17:00
    r"\b(?:midnight|noon|midday)\b",
    r"\b(?:tonight|today|tomorrow|morning|evening|afternoon)\s+(?:at|@)\s*\d{1,2}\b",  # tonight at 8
    r"(?:\bat|@)\s*\d{1,2}\s*o'?clock\b")]


def stated_time(text):
    """The time of day the user asked for, as they wrote it ("8 pm", "5:00 PM", "11.59 p.m.", "midnight", "tonight at 8"), or ""."""
    for rx in TIMES:
        m = rx.search(text or "")
        if m:
            return re.sub(r"\s+", " ", m.group(0)).strip(" @")
    return ""


def time_note(text, actions):
    """A plain warning when a due date is being set and the user also gave a time of day, which the Tracker cannot store."""
    tm = stated_time(text)
    if not tm or not any(a.get("kind") in ("update_task", "add_task") and ("due" in (a.get("changes") or {}) or (a.get("task") or {}).get("due"))
                         for a in actions):
        return ""
    return "The Tracker keeps dates only, so the time (%s) won't be saved; put it in the task's notes if you need it." % tm


# ---- keep a change to the tasks the user named ----
GROUP = re.compile(r"\b(all|them|those|these|both|every|each|everything|overdues?|tasks|deadlines|due\s+dates|the\s+rest|others)\b", re.I)
KEEP = re.compile(r"\b(remain|remains|stay|stays|keep|unchanged|leave|as\s+is|not|don'?t|doesn'?t|shall\s+remain|except)\b", re.I)
_STOP = set("the a an of for to and with from on in at by task tasks create make finalize final update prepare do new my our your this that is "
            "be get set if needed".split())


def _words(s):
    ws = [w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z0-9]+", (s or "").lower())]     # invoices = invoice
    return set(w for w in ws if len(w) >= 3 and w not in _STOP)


def strip_names(text, names):
    """The text without topic and group names (and a topic's short name in brackets, e.g. PDMS): "It should still be under PDMS" names the
    topic, not the task "Action Taken Report: Prepare PDMS Testing..." (3 Dec)."""
    t = text or ""
    parts = set()
    for n in names or ():
        n = (n or "").strip()
        if n:
            parts.add(n)
            parts.update(m.strip() for m in re.findall(r"\(([^()]{2,20})\)", n))
    for p in sorted(parts, key=len, reverse=True):
        t = re.sub(r"(?<![\w-])" + re.escape(p) + r"(?![\w-])", " ", t, flags=re.I)
    return t


def named_tasks(text, tasks, skip=()):
    """{task id: "change"|"keep"} for the tasks the text names by a distinctive title word (one used by at most two titles).
    A task named only in a clause that says to keep/leave it ("the presentation shall remain") is "keep". `skip` = topic and group names
    to ignore."""
    text = strip_names(text, skip) if skip else text
    count = {}
    for t in tasks:
        for w in _words(t["title"]):
            count[w] = count.get(w, 0) + 1
    clauses = [c for c in re.split(r"[.;!?\n]+|,\s*|\bbut\b|\bwhile\b|\bwhereas\b", text or "", flags=re.I) if c.strip()]
    out = {}
    for t in tasks:
        key = [w for w in _words(t["title"]) if count.get(w, 0) <= 2]
        hits = [c for c in clauses if set(key) & _words(c)]
        if not hits:
            continue
        out[t["id"]] = "change" if any(not KEEP.search(c) for c in hits) else "keep"
    return out


def only_named(text, tasks, skip=()):
    """The id of the one task the text names for a change (and no group words), else ""."""
    if GROUP.search(text or ""):
        return ""
    ch = [i for i, v in named_tasks(text, tasks, skip).items() if v == "change"]
    return ch[0] if len(ch) == 1 else ""


def scope(text, actions, tasks, skip=()):
    """Drops task changes for tasks the user did not name, when the user named specific tasks and did not speak of a group
    ("all", "them", "the overdue tasks"...). -> (kept actions, notes about what was left out)."""
    named = named_tasks(text, tasks, skip)
    change = {i for i, v in named.items() if v == "change"}
    keep = {i for i, v in named.items() if v == "keep"}
    group = bool(GROUP.search(text or ""))
    if not keep and (not change or group):
        return actions, []
    titles = {t["id"]: t["title"] for t in tasks}
    kept, left = [], []
    for a in actions:
        tid = a.get("tid")
        if a.get("kind") in ("update_task", "done_task") and tid:
            if tid in keep or (change and not group and tid not in change):
                left.append("Left out “%s”: %s" % (titles.get(tid, tid), "you said to keep it as it is." if tid in keep
                                                                                 else "your message only named %s." % ", ".join("“%s”" % titles[i] for i in change if i in titles)))
                continue
        kept.append(a)
    return kept, left


# ---- after Accept: read the saved tracker back ----

def verify(srv, a):
    """Reads the task back from the SAVED tracker and says what it now holds. -> (ok, text). Only for rows that change task fields."""
    if a.get("kind") not in ("update_task", "done_task", "archive_task", "unarchive_task") or not a.get("tid"):
        return None, ""
    try:
        t = next((x for tp in srv.load_topics() for x in tp["tasks"] if x["id"] == a["tid"]), None)
    except Exception:
        return None, ""
    if t is None:
        return False, "I can't find the task in the Tracker any more."
    bad = [k for k, v in (a.get("changes") or {}).items() if str(t.get(k, "") or "") != str(v or "")]
    if bad:
        return False, "The Tracker still shows %s for “%s”, so it did NOT change." % (", ".join("%s %s" % (k, t.get(k) or "(empty)") for k in bad), t["title"])
    bits = []
    for k, v in (a.get("changes") or {}).items():
        if k == "due":
            bits.append(("due " + _day(v)) if v else "no due date")
        elif k == "archived":
            bits.append("archived" if v else "visible again")
        elif k == "status":
            bits.append("status " + v)
        else:
            bits.append("%s %s" % (k, v or "(empty)"))
    return True, "“%s” now has %s." % (t["title"], ", ".join(bits))


def done_text(results, actions, extra=""):
    """The ledger line after Accept, from the real results."""
    by = {a["id"]: a for a in actions}
    ok = [r for r in results if r.get("ok")]
    bad = [r for r in results if r.get("ok") is False]
    head = "Done" if ok and not bad else "Partly done" if ok else "Nothing changed"
    lines = [r.get("text", "") for r in ok] + ["NOT done: %s (%s)" % (by.get(r["id"], {}).get("after", ""), r.get("text", "")) for r in bad]
    return ("%s (you accepted; read back from the Tracker): " % head) + " ".join(lines) + ((" " + extra) if extra else "")


def for_model(history):
    """The chat history as the model sees it. A card line is the APP's record, so it goes in as a system note, not as Nox's own words:
    given as her words, the model copied the format and wrote "(Tracker card) Done ... Verified" for a change that never happened (3 Dec)."""
    out = []
    for m in history:
        c = m.get("content", "")
        if m.get("role") == "assistant" and m.get("card") and c.startswith(MARK):
            out.append({"role": "system", "content": "App record of a change card (written by the app, never by you; do not imitate it): " + c[len(MARK):].strip()})
        elif m.get("role") == "assistant" and "tracker card" in c.lower():
            out.append({"role": "assistant", "content": "(This earlier reply of mine was wrong and was withdrawn: only the app writes card records.)"})
        else:
            out.append({"role": m["role"], "content": c})
    return out


# ---- the chat model's reply ----
_CLAIM = re.compile(
    r"(?im)^\W*(sub-?)?tasks?\s+(created|updated|added|archived|moved|renamed|rescheduled|completed|deleted)\b"
    r"|^\W*done\s*[.!:]|\b(is|are)\s+now\s+(under|in\s+the|part\s+of|listed\s+under|grouped)\b"     # "Done. The task is now under the Features group."
    r"|^\W*(done[:!.]\s*)?(moved|updated|changed|archived|renamed|added|created|restored|brought\s+back|rescheduled)\s+[“\"']"    # "Moved “X” to the Features group."
    r"|\bI(?:'ve|’ve| have| just)\s+(created|added|updated|moved|renamed|archived|marked|changed|rescheduled|deleted|trashed|revised|extended|adjusted|set|restored|revived)\s+(the\s+|a\s+|your\s+|those\s+|them|it|all\b|\d)"
    r"|\b(deadlines?|due(\s+dates?)?|it|they|task)\s+(is|are|has\s+been|have\s+been|was|were)\s+(now\s+)?(updated|moved|changed|adjusted|rescheduled|extended|set|revised|shifted|pushed)\b"
    r"|\b(deadline|due(\s+date)?)\s+(updated|moved|changed|adjusted|set|extended)\s+to\b"
    r"|\b(is|are)\s+now\s+(set|due|scheduled|moved)\s+(for|to|on)\b"
    r"|\bhas\s+been\s+(updated|moved|changed|adjusted|rescheduled|extended|created|added|archived|restored)\b")
_DENY = re.compile(r"\bI\s+(can(?:no|'|’)?t|cannot|am\s+not\s+able\s+to|am\s+unable\s+to|don'?t\s+have\s+access\s+to)\s+"
                   r"(show|modify|change|edit|update|create|add|access|touch|prompt)\b[^.\n]{0,60}\b(tracker|tasks?|changes?|deadlines?|accept)", re.I)
NO_CLAIM = ("Nothing has changed in the Tracker{why}. I only change it through a card you accept: tell me exactly what to change "
            "(for example “move the Ozamiz CPS memo to Monday”) and I'll put the card up again.")


def guard(reply, history=()):
    """Replaces a reply that claims a change no "done" line backs, or that says Nox can't change the tracker. The replacement is built
    from the ledger, so it is true."""
    r = reply or ""
    low = r.lower()       # the model writing a card record itself is always false (it copied "(Tracker card) Done ... read back from the Tracker")
    fake = "tracker card" in low or "read back from the tracker" in low or "(you accepted" in low or "app record" in low
    if not (fake or _CLAIM.search(r) or _DENY.search(r)):
        return reply
    state, line = last_card(history, within=6)
    if state == "proposed" and fake or state == "proposed" and _CLAIM.search(r):
        return "Nothing has changed yet: the card is waiting. Tap Accept on it to make the change (saying yes or go here doesn't run it)."
    if state in ("done", "partly") and not _DENY.search(r):
        return "Here's what the last card really changed: " + line[len(MARK):].split(":", 1)[-1].strip()
    why = {"declined": ": you declined the last card", "proposed": ": the last card is still waiting for your Accept"}.get(state, "")
    return NO_CLAIM.format(why=why)
