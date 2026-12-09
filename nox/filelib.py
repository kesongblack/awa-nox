"""The list under the Files page: the files most recently added or changed anywhere in the Files folder. Read-only: nothing is
moved, renamed or deleted from here."""
import os

from . import dropbox

MAX_RECENT = 500        # the page shows the newest few; the search box looks through all of these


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
    return {"recent": recent()}
