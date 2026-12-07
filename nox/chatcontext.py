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


def est_tokens(chars):
    return int(chars / 3.0)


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


def load_summary(d):
    try:
        s = json.loads(_summary_path(d).read_text(encoding="utf-8"))
        return {"text": str(s.get("text", ""))[: SUMMARY_MAX * 2], "upto": str(s.get("upto", "")), "edited": bool(s.get("edited"))}
    except (OSError, ValueError):
        return {"text": "", "upto": "", "edited": False}


def save_summary(d, text, upto, edited=False):
    Path(d).mkdir(parents=True, exist_ok=True)
    p = _summary_path(d)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"text": _cap(text, SUMMARY_MAX * 2), "upto": upto, "edited": bool(edited)}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def clear_summary(d):
    try:
        _summary_path(d).unlink()
    except OSError:
        pass


def summary_message(d):
    """The one system line for the prompt, or None when there is no note."""
    t = load_summary(d)["text"].strip()
    return {"role": "system", "content": SUMMARY_NOTE + t} if t else None


FOLD_SYSTEM = ("You keep a very short running note of a conversation between a user and their assistant Nox, so the conversation can continue "
               "after the oldest messages are dropped. Reply with ONLY the updated note, at most 5 short lines, plain text. Keep: decisions, "
               "tasks or documents being worked on (with their exact names), names of people, and anything the user asked for that is still open. "
               "Drop greetings, small talk and anything already finished. Do not invent anything that is not in the messages.")


def fold(d, set_aside, llm):
    """Fold the turns set aside into the note. `llm(messages) -> text` is the local model. Only turns newer than the last folded one are used
    (by their timestamp), so each turn is folded once. A note the user edited by hand is kept and added to, not rewritten from nothing.
    Returns the new note, or the old one if the model failed."""
    cur = load_summary(d)
    new = [m for m in (set_aside or []) if m.get("ts", "") > cur["upto"] and m.get("content")]
    if not new:
        return cur["text"]
    lines = "\n".join("%s: %s" % ("User" if m["role"] == "user" else "Nox", _cap(m["content"], 400)) for m in new[-30:])
    prompt = "Current note:\n%s\n\nMessages to fold in:\n%s\n\nUpdated note:" % (cur["text"] or "(none yet)", lines)
    try:
        out = (llm([{"role": "system", "content": FOLD_SYSTEM}, {"role": "user", "content": prompt}]) or "").strip()
    except Exception:
        return cur["text"]
    if not out:
        return cur["text"]
    save_summary(d, _cap(out, SUMMARY_MAX), new[-1].get("ts", "") or cur["upto"], cur["edited"])
    return out


# ---- measurement ----

def record_usage(d, kind, messages, ctx=None, set_aside=0):
    """One line per prompt: when, which chat, how many messages and characters, the estimated tokens, the window used. Trimmed to the last lines."""
    try:
        chars = sum(len(m.get("content", "")) for m in messages)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "messages": len(messages), "chars": chars,
               "tokens_est": est_tokens(chars), "ctx": ctx, "set_aside": set_aside}
        p = Path(d) / "usage.jsonl"
        Path(d).mkdir(parents=True, exist_ok=True)
        lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        lines.append(json.dumps(row))
        p.write_text("\n".join(lines[-USAGE_MAX_LINES:]) + "\n", encoding="utf-8")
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
