"""The Files page also lists chat uploads and saved topic documents, without touching them."""
import os, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="awa-lib-"))
os.environ["AWA_DATA"] = str(tmp / "data")
import files  # noqa: E402
files.init(tmp / "data")
files.default_upload_dir = lambda: tmp / "inbox"     # never the real Windows folder
import filelib  # noqa: E402
import server  # noqa: E402

server.DATA = tmp / "data"
files.init(tmp / "data")
ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


check("empty to start", filelib.listing(server) == {"documents": [], "uploads": []})
server.save_topics([{"name": "PDMS", "label": "local-only", "tasks": []}, {"name": "RITC", "label": "local-only", "tasks": []}])
server.write_doc("PDMS", "Meeting - Weekly 2026-11-30", "local-only", "words")
server.write_doc("PDMS", "Minutes - Weekly 2026-11-30", "local-only", "minutes")
server.write_doc("RITC", "Action items - Sync", "local-only", "items")
server.write_doc("RITC", "Compliance log", "local-only", "log")
server.write_doc("RITC", "Compliance log", "local-only", "log 2")     # makes an old version, which must not be listed
docs = filelib.documents(server)
check("all topics' documents, no old versions", sorted((d["topic"], d["name"]) for d in docs) == [
    ("PDMS", "Meeting - Weekly 2026-11-30"), ("PDMS", "Minutes - Weekly 2026-11-30"), ("RITC", "Action items - Sync"), ("RITC", "Compliance log")])
check("kinds named", {d["name"]: d["kind"] for d in docs}["Minutes - Weekly 2026-11-30"] == "Minutes"
      and {d["kind"] for d in docs} == {"Minutes", "Meeting transcript", "Action items", "Document"})

files.save_upload("memo.txt", b"hello")
(tmp / "inbox" / "~$memo.docx").write_bytes(b"lock")
(tmp / "inbox" / ".hidden").write_bytes(b"x")
(tmp / "inbox" / ".awa-versions").mkdir()
old = tmp / "data" / "Inbox"
old.mkdir(parents=True)
(old / "older.docx").write_bytes(b"PK\x03\x04")
os.utime(old / "older.docx", (1000, 1000))
ups = filelib.uploads()
check("current and earlier uploads, newest first, no hidden or lock files", [u["name"] for u in ups] == ["memo.txt", "older.docx"])
check("each upload can be opened", all(files.inside_roots(u["abs"]).is_file() for u in ups))

print("test_filelib: %d passed, %d failed" % (ok, bad))
raise SystemExit(1 if bad else 0)
