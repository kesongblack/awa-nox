"""AWA: what the assistant can see when you chat inside a topic (local model only; this is never added to anything sent to the cloud).

1. The files and documents ATTACHED TO THIS CONVERSATION (ones you asked about or saved here) are given to the model with their text, so a later
   message like "what did it say about the deadline?" is answered from the file, not from memory.
2. Other material in the SAME topic can be used too: its documents (including meeting transcripts and minutes), the files attached in its other
   conversations (sub-task chats), and what was said in those other conversations. Only the passages that match your question are included, and
   the assistant is told to say where a fact came from.
Nothing outside the topic is ever included.
"""
import json, re
from pathlib import Path

OWN_EACH = 6000          # characters of one attached file given in full (longer ones: the start plus the passages that match the question)
OWN_TOTAL = 9000
OTHER_TOTAL = 3600
PASSAGE = 450
STOP = set("the and for are but not you your with this that from have has had was were will would could should about what when where which who whom whose "
           "how why can did does done into onto over under than then them they their there here its our out any all one two per via also just like get got "
           "tell give show make made please need want know say said see look find list summary summarize explain".split())
_cache = {}              # (path, size, mtime, pages) -> text, so a Word file is not opened again for every message


def keywords(text):
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9'-]{2,}", (text or "").lower()):
        if w not in STOP and w not in out:
            out.append(w)
    return out[:12]


def _passages(text, words, width=PASSAGE, limit=2):
    """The best few stretches of `text` that contain the question's words."""
    low = text.lower()
    spots = sorted((low.find(w) for w in words if low.find(w) >= 0))
    out, last = [], -10 ** 9
    for p in spots:
        if p - last < width:
            continue
        a = max(0, p - width // 3)
        out.append(re.sub(r"\s+", " ", text[a:a + width]).strip())
        last = p
        if len(out) >= limit:
            break
    return out


def _count(text, words):
    low = text.lower()
    return sum(low.count(w) for w in words)


def attachments(srv, topic):
    """Files and documents that appeared in this topic's conversations: [{kind, name, path, conv, conv_title, ts}] oldest first."""
    titles = {"general": "General"}
    for c in srv.load_convs(topic):
        titles[c["id"]] = c.get("title") or "Chat"
    out, seen = [], set()
    for f in sorted(srv.chats_dir(topic).glob("chat*.jsonl")):
        cid = "general" if f.name == "chat.jsonl" else f.stem[len("chat-"):]
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            a = m.get("attach") or ({"kind": "doc", **m["doc"]} if isinstance(m.get("doc"), dict) else None) or ({"kind": "file", **m["file"]} if isinstance(m.get("file"), dict) else None)
            if not a and m.get("role") == "user" and str(m.get("content", "")).startswith("📁 "):
                # chats from before attachments were recorded: "📁 file name: question". If that file is in the upload folder, it is the attachment.
                nm = str(m["content"])[2:].split(": ", 1)[0].strip()
                try:
                    cand = Path(srv.files.upload_dir()) / nm
                    if nm and cand.is_file():
                        a = {"kind": "file", "name": nm, "path": str(cand)}
                except Exception:
                    a = None
            if not a or not a.get("name"):
                continue
            key = (cid, a.get("kind"), a.get("name"), a.get("path", ""))
            if key in seen:
                out = [x for x in out if (x["conv"], x["kind"], x["name"], x.get("path", "")) != key]      # keep only the latest mention
            seen.add(key)
            out.append({"kind": a.get("kind") or "doc", "name": a["name"], "path": a.get("path", ""), "pages": a.get("pages", ""),
                        "conv": cid, "conv_title": titles.get(cid, "Chat"), "ts": m.get("ts", "")})
    return out


def fast_text(srv, p):
    """The text of a Word, Markdown or text file WITHOUT opening Word (so searching many files stays quick). None for other kinds."""
    ext = p.suffix.lower()
    try:
        if ext in (".md", ".txt"):
            return p.read_text(encoding="utf-8", errors="replace")
        if ext == ".docx":
            return "\n".join(t for _, _, t in srv.files._paras(srv.files._docx_xml(p)))
    except Exception:
        return None
    return None


def text_of(srv, topic, att):
    """The text of an attachment, or "" if it can't be read any more (moved, deleted, locked)."""
    try:
        if att["kind"] == "doc":
            return srv.read_doc(topic, att["name"])["body"]
        p = Path(att["path"])
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime_ns, att.get("pages", ""))
        if key not in _cache:
            if len(_cache) > 60:
                _cache.clear()
            quick = fast_text(srv, p) if not att.get("pages") else None
            _cache[key] = quick if quick is not None else srv.files.read_file(str(p), att.get("pages", ""))["text"]
        return _cache[key]
    except Exception:
        return ""


def remember(path, pages, text):
    """Called when a file has just been read for a question, so the next message doesn't read it again."""
    try:
        st = Path(path).stat()
        _cache[(str(Path(path)), st.st_size, st.st_mtime_ns, pages or "")] = text
    except OSError:
        pass


def build(srv, topic, conv, question):
    cid = srv.conv_id(conv)
    atts = attachments(srv, topic)
    words = keywords(question)
    parts, used = [], 0

    # 1. what is attached to THIS conversation
    own = [a for a in atts if a["conv"] == cid][::-1]                     # newest first
    shown = set()
    for a in own:
        if (a["kind"], a["name"]) in shown or used >= OWN_TOTAL:
            continue
        shown.add((a["kind"], a["name"]))
        t = text_of(srv, topic, a).strip()
        if not t:
            continue
        room = min(OWN_EACH, OWN_TOTAL - used)
        if len(t) > room:
            head = t[:max(800, room // 3)]
            rest = "\n…\n".join(_passages(t[len(head):], words, 600, 4)) if words else ""
            t = (head + ("\n…\n" + rest if rest else ""))[:room] + "\n[the file is longer; only the start and the passages matching the question are shown]"
        parts.append("=== %s: %s ===\n%s" % ("File" if a["kind"] == "file" else "Document", a["name"], t))
        used += len(t)
    head = ("FILES AND DOCUMENTS ATTACHED TO THIS CONVERSATION (their text; answer from them when asked about them):\n" + "\n\n".join(parts)) if parts else ""

    # 2. relevant passages from the rest of the topic
    notes, room = [], OTHER_TOTAL
    if words:
        cand = []
        d = srv.docs_dir(topic)
        for f in sorted(d.glob("*.md")) if d.exists() else []:
            if ("doc", f.stem) in shown:
                continue
            try:
                body = srv.parse_doc(f.read_text(encoding="utf-8"))[1]
            except OSError:
                continue
            sc = _count(body, words) + 5 * _count(f.stem, words)
            if sc:
                cand.append((sc, 'document “%s”' % f.stem, body))
        for a in atts:
            if a["conv"] == cid or a["kind"] != "file" or ("file", a["name"]) in shown:
                continue
            if _count(a["name"], words) == 0 and not any(w in a["name"].lower() for w in words):
                continue                          # (a file from another conversation is opened only if its name matches: opening is slow)
            t = text_of(srv, topic, a)
            if t:
                cand.append((_count(t, words) + 5 * _count(a["name"], words), 'file “%s”, attached in the chat “%s”' % (a["name"], a["conv_title"]), t))
        titles = {"general": "General"}
        for c in srv.load_convs(topic):
            titles[c["id"]] = c.get("title") or "Chat"
        for f in sorted(srv.chats_dir(topic).glob("chat*.jsonl")):
            fid = "general" if f.name == "chat.jsonl" else f.stem[len("chat-"):]
            if fid == cid:
                continue
            msgs = []
            for line in f.read_text(encoding="utf-8").splitlines()[-200:]:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("content"):
                    msgs.append(("You: " if m["role"] == "user" else "Assistant: ") + m["content"])
            blob = "\n".join(msgs)
            sc = _count(blob, words)
            if sc:
                cand.append((sc, 'the chat “%s”' % titles.get(fid, "Chat"), blob))
        cand.sort(key=lambda c: -c[0])
        for sc, label, body in cand[:6]:
            for p in _passages(body, words, PASSAGE, 2):
                line = "- [from %s] %s" % (label, p)
                if len(line) > room:
                    break
                notes.append(line)
                room -= len(line)
    tail = ("OTHER NOTES FROM THIS TOPIC (passages from its documents, files and other chats that match the question; use them only if relevant, and say where a fact came from):\n"
            + "\n".join(notes)) if notes else ""
    return "\n\n".join(x for x in (head, tail) if x)


def build_global(srv, question, total=4200):
    """For Nox, who is not inside one topic: passages from EVERY active topic's documents, files attached in its chats and chat history,
    plus the files uploaded to the app, that match the question. Files are opened only in the quick way (no Word) and each is read once."""
    from . import topics_admin
    words = keywords(question)
    if not words:
        return ""
    archived = set(topics_admin._meta(srv)["archived"])
    cand = []
    for tp in srv.load_topics():
        topic = tp["name"]
        if topic in archived:
            continue
        d = srv.docs_dir(topic)
        for f in sorted(d.glob("*.md")) if d.exists() else []:
            try:
                body = srv.parse_doc(f.read_text(encoding="utf-8"))[1]
            except OSError:
                continue
            sc = _count(body, words) + 5 * _count(f.stem, words)
            if sc:
                cand.append((sc, "%s, document “%s”" % (topic, f.stem), body))
        seen_files = set()
        for a in attachments(srv, topic):
            if a["kind"] != "file" or a["path"] in seen_files:
                continue
            seen_files.add(a["path"])
            t = text_of(srv, topic, a)
            if t:
                sc = _count(t, words) + 5 * _count(a["name"], words)
                if sc:
                    cand.append((sc, "%s, file “%s”" % (topic, a["name"]), t))
        for f in sorted(srv.chats_dir(topic).glob("chat*.jsonl")):
            msgs = []
            for line in f.read_text(encoding="utf-8").splitlines()[-300:]:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("content"):
                    msgs.append(("You: " if m["role"] == "user" else "Assistant: ") + m["content"])
            blob = "\n".join(msgs)
            sc = _count(blob, words)
            if sc:
                cand.append((sc, "%s, a chat" % topic, blob))
    try:       # files uploaded to the app are available to the assistant (the Settings page says so)
        up = Path(srv.files.upload_dir())
        for p in sorted(up.glob("*"))[:80] if up.exists() else []:
            if p.suffix.lower() in (".docx", ".md", ".txt"):
                t = text_of(srv, "", {"kind": "file", "name": p.name, "path": str(p)})
                if t:
                    sc = _count(t, words) + 5 * _count(p.name, words)
                    if sc:
                        cand.append((sc, "uploaded file “%s”" % p.name, t))
    except Exception:
        pass
    cand.sort(key=lambda c: -c[0])
    notes, room = [], total
    for sc, label, body in cand[:8]:
        for p in _passages(body, words, PASSAGE, 2):
            line = "- [from %s] %s" % (label, p)
            if len(line) > room:
                break
            notes.append(line)
            room -= len(line)
    return ("FROM THE USER'S DOCUMENTS, FILES AND CHATS (passages matching the question; use them only if relevant and say where a fact came from; if they do not answer the question, say you could not find it):\n"
            + "\n".join(notes)) if notes else ""
