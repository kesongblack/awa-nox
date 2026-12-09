"""The list under the Files page: recent files from the whole Files folder, without touching them."""
import os, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="awa-lib-"))
os.environ["AWA_DROP"] = str(tmp / "drop")
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import files  # noqa: E402
files.init(tmp / "data")
files.default_upload_dir = lambda: tmp / "inbox"     # never the real Windows folder
from nox import dropbox, filelib, filing, workspace  # noqa: E402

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


check("empty to start", filelib.listing() == {"recent": []})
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
filelib.MAX_RECENT = 10
for i in range(40):
    put("many/%02d.txt" % i, 5000 + i)
check("the list stops at its limit", len(filelib.recent()) == filelib.MAX_RECENT)

# uploads from a chat land in the topic's folder, so they are in the list like everything else
files.init(tmp / "data")
ws = workspace.workspace_ctx()
d = filing.upload_folder(ws, "Patrol Deployment and Monitoring System (PDMS)")
u = files.save_upload("memo.txt", b"hello", d)
check("a chat upload goes into the topic's folder", Path(u["path"]) == (tmp / "drop" / "Current job" / "PDMS" / "memo.txt").resolve())
check("and can be opened", files.inside_roots(u["path"]).is_file())
check("without a topic it goes to Uploads", filing.upload_folder(ws, "").name == "Uploads")
(tmp / "mine").mkdir()
files.save_settings({**files.load_settings(), "upload_dir": str(tmp / "mine")})
check("an upload folder chosen in Settings is still used", filing.upload_folder(ws, "X") is None)

print("test_filelib: %d passed, %d failed" % (ok, bad))
raise SystemExit(1 if bad else 0)
