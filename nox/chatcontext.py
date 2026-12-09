"""AWA: keeps the main Nox chat small enough for a local model.

Before this, every call sent the system prompt plus the last 12 messages, whatever their size, and everything older was forgotten.
Now:
  * fit(): the recent turns are kept whole while they fit a budget; long replies are shortened; the oldest turns that do not fit are
    set aside (nothing is deleted from the chat file) and handed back so they can be folded into a short summary.
  * fold(): the local model writes a short "so far" note from the set-aside turns (plus the previous note). It is kept in a small file
    next to the chat, can be read and edited by the user, and goes into the prompt as one system line.
  * record_usage(): a one-line measurement of every prompt, so the savings can be checked instead of guessed.

A short chat is sent exactly as before: nothing changes until the budget is passed.
Standard library only; the model call is passed in, so this file can be tested without a model.

Fixes in this copy (review of 7 Dec 2026):
  1. fold() no longer skips turns when more than 30 are waiting: it folds them in batches until caught up.
  2. Turns without a "ts" are folded too (by position after the last folded turn), instead of being dropped.
  3. The note carries a privacy label: the strictest label of the turns folded into it. A turn without a label counts as
     local-only. summary_label() lets the cloud gate refuse a prompt that contains a local-only note.
  4. A note the user edited is kept word for word ("pinned"); the model only writes the part after it.
  5. budget_for() derives the character budget from the model window instead of a fixed number.
  6. record_usage() appends instead of rewriting the file each time; fold() returns what it stored; system/tool turns
     are no longer labelled "Nox" in the fold prompt.
"""
import json, time
from pathlib import Path

BUDGET_CHARS = 6000       # recent turns, roughly 2000 tokens
KEEP_LAST = 4             # the newest turns are always kept whole (even if long, they are capped)
ASSISTANT_CAP = 900       # a long earlier reply is shortened to this many characters
USER_CAP = 1500
CARD_CAP = 500            # the app's record of a change card
SUMMARY_MAX = 700         # characters
USAGE_MAX_LINES = 400
SUMMARY_NOTE = "Earlier in this conversation (a short note the app kept; it may be incomplete): "
FOLD_BATCH = 30           # turns sent to the model per fold call
LOCAL, CLOUD = "local-only", "cloud-allowed"
CHARS_PER_TOKEN = 3.0


def est_tokens(chars):
    return int(chars / CHARS_PER_TOKEN)


def budget_for(ctx_tokens, system_chars=0, reply_tokens=1024, floor=2000):
    """Characters available for recent turns, given the model window (tokens), the system prompt size (chars) and room kept
    for the reply. Never below `floor`, never above BUDGET_CHARS * 4."""
    if not ctx_tokens:
        return BUDGET_CHARS
    room = int((ctx_tokens - reply_tokens) * CHARS_PER_TOKEN) - system_chars
    return max(floor, min(room, BUDGET_CHARS * 4))


def _cap(text, n):
    text = text or ""
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def shorten(m):
    """One history message, with a long reply or card record cut down."""
    c = m.get("content", "")
    if m.get("role") == "assistant":
        n = CARD_CAP if m.get("card") else ASSISTANT_CAP
    else:
        n = USER_CAP
    return dict(m, content=_cap(c, n))


def fit(history, budget=BUDGET_CHARS, keep_last=KEEP_LAST):
    """(kept, set_aside). `history` is oldest first. The newest `keep_last` turns are always kept; older ones are added newest-first while the
    total stays within the budget. Everything older is returned as set_aside (oldest first)."""
    hist = list(history or [])
    shortened = [shorten(m) for m in hist]
    total = 0
    kept_from = len(hist)
    for i in range(len(hist) - 1, -1, -1):
        size = len(shortened[i]["content"])
        if len(hist) - i > keep_last and total + size > budget:
            break
        total += size
        kept_from = i
    return shortened[kept_from:], hist[:kept_from]


# ---- the rolling note ----

def _summary_path(d):
    return Path(d) / "summary.json"


def _empty():
    return {"text": "", "auto": "", "pinned": "", "upto": "", "edited": False, "label": CLOUD}


def _join(pinned, auto):
    return "\n".join(x for x in (pinned.strip(), auto.strip()) if x)


def load_summary(d):
    try:
        s = json.loads(_summary_path(d).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(s, dict):
        return _empty()
    pinned = str(s.get("pinned", ""))[: SUMMARY_MAX * 2]
    auto = str(s.get("auto", s.get("text", "") if not pinned else ""))[: SUMMARY_MAX * 2]
    if s.get("edited") and not pinned and "auto" not in s:
        pinned, auto = auto, ""            # old file format: the edited text becomes the pinned part
    label = s.get("label") if s.get("label") in (LOCAL, CLOUD) else LOCAL
    return {"text": _join(pinned, auto), "auto": auto, "pinned": pinned, "upto": str(s.get("upto", "")),
            "edited": bool(pinned), "label": label}


def _write(d, data):
    Path(d).mkdir(parents=True, exist_ok=True)
    p = _summary_path(d)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def save_summary(d, text, upto, edited=False, label=None):
    """edited=True: `text` is the user's own note, kept word for word as the pinned part (the automatic part is cleared).
    edited=False: `text` is the automatic part; an existing pinned part is kept."""
    cur = load_summary(d)
    lab = label or cur["label"] if _summary_path(d).exists() else (label or LOCAL)
    if edited:
        data = {"pinned": _cap(text, SUMMARY_MAX * 2), "auto": "", "upto": upto, "edited": True, "label": lab}
    else:
        data = {"pinned": cur["pinned"], "auto": _cap(text, SUMMARY_MAX * 2), "upto": upto, "edited": bool(cur["pinned"]), "label": lab}
    _write(d, data)


def summary_label(d):
    """The note's privacy label, for the cloud gate. No note = cloud-allowed (nothing to protect)."""
    return load_summary(d)["label"] if load_summary(d)["text"].strip() else CLOUD


def clear_summary(d):
    try:
        _summary_path(d).unlink()
    except OSError:
        pass


def summary_message(d):
    """The one system line for the prompt, or None when there is no note."""
    cur = load_summary(d)
    t = cur["text"].strip()
    return {"role": "system", "content": SUMMARY_NOTE + t, "label": cur["label"]} if t else None


FOLD_SYSTEM = ("You keep a very short running note of a conversation between a user and their assistant Nox, so the conversation can continue "
               "after the oldest messages are dropped. Reply with ONLY the updated note, at most 5 short lines, plain text. Keep: decisions, "
               "tasks or documents being worked on (with their exact names), names of people, and anything the user asked for that is still open. "
               "Drop greetings, small talk and anything already finished. Do not invent anything that is not in the messages.")


def _speaker(m):
    return {"user": "User", "assistant": "Nox"}.get(m.get("role"), "App")


def _pending(set_aside, upto):
    """Turns not folded yet: everything after the last turn whose timestamp is <= upto. Turns without a timestamp are
    placed by position, so they are neither dropped nor folded twice."""
    turns = [m for m in (set_aside or [])]
    if not upto:
        return [m for m in turns if m.get("content")]
    last = -1
    for i, m in enumerate(turns):
        ts = m.get("ts", "")
        if ts and ts <= upto:
            last = i
    return [m for m in turns[last + 1:] if m.get("content")]


def _strictest(cur_label, turns):
    labels = [m.get("label") or LOCAL for m in turns]
    return LOCAL if cur_label == LOCAL or LOCAL in labels else CLOUD


def fold(d, set_aside, llm):
    """Fold the turns set aside into the note. `llm(messages) -> text` is the local model. Turns are folded once, in batches
    of FOLD_BATCH, oldest first. The user's pinned text is never sent for rewriting; the model writes only the automatic part.
    Returns the full note (pinned + automatic) as stored, or the old one if the model failed."""
    cur = load_summary(d)
    new = _pending(set_aside, cur["upto"])
    if not new:
        return cur["text"]
    auto, upto, label = cur["auto"], cur["upto"], cur["label"] if _summary_path(d).exists() else CLOUD
    for start in range(0, len(new), FOLD_BATCH):
        batch = new[start:start + FOLD_BATCH]
        lines = "\n".join("%s: %s" % (_speaker(m), _cap(m["content"], 400)) for m in batch)
        context = ("The user's own note (fixed, do not repeat it):\n%s\n\n" % cur["pinned"]) if cur["pinned"] else ""
        prompt = "%sCurrent note:\n%s\n\nMessages to fold in:\n%s\n\nUpdated note:" % (context, auto or "(none yet)", lines)
        try:
            out = (llm([{"role": "system", "content": FOLD_SYSTEM}, {"role": "user", "content": prompt}]) or "").strip()
        except Exception:
            out = ""
        if not out:
            break                          # keep what was folded so far; the rest is retried next time
        auto = _cap(out, SUMMARY_MAX)
        label = _strictest(label, batch)
        upto = next((m.get("ts") for m in reversed(batch) if m.get("ts")), upto)
        if not any(m.get("ts") for m in batch) and not upto:
            upto = ""                      # nothing to anchor on; position-only turns get folded again next time
        _write(d, {"pinned": cur["pinned"], "auto": auto, "upto": upto, "edited": bool(cur["pinned"]), "label": label})
    return load_summary(d)["text"] if _summary_path(d).exists() else cur["text"]


# ---- measurement ----

def record_usage(d, kind, messages, ctx=None, set_aside=0):
    """One line per prompt: when, which chat, how many messages and characters, the estimated tokens, the window used. Trimmed to the last lines."""
    try:
        chars = sum(len(m.get("content", "")) for m in messages)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "messages": len(messages), "chars": chars,
               "tokens_est": est_tokens(chars), "ctx": ctx, "set_aside": set_aside}
        p = Path(d) / "usage.jsonl"
        Path(d).mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:     # one short append per prompt; safe enough for two chats at once
            f.write(json.dumps(row) + "\n")
        lines = p.read_text(encoding="utf-8").splitlines()
        if len(lines) > USAGE_MAX_LINES * 5 // 4:      # trim now and then (25% slack), not on every call
            lines = lines[-USAGE_MAX_LINES:]
            tmp = p.with_suffix(".tmp")
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tmp.replace(p)
        return row
    except OSError:
        return None


def usage_report(d, last=50):
    p = Path(d) / "usage.jsonl"
    rows = []
    try:
        for l in p.read_text(encoding="utf-8").splitlines()[-last:]:
            try:
                rows.append(json.loads(l))
            except ValueError:
                pass
    except OSError:
        pass
    if not rows:
        return {"count": 0}
    toks = [r["tokens_est"] for r in rows]
    return {"count": len(rows), "avg_tokens": int(sum(toks) / len(toks)), "max_tokens": max(toks), "last_tokens": toks[-1]}
