"""The lists under the Files page: the files most recently added or changed anywhere in the Files folder, and what you uploaded in
chats. Read-only: nothing is moved, renamed or deleted from here."""
import os

import dropbox
import files

MAX_UPLOADS = 500
MAX_RECENT = 30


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
    return sorted(out, key=lambda x: -x["mtime"])[:MAX_UPLOADS]


def recent():
    """The newest files in the Files folder, from every folder inside it (not the trash). Newest first."""
    out = []
    root = dropbox.root()
    for here, dirs, names in os.walk(root):          # (links to folders are not followed)
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for n in names:
            p = root.__class__(here) / n
            try:
                if n.startswith((".", "~$")) or p.is_symlink():
                    continue
                st = p.stat()
            except OSError:
                continue
            rel = dropbox.rel_of(p)
            out.append({"name": n, "path": rel, "folder": rel.rpartition("/")[0], "abs": str(p), "size": st.st_size, "mtime": int(st.st_mtime)})
    return sorted(out, key=lambda x: (-x["mtime"], x["name"]))[:MAX_RECENT]


def listing():
    return {"recent": recent(), "uploads": uploads()}
