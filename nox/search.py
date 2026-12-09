"""AWA: one search box for everything the app keeps: tasks, documents (including meeting transcripts, minutes and job reports) and chats.
Plain text matching on this laptop. Every word you type must appear (in any order), ignoring capitals."""
import json, re, time
from pathlib import Path

MAX_RESULTS = 60
PER_CHAT = 3
SNIP = 90


def _words(q):
    return [w for w in re.split(r"\s+", (q or "").lower().strip()) if w][:8]


def _clean(text):
    """Strips the markup the app adds to transcripts and documents so a snippet reads naturally."""
    t = re.sub(r"\*\*\[[\d:]+\](?: [^*\n]+?:)?\*\*", " ", text)
    t = re.sub(r"[*#`>|_]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _snippet(text, words):
    t = _clean(text)
    low = t.lower()
    pos = min((low.find(w) for w in words if w in low), default=0)
    a, b = max(0, pos - SNIP), min(len(t), pos + SNIP * 2)
    return ("…" if a else "") + t[a:b].strip() + ("…" if b < len(t) else "")


def _score(name, body_low, words):
    """Name matches first, then how often the words appear."""
    n = sum(1 for w in words if w in name.lower())
    return n * 100 + min(50, sum(body_low.count(w) for w in words))


def run(srv, q, limit=MAX_RESULTS):
    words = _words(q)
    if not words or sum(len(w) for w in words) < 2:
        return {"q": q, "results": [], "words": words, "note": "Type at least two letters."}
    hits = []
    from . import topics_admin
    archived = set(topics_admin._meta(srv)["archived"])
    for tp in srv.load_topics():
        topic = tp["name"]
        # tasks
        for t in tp["tasks"]:
            hay = " ".join([t["title"], t["notes"], t["kind"], t["priority"], t["doc"]]).lower()
            if all(w in hay for w in words):
                hits.append({"kind": "task", "topic": topic, "title": t["title"] + (" (archived)" if t.get("archived") else ""), "snippet": _snippet(" · ".join(x for x in (t["status"], t["due"] and "due " + t["due"], t["notes"]) if x), words) or t["status"],
                             "id": t["id"], "rank": _score(t["title"], hay, words) + 5, "when": t["due"] or ""})
        # documents
        d = srv.docs_dir(topic)
        for f in sorted(d.glob("*.md")) if d.exists() else []:
            try:
                label, body = srv.parse_doc(f.read_text(encoding="utf-8"))
            except OSError:
                continue
            hay = (f.stem + "\n" + body).lower()
            if all(w in hay for w in words):
                hits.append({"kind": "doc", "topic": topic, "title": f.stem, "snippet": _snippet(body, words) if any(w in body.lower() for w in words) else _snippet(body[:300], []),
                             "name": f.stem, "rank": _score(f.stem, hay, words) + 20, "when": time.strftime("%Y-%m-%d", time.localtime(f.stat().st_mtime)),
                             "meeting": f.stem.startswith("Meeting - ")})
        # chats (a message at a time; a few per conversation)
        convs = {c["id"]: c for c in srv.list_convs(topic)}
        for cid, c in convs.items():
            p = srv.chat_path(topic, cid)
            if not p.exists():
                continue
            n = 0
            for line in reversed(p.read_text(encoding="utf-8").splitlines()):
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("content") and all(w in m["content"].lower() for w in words):
                    hits.append({"kind": "chat", "topic": topic, "title": c["title"], "snippet": ("You: " if m["role"] == "user" else "Assistant: ") + _snippet(m["content"], words),
                                 "conv": cid, "rank": 1, "when": (m.get("ts") or "")[:10], "ts": m.get("ts", "")})
                    n += 1
                    if n >= PER_CHAT:
                        break
    hits.sort(key=lambda h: h.get("ts") or h["when"] or "", reverse=True)     # newest first ...
    hits.sort(key=lambda h: -h["rank"])                                       # ... then best match first (the sort is stable)
    for h in hits:
        h["archived"] = h["topic"] in archived
    total = len(hits)
    return {"q": q, "words": words, "total": total, "results": hits[:limit]}
