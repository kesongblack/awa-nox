"""The rest of the Files page: what you uploaded in chats, and the documents Nox saved in topics (meeting transcripts, minutes,
action items, reports). They stay where they are; this only lists them so they can be opened and downloaded. Read-only: nothing is
moved, renamed or deleted from here. Documents are those of the workspace the request names; uploads are shared, like the drop folder."""
import files

KINDS = (("Minutes - ", "Minutes"), ("Action items - ", "Action items"), ("Meeting - ", "Meeting transcript"))
MAX_ROWS = 500


def kind_of(name):
    return next((label for prefix, label in KINDS if name.startswith(prefix)), "Document")


def uploads():
    """Files in the upload folder, plus those still in the earlier one (<data>/Inbox). Newest first."""
    out, seen = [], set()
    for folder in (files.upload_dir, files.legacy_upload_dir):
        try:
            d = folder().resolve()
            if d in seen or not d.is_dir():
                continue
            seen.add(d)
            entries = list(d.iterdir())
        except OSError:
            continue
        for p in entries:
            try:
                # (names starting with . or ~$ are hidden or Office lock files)
                if p.name.startswith((".", "~$")) or p.is_symlink() or not p.is_file():
                    continue
                st = p.stat()
            except OSError:
                continue
            out.append({"name": p.name, "abs": str(p), "size": st.st_size, "mtime": int(st.st_mtime)})
    return sorted(out, key=lambda x: -x["mtime"])[:MAX_ROWS]


def documents(srv):
    """Every saved document of every topic in this workspace. Newest first."""
    out = []
    for t in srv.load_topics():
        try:
            docs = srv.list_docs(t["name"])
        except (OSError, ValueError):
            continue
        out += [{"topic": t["name"], "name": x["name"], "kind": kind_of(x["name"]), "mtime": x["mtime"]} for x in docs]
    return sorted(out, key=lambda x: -x["mtime"])[:MAX_ROWS]


def listing(srv):
    return {"documents": documents(srv), "uploads": uploads()}
