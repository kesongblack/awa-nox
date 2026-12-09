"""The lists under the Files page: recent files from the whole Files folder, and chat uploads, without touching them."""
import os, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="awa-lib-"))
os.environ["AWA_DROP"] = str(tmp / "drop")
import files  # noqa: E402
files.init(tmp / "data")
files.default_upload_dir = lambda: tmp / "inbox"     # never the real Windows folder
import dropbox, filelib  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


def put(rel, when):
    p = tmp / "drop" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    os.utime(p, (when, when))


check("empty to start", filelib.listing() == {"recent": [], "uploads": []})
put("top.txt", 1000)
put("Current job/PDMS/Weekly/Meeting - Weekly.docx", 3000)
put("Current job/RITC/Compliance log.docx", 2000)
put(".trash/old.txt", 9000)
put("Current job/.filing.tmp", 9000)
put("~$open.docx", 9000)
r = filelib.recent()
check("newest first from every folder, no trash, hidden or lock files", [x["name"] for x in r] == ["Meeting - Weekly.docx", "Compliance log.docx", "top.txt"])
check("each says which folder it is in", [x["folder"] for x in r] == ["Current job/PDMS/Weekly", "Current job/RITC", ""])
check("each can be opened and downloaded", all(files.inside_roots(x["abs"]).is_file() and dropbox.read_for_download(x["path"]).is_file() for x in r))
for i in range(40):
    put("many/%02d.txt" % i, 5000 + i)
check("the list stops at its limit", len(filelib.recent()) == filelib.MAX_RECENT)

files.save_upload("memo.txt", b"hello")
(tmp / "inbox" / "~$memo.docx").write_bytes(b"lock")
(tmp / "inbox" / ".hidden").write_bytes(b"x")
old = tmp / "data" / "Inbox"
old.mkdir(parents=True)
(old / "older.docx").write_bytes(b"PK\x03\x04")
os.utime(old / "older.docx", (1000, 1000))
ups = filelib.uploads()
check("current and earlier uploads, newest first, no hidden or lock files", [u["name"] for u in ups] == ["memo.txt", "older.docx"])
check("each upload can be opened", all(files.inside_roots(u["abs"]).is_file() for u in ups))

print("test_filelib: %d passed, %d failed" % (ok, bad))
raise SystemExit(1 if bad else 0)
