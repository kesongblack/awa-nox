"""The Files (drop) area: nothing outside the drop folder is reachable; programs refused; delete is a move to a trash folder."""
import os, sys, tempfile
from pathlib import Path

import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import files

tmp = Path(tempfile.mkdtemp(prefix="awa-drop-"))
files.DATA = tmp / "data"
files.DATA.mkdir()
from nox import dropbox  # noqa: E402

dropbox._root_override = tmp / "drop"
ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


def raises(fn, *a, exc=(ValueError, FileNotFoundError)):
    try:
        fn(*a)
    except exc:
        return True
    return False


secret = tmp / "secret.txt"
secret.write_text("top secret")
R = dropbox.root()
check("root created", R.is_dir() and R == (tmp / "drop").resolve())

# ---- upload and listing ----
r = dropbox.upload("", "Report.docx", b"PK\x03\x04abc")
check("upload", r["name"] == "Report.docx" and (R / "Report.docx").is_file())
r2 = dropbox.upload("", "Report.docx", b"PK\x03\x04def")
check("same name gets a number, never overwrites", r2["name"] == "Report (2).docx" and (R / "Report.docx").read_bytes().endswith(b"abc"))
check("path in a name is stripped", dropbox.upload("", "../../evil.txt", b"x")["name"] == "evil.txt" and not (tmp / "evil.txt").exists())
check("too big refused", raises(dropbox.upload, "", "big.bin", b"0" * (dropbox.MAX_FILE + 1)))
for ext in [".exe", ".bat", ".ps1", ".sh", ".lnk", ".js", ".msi", ".vbs", ".EXE"]:
    check("program refused: " + ext, raises(dropbox.upload, "", "run" + ext, b"x"))
check("leading dot removed, so nothing can be hidden", dropbox.upload("", ".hidden", b"x")["name"] == "hidden")
check("a folder cannot be made to look like the trash", dropbox.mkdir("", ".trash")["name"] == "trash" and not (R / ".trash").exists())
check("empty name refused", raises(dropbox.upload, "", "   ", b"x"))
check("other types allowed", dropbox.upload("", "notes.txt", b"hi")["name"] == "notes.txt" and dropbox.upload("", "photo.jpg", b"\xff\xd8x")["name"] == "photo.jpg")

# ---- folders ----
check("mkdir", dropbox.mkdir("", "Invoices")["path"] == "Invoices")
check("mkdir twice refused", raises(dropbox.mkdir, "", "Invoices"))
check("nested mkdir", dropbox.mkdir("Invoices", "2026")["path"] == "Invoices/2026")
dropbox.upload("Invoices/2026", "a.txt", b"a")
ls = dropbox.listing("Invoices")
check("listing", [d["name"] for d in ls["dirs"]] == ["2026"] and ls["dirs"][0]["items"] == 1 and ls["parent"] == "")
check("root listing has parent None", dropbox.listing("")["parent"] is None)
check("files listed with size", any(f["name"] == "notes.txt" and f["size"] == 2 for f in dropbox.listing("")["files"]))

# ---- cannot get out ----
for evil in ["..", "../", "../secret.txt", "Invoices/../../secret.txt", "/etc", "/etc/passwd", "..\\secret.txt", ".trash", "./x", "Invoices/.."]:
    check("refused: " + evil, raises(dropbox.listing, evil) and raises(dropbox.read_for_download, evil))
os.symlink(str(tmp), str(R / "link"))                       # a symlink pointing outside
check("symlink out refused (list)", raises(dropbox.listing, "link"))
check("symlink out refused (file)", raises(dropbox.read_for_download, "link/secret.txt"))
check("symlink hidden from listing", "link" not in [d["name"] for d in dropbox.listing("")["dirs"]])
os.unlink(R / "link")
check("move out of the drop folder refused", raises(dropbox.move, "notes.txt", "../"))
check("move from outside refused", raises(dropbox.move, "../secret.txt", ""))
check("outside file untouched", secret.read_text() == "top secret")

# ---- rename and move ----
check("rename", dropbox.rename("notes.txt", "Notes 2026.txt")["name"] == "Notes 2026.txt" and (R / "Notes 2026.txt").is_file())
check("rename to a program refused", raises(dropbox.rename, "Notes 2026.txt", "x.exe"))
check("rename onto existing refused", raises(dropbox.rename, "Notes 2026.txt", "Report.docx"))
check("rename with path chars stripped", dropbox.rename("Notes 2026.txt", "../zz.txt")["name"] == "zz.txt")
check("move file into folder", dropbox.move("zz.txt", "Invoices")["path"] == "Invoices/zz.txt" and not (R / "zz.txt").exists())
dropbox.upload("", "zz.txt", b"again")
check("move name clash gets a number", dropbox.move("zz.txt", "Invoices")["path"] == "Invoices/zz (2).txt")
check("folder into itself refused", raises(dropbox.move, "Invoices", "Invoices/2026"))
check("root rename refused", raises(dropbox.rename, "", "x"))

# ---- delete = move to trash ----
t = dropbox.delete("Invoices/zz.txt")
check("delete moves to .trash", (R / ".trash" / t["trashed"]).is_file() and not (R / "Invoices" / "zz.txt").exists())
check("trash hidden from listing", ".trash" not in [d["name"] for d in dropbox.listing("")["dirs"]])
check("trash not reachable", raises(dropbox.listing, ".trash"))
check("root delete refused", raises(dropbox.delete, ""))
d = dropbox.delete("Invoices")
check("folder delete keeps its contents in trash", (R / ".trash" / d["trashed"] / "2026" / "a.txt").is_file())

# the drop folder is reachable by chat's "use this file"
files.save_settings({**files.load_settings(), "folders": []})
check("drop folder is a known root for chat", any(p == R for _, p in files.roots()))

print("dropbox: %d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
