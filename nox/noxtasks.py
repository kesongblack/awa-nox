"""AWA: Nox proposes tracker tasks from a conversation. Nothing is added by Nox herself: this only produces PROPOSALS, which the app shows
as a card and which are added only after you confirm (the app then uses the ordinary task endpoint, with all its checks).
The local model is asked for a JSON list; the result is checked and tidied here, so a sloppy answer can never add a strange task."""
import datetime as dt
import json, re

from . import files
from . import noxactions
from . import routing

INTENT = re.compile(
    r"\b(add|create|make|put|set\s*up|log|track|save|note|schedule)\b[^.?!\n]{0,50}\b(task|tasks|to-?do|to-?dos|reminder|reminders|tracker)\b"
    r"|\bremind\s+me\s+(to|about)\b|\b(add|put)\b[^.?!\n]{0,40}\b(to|in|on|into)\s+(my\s+|the\s+)?(tracker|list|to-?do)\b|\bnew\s+task\b", re.I)
AFFIRM = re.compile(r"^\W*(yes|yeah|yep|yup|sure|ok|okay|please do|please|go ahead|do it|add it|add them|confirm|that works|sounds good|alright)\b", re.I)
MENTIONS_TASK = re.compile(r"\b(task|tasks|tracker|to-?do|remind)\b", re.I)
MAX_TASKS = 5

PROMPT = ("You turn a conversation into tracker tasks. Today is {today} ({weekday}). The topics available are: {topics}.\n"
          "Read the LAST request (and the messages before it for context). Output ONLY a JSON array, nothing else, of the tasks the user wants added. "
          "Each item: {{\"title\": short task title, \"topic\": one of the topics above (the best fit, or \"{default}\" if unsure), "
          "\"due\": \"YYYY-MM-DD\" only if a date or day was stated (turn \\\"Friday\\\" or \\\"next week\\\" into a date; a weekday name means the NEXT such day), otherwise \"\", "
          "\"priority\": \"high\", \"medium\" or \"low\" only if stated, otherwise \"\", \"notes\": one short line of useful context or \"\"}}. "
          "Use only what the user said. Do not invent tasks, dates or names. If the user is not asking for a task to be added, output [].")


def wants_task(text, history=(), custom=True):
    """Does this message ask for a task to be created (or agree to Nox's offer to)? `history` is [{"role","content"}] before it.
    `custom`: the user's own phrases (routing.py) are applied first; the test box turns it off to show the built-in answer."""
    t = (text or "").strip()
    if not t:
        return False
    if noxactions.about_me(t):      # "wait, you created a task? not update them?" asks about what Nox did
        return False
    if custom:
        r = routing.decide("task", t)[0]
        if r is not None:
            return r
    if INTENT.search(t):
        return True
    last = next((m["content"] for m in reversed(list(history)) if m.get("role") == "assistant"), "")
    return bool(AFFIRM.match(t) and MENTIONS_TASK.search(last or ""))


_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def _month_day(t, today):
    """"December 5", "Dec 5th", "5 December", "5th of dec" -> the next such date (this year, or next if it has passed)."""
    names = "|".join(m for m in _MONTHS) + "|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec"
    m = re.search(r"\b(" + names + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m:
        mon, day = m.group(1), int(m.group(2))
    else:
        m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + names + r")\b", t)
        if not m:
            return ""
        day, mon = int(m.group(1)), m.group(2)
    idx = next((i for i, n in enumerate(_MONTHS) if n.startswith(mon[:3])), None)
    if idx is None:
        return ""
    for yr in (today.year, today.year + 1):
        try:
            d = dt.date(yr, idx + 1, day)
        except ValueError:
            return ""
        if d >= today:
            return d.isoformat()
    return ""


_DATE_WORDS = re.compile(r"\b(\d{1,2}/\d{1,2}|\d{1,2}(st|nd|rd|th)|" + "|".join(_MONTHS) + r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec|deadline|due|by the|end of (the )?month)\b", re.I)


def stated_due(text, today):
    """The date the USER stated, worked out in code (the small model is unreliable with calendars). "" if no date was stated.
    A weekday name means the next such day (never today); "next <weekday>" is the same."""
    t = " " + (text or "").lower() + " "
    m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", t)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    if re.search(r"\b(today|tonight|end of (the )?day|eod)\b", t):
        return today.isoformat()
    if re.search(r"\btomorrow\b", t):
        return (today + dt.timedelta(days=1)).isoformat()
    m = re.search(r"\bin\s+(\d{1,2})\s+days?\b", t)
    if m:
        return (today + dt.timedelta(days=int(m.group(1)))).isoformat()
    md = _month_day(t, today)
    if md:
        return md
    for i, d in enumerate(_DAYS):
        if re.search(r"\b" + d + r"\b", t):
            ahead = (i - today.weekday()) % 7 or 7
            return (today + dt.timedelta(days=ahead)).isoformat()
    if re.search(r"\bnext\s+week\b", t):
        return (today + dt.timedelta(days=7 - today.weekday())).isoformat()       # the coming Monday
    if re.search(r"\b(end of (the )?week)\b", t):
        return (today + dt.timedelta(days=(4 - today.weekday()) % 7)).isoformat()  # this Friday
    return ""


def date_mentions(text):
    """How many separate day/date words the user wrote (so a single one can safely be applied to every task)."""
    t = (text or "").lower()
    n = len(re.findall(r"\b(today|tonight|tomorrow|" + "|".join(_DAYS) + r")\b", t))
    n += len(re.findall(r"\b\d{4}-\d\d-\d\d\b|\b\d{1,2}/\d{1,2}\b", t))
    n += len(re.findall(r"\b(" + "|".join(_MONTHS) + r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?\s+\d{1,2}\b|\b\d{1,2}(st|nd|rd|th)?\s+(of\s+)?(" + "|".join(_MONTHS) + r")\b", t))
    return n


def stated_priority(text):
    t = (text or "").lower()
    if re.search(r"\b(high priority|urgent|urgently|asap|important|critical)\b", t):
        return "high"
    if re.search(r"\blow priority\b|\bwhenever\b|\bno rush\b", t):
        return "low"
    if re.search(r"\bmedium priority\b", t):
        return "medium"
    return ""


def _json_array(text):
    a, b = text.find("["), text.rfind("]")
    if a < 0 or b <= a:
        return None
    try:
        v = json.loads(text[a:b + 1])
        return v if isinstance(v, list) else None
    except ValueError:
        return None


def _fallback(text):
    """If the model's answer cannot be read: a task from the words after 'task', 'reminder' or 'remind me to'."""
    m = re.search(r"remind\s+me\s+(?:to|about)\s+(.+)", text, re.I) or re.search(r"\b(?:task|to-?do|reminder)\b\s*(?::|to|for|called|named)?\s*(.+)", text, re.I)
    if not m:
        return []
    title = re.split(r"\s+(?:in|to|on|into)\s+(?:my\s+|the\s+)?(?:tracker|list)\b", m.group(1).strip(" .\"'"), flags=re.I)[0].strip(" .\"'")
    return [{"title": title[:120], "topic": "", "due": "", "priority": "", "notes": ""}] if len(title) >= 3 else []


def clean(items, topics, default_topic, existing, today):
    """Checks and tidies the model's list. `existing` is {topic: set of lowercase titles} so a task already in the tracker is not proposed twice."""
    names = {t.lower(): t for t in topics}
    out, seen = [], set()
    for it in items[:MAX_TASKS * 2]:
        if not isinstance(it, dict):
            continue
        title = re.sub(r"\s+", " ", str(it.get("title") or "")).strip(" .")[:120]
        if len(title) < 3:
            continue
        topic = names.get(str(it.get("topic") or "").strip().lower()) or (default_topic if default_topic in topics else (topics[0] if topics else ""))
        if not topic:
            continue
        key = (topic, title.lower())
        if key in seen or title.lower() in existing.get(topic, set()):
            continue
        seen.add(key)
        due = ""
        try:
            due = dt.date.fromisoformat(str(it.get("due") or "")[:10]).isoformat()
        except ValueError:
            pass
        pr = str(it.get("priority") or "").lower()
        out.append({"title": title, "topic": topic, "due": due, "priority": pr if pr in ("high", "medium", "low") else "",
                    "notes": re.sub(r"\s+", " ", str(it.get("notes") or "")).strip()[:200]})
        if len(out) >= MAX_TASKS:
            break
    return out


def propose(srv, text, history, model, default_topic="", auto=False):
    """Returns {"proposals": [...], "said": str}. `said` explains an empty result in plain words.
    auto=True: the app asks about an ordinary message with no trigger words; then a task is only looked for if the message could hold one
    (and the Settings switch is on), and an empty result is silent."""
    if not wants_task(text, history):
        if auto and auto_candidate(text) and files.load_settings().get("auto_tasks", True):
            return propose_auto(srv, text, history, model, default_topic)
        return {"proposals": [], "said": ""}
    topics = [t["name"] for t in srv.load_topics() if t["name"] not in set(srv.topics_admin._meta(srv)["archived"])]
    if not topics:
        return {"proposals": [], "said": "There is no topic yet to put a task in. Create one in the Tracker first."}
    default = default_topic if default_topic in topics else topics[0]
    today = dt.date.today()
    recent = [{"role": m["role"], "content": m["content"][:600]} for m in list(history)[-6:]]
    msgs = [{"role": "system", "content": PROMPT.format(today=today.isoformat(), weekday=today.strftime("%A"), topics=", ".join(topics), default=default)}] + recent + [
        {"role": "user", "content": noxactions._rules(srv, text).lstrip("\n") + ("\n\n" if noxactions._rules(srv, text) else "") + "LAST REQUEST: " + text}]
    raw = srv.call_ollama(msgs, model, 0.1)
    items = _json_array(raw)
    if items is None:
        items = _fallback(text)
    existing = {tp["name"]: {t["title"].lower() for t in tp["tasks"]} for tp in srv.load_topics()}
    out = clean(items, topics, default, existing, today)
    # Dates and priority are only ever what the user said: worked out here, not trusted from the model (which got "next Friday" wrong and invented priorities).
    # (With one task this is exact. With several, each has its own wording, so the model's dates are kept only if the user stated some date at all.)
    due, pr = stated_due(text, today), stated_priority(text)
    for o in out:
        if len(out) == 1:
            if not due and _DATE_WORDS.search(text or ""):
                due = o["due"]          # the user did state a date in words I can't work out; keep the (validated) one from the model
            o["due"], o["priority"] = due, pr
        elif not due:
            o["due"], o["priority"] = "", ""
        elif o["due"] and date_mentions(text) <= 1:
            o["due"] = due            # one date in the whole message: it is the user's date, not whatever the model worked out
        elif date_mentions(text) > 1:
            o["due"] = ""             # several dates and no way to tell which belongs to which task: leave it for the user to set
    return {"proposals": out, "said": "" if out else "I couldn't find a new task in that (or it is already in the tracker)."}


_T_ONE = ["Here's the task I'd add: {x}. Tap Add if it looks right.", "{x}, coming up once you tap Add.", "One task ready for you: {x}. Add it, or tap Not now.",
          "Got it: {x}. It goes in when you tap Add."]
_T_SPOKEN = ["Shall I add {x} to the tracker? Say yes or no.", "Want me to add {x}? Just say yes or no.", "I can add {x}. Yes or no?"]
_T_MANY = ["I found {n} tasks: {x}. Pick the ones to add on the card {where}.", "{n} tasks lined up: {x}. Nothing goes in until you tap Add."]


def intro(result, recent=None, spoken=False, rnd=None):
    """Nox's reply line for an explicit "add a task" request, built from the proposals themselves (so it can never say she can't add tasks,
    nor claim one was added)."""
    import random
    rnd = rnd or random
    props = (result or {}).get("proposals") or []
    if not props:
        return (result or {}).get("said") or "I couldn't find a new task in that."
    def one(p):
        return "“%s” in %s%s" % (p["title"], p["topic"], (", due " + noxactions._when(p["due"])) if p.get("due") else "")
    where = "on the screen" if spoken else "below"
    if spoken:      # in Talk a spoken yes adds them (the Add card is on the screen too)
        x = one(props[0]) if len(props) == 1 else "%s and %d more" % (one(props[0]), len(props) - 1)
        line = noxactions._pick(_T_SPOKEN, recent, rnd).format(x=x)
        return line[0].upper() + line[1:]
    if len(props) == 1:
        opts, x = _T_ONE, one(props[0])
    else:
        opts, x = _T_MANY, ", ".join(one(p) for p in props[:2]) + (" and %d more" % (len(props) - 2) if len(props) > 2 else "")
    line = noxactions._pick(opts, recent, rnd).format(x=x, n=len(props), where=where)
    return line[0].upper() + line[1:]


# ---- noticing a task in ordinary chat (no trigger words) ----
SKIP_START = re.compile(r"^\W*(how|what|which|why|when|where|who|whose|is|are|was|were|do|does|did|can|could|would|should|will|hello|hi|hey|thanks|thank you|ok|okay|yes|no|nope|sure)\b", re.I)
COMMIT = re.compile(r"\b(i\s+(need|have|got|must|should|ought|want|plan|promised|am\s+going|'?m\s+going|will|'?ll|gotta)\s+(to\s+)?|(need|have|got)\s+to\b|don'?t\s+(let\s+me\s+)?forget|do\s+not\s+forget|remember\s+to|make\s+sure\s+(i|we|to)\b|"
                    r"deadline|due\s+(on|by|tomorrow|today|next|this)|by\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|next|end\s+of)|"
                    r"action\s+items?|follow[\s-]?up|to-?do|todo|must\s+be\s+(done|sent|finished|ready)|needs?\s+to\s+be|have\s+to\s+(call|send|email|write|finish|prepare|submit|review|book|pay|check|fix|update|schedule))\b", re.I)
AUTO_MAX = 5
AUTO_PROMPT = ("You read the user's message and find tasks the USER themselves has to do. Today is {today} ({weekday}). The topics available are: {topics}.\n"
               "Output ONLY a JSON array, nothing else. Include an item ONLY when the message clearly states something the user (or their team) needs to do, has promised to do, must remember to do, "
               "or is an action item in pasted notes or an email addressed to the user. Do NOT include: questions, general chat, things already finished, facts, opinions, wishes, or tasks for other people that the user does not have to follow up. "
               "Most messages contain NO task: then output []. Each item: {{\"title\": short task title using the user's own words, \"topic\": one of the topics (best fit, or \"{default}\" if unsure), "
               "\"due\": \"YYYY-MM-DD\" only if a date or day was stated (a weekday name means the NEXT such day), otherwise \"\", \"priority\": \"high\", \"medium\" or \"low\" only if stated, otherwise \"\", \"notes\": \"\"}}. "
               "Never invent a task, date or name. At most {cap} items.")


def auto_candidate(text):
    """A cheap check before the model is even asked: is this message the kind that could hold a to-do? Most messages are not."""
    t = (text or "").strip()
    if len(t) < 15 or len(t) > 6000:
        return False
    if SKIP_START.match(t) and len(t) < 200:        # a question or small talk
        return False
    return bool(COMMIT.search(t))


def _words(s):
    return {w for w in re.findall(r"[a-z0-9']+", (s or "").lower()) if len(w) > 3}


def grounded(title, text):
    """A proposed task must come from the user's own words: at least half of the title's longer words appear in the message (a small model sometimes invents)."""
    tw = _words(title)
    if not tw:
        return True
    return len(tw & _words(text)) * 2 >= len(tw)


def propose_auto(srv, text, history, model, default_topic=""):
    """Looks for tasks in an ordinary message. Silent when there are none (nothing is returned for the app to show)."""
    topics = [t["name"] for t in srv.load_topics() if t["name"] not in set(srv.topics_admin._meta(srv)["archived"])]
    if not topics:
        return {"proposals": [], "said": ""}
    default = default_topic if default_topic in topics else topics[0]
    today = dt.date.today()
    recent = [{"role": m["role"], "content": m["content"][:400]} for m in list(history)[-4:]]
    msgs = [{"role": "system", "content": AUTO_PROMPT.format(today=today.isoformat(), weekday=today.strftime("%A"), topics=", ".join(topics), default=default, cap=AUTO_MAX)}] + recent + [
        {"role": "user", "content": "MESSAGE: " + text[:6000]}]
    items = _json_array(srv.call_ollama(msgs, model, 0.1)) or []
    existing = {tp["name"]: {t["title"].lower() for t in tp["tasks"]} for tp in srv.load_topics()}
    out = [o for o in clean(items, topics, default, existing, today) if grounded(o["title"], text)]
    due, pr = stated_due(text, today), stated_priority(text)
    for o in out:           # dates and priority only ever from the user's words (as for a task they asked for)
        if len(out) == 1:
            if not due and _DATE_WORDS.search(text):
                due = o["due"]
            o["due"], o["priority"] = due, pr
        elif not due:
            o["due"], o["priority"] = "", ""
        elif o["due"] and date_mentions(text) <= 1:
            o["due"] = due            # one date in the whole message: it is the user's date, not whatever the model worked out
        elif date_mentions(text) > 1:
            o["due"] = ""             # several dates and no way to tell which belongs to which task: leave it for the user to set
    return {"proposals": out, "said": "", "auto": True}
