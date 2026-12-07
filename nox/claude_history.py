"""AWA Stage 3: read Claude Code conversations (the .jsonl session files Claude Code keeps under ~/.claude/projects).

Read-only. Two places are searched: Ubuntu (~/.claude/projects) and the Windows profile (C:\\Users\\<you>\\.claude\\projects).
A conversation is trimmed to the readable back-and-forth: what you typed and what Claude answered in text. Tool output,
file snapshots, thinking, and system-injected notes are dropped, which keeps it small enough for a local model.
"""
import json, re, time
from pathlib import Path

MAX_MSG_CHARS = 4000
_cache = {}  # path -> (mtime, size, summary)


def sources():
    out = []
    home = Path.home()
    out.append(("Ubuntu", home / ".claude" / "projects"))
    win = Path("/mnt/c/Users") / home.name / ".claude" / "projects"
    out.append(("Windows", win))
    return [(label, p) for label, p in out if p.is_dir()]


_NOISE = re.compile(r"<system-reminder>.*?</system-reminder>|<local-command-[a-z]+>.*?</local-command-[a-z]+>|<command-[a-z]+>.*?</command-[a-z]+>", re.S)


def _user_text(msg):
    """The text you actually typed, or '' for tool results and injected notes."""
    c = msg.get("content")
    if isinstance(c, str):
        text = c
    elif isinstance(c, list):
        text = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    else:
        return ""
    text = _NOISE.sub("", text).strip()
    if text.startswith("Caveat:") or text.startswith("[Request interrupted"):
        return ""
    return text


def _assistant_text(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return c.strip()
    if isinstance(c, list):
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text").strip()
    return ""


def _lines(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def summarize(path, source):
    st = path.stat()
    hit = _cache.get(str(path))
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    title = first = cwd = branch = ""
    t_first = t_last = ""
    users = assistants = 0
    last_role = ""   # consecutive assistant parts are one message, matching what transcript() returns
    for d in _lines(path):
        ts = d.get("timestamp") or ""
        if ts:
            t_first = t_first or ts
            t_last = ts
        typ = d.get("type")
        if typ == "ai-title" and d.get("aiTitle"):
            title = d["aiTitle"]
        if d.get("isSidechain"):
            continue
        cwd = cwd or d.get("cwd", "")
        branch = branch or d.get("gitBranch", "")
        if typ == "user" and not d.get("isMeta"):
            t = _user_text(d.get("message") or {})
            if t:
                users += 1
                last_role = "user"
                first = first or t
        elif typ == "assistant":
            if _assistant_text(d.get("message") or {}):
                if last_role != "assistant":
                    assistants += 1
                last_role = "assistant"
    sid = path.stem
    folder = path.parent.name
    project = re.split(r"[\\/]", cwd.rstrip("\\/"))[-1] if cwd else folder.lstrip("-").split("-")[-1]
    summary = {
        "id": sid, "source": source, "project": project, "cwd": cwd, "branch": branch,
        "title": title or (first[:70] if first else "(empty conversation)"),
        "first_prompt": first[:200], "started": t_first, "last": t_last or time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(st.st_mtime)),
        "messages": users + assistants, "size": st.st_size, "folder": folder,
    }
    _cache[str(path)] = (st.st_mtime, st.st_size, summary)
    return summary


def list_sessions():
    out = []
    for label, root in sources():
        for proj in root.iterdir():
            if not proj.is_dir():
                continue
            for f in proj.glob("*.jsonl"):
                try:
                    s = summarize(f, label)
                except OSError:
                    continue
                if s["messages"] > 0:
                    out.append(s)
    out.sort(key=lambda s: s["last"], reverse=True)
    return out


def find_file(session_id):
    sid = re.sub(r"[^0-9a-fA-F-]", "", session_id or "")
    if not sid:
        raise ValueError("No such conversation.")
    for _, root in sources():
        for p in root.glob("*/%s.jsonl" % sid):
            return p
    raise FileNotFoundError("That conversation wasn't found.")


def transcript(session_id, last_n=None):
    """Trimmed back-and-forth as [{role, text, ts}]. Consecutive assistant lines (one message split in parts) are joined."""
    path = find_file(session_id)
    msgs = []
    for d in _lines(path):
        if d.get("isSidechain") or d.get("isMeta"):
            continue
        typ = d.get("type")
        if typ == "user":
            t = _user_text(d.get("message") or {})
            if t:
                msgs.append({"role": "user", "text": t[:MAX_MSG_CHARS], "ts": d.get("timestamp", "")})
        elif typ == "assistant":
            t = _assistant_text(d.get("message") or {})
            if t:
                if msgs and msgs[-1]["role"] == "assistant":
                    msgs[-1]["text"] = (msgs[-1]["text"] + "\n\n" + t)[:MAX_MSG_CHARS]
                else:
                    msgs.append({"role": "assistant", "text": t[:MAX_MSG_CHARS], "ts": d.get("timestamp", "")})
    total = len(msgs)
    if last_n and last_n > 0:
        msgs = msgs[-last_n:]
    return summarize(path, "Windows" if "/mnt/c/" in str(path) else "Ubuntu"), msgs, total


def to_markdown(summary, msgs, total):
    day = lambda ts: ts[:10] if ts else ""
    head = ["# %s" % summary["title"], "",
            "*Claude Code conversation · %s%s · %s to %s · %s*" % (
                summary["project"], " (%s)" % summary["branch"] if summary["branch"] else "", day(summary["started"]), day(summary["last"]),
                "all %d messages" % total if len(msgs) == total else "last %d of %d messages" % (len(msgs), total)), ""]
    body = []
    for m in msgs:
        body += ["**%s:** %s" % ("You" if m["role"] == "user" else "Claude", m["text"]), ""]
    return "\n".join(head + body).rstrip() + "\n"
