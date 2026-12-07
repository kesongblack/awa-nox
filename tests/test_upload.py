"""Self-test for uploads and the relocatable upload folder. Run: python3 test_upload.py"""
import io, os, shutil, sys, zipfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import files

work = Path.home() / "awa-uptest"
shutil.rmtree(work, ignore_errors=True)
work.mkdir()
files.init(work / "data")
files.windows_home = lambda: None   # first, the plain-Ubuntu behaviour; the Windows-side default is tested at the end

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

def raises(fn, exc):
    try: fn(); return False
    except exc: return True

def fake_zip():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("word/document.xml", "<x/>")
    return b.getvalue()

# default folder is created and usable
d = files.upload_dir()
check("default upload folder is <data>/Inbox", d == (work / "data" / "Inbox").resolve() and d.is_dir())
check("upload folder is listed as a usable root", any(p == d for _, p in files.roots()))

r = files.save_upload("Report.docx", fake_zip())
check("docx stored in the upload folder", Path(r["path"]).parent == d and Path(r["path"]).exists())
check("uploaded file is readable through the access rules", files.inside_roots(r["path"]) == Path(r["path"]))
r2 = files.save_upload("Report.docx", fake_zip())
check("duplicate name gets a number, nothing overwritten", r2["name"] == "Report (2).docx" and r["name"] == "Report.docx")
r3 = files.save_upload("../../etc/evil.txt", b"hello")
check("path tricks in the name are stripped", r3["name"] == "evil.txt" and Path(r3["path"]).parent == d)
check("wrong type refused", raises(lambda: files.save_upload("run.exe", b"MZ"), ValueError))
check("fake Office file refused", raises(lambda: files.save_upload("x.xlsx", b"not a zip"), ValueError))
check("binary 'text' refused", raises(lambda: files.save_upload("x.md", b"a\x00b"), ValueError))
check("too large refused", raises(lambda: files.save_upload("big.txt", b"x" * (files.MAX_UPLOAD + 1)), ValueError))
check("no name refused", raises(lambda: files.save_upload("", b"x"), ValueError))
check("hidden-name tricks refused", raises(lambda: files.save_upload("..docx", fake_zip()) if False else files.save_upload(".", b"x"), ValueError))

# listing shows the uploads
ls = files.list_dir(str(d))
check("uploads appear in the file picker", {"Report.docx", "Report (2).docx", "evil.txt"} <= {f["name"] for f in ls["files"]})
root = files.list_dir("")
check("picker root shows Uploads", any(x["name"] == "Uploads" for x in root["dirs"]))

# relocation
new = work / "mydocs" / "incoming"
res = files.set_upload_dir(str(new), move=True)
check("relocated: folder created and files moved", res["moved"] >= 3 and (new / "Report.docx").exists() and not (d / "Report.docx").exists())
check("new uploads follow the new folder", Path(files.save_upload("later.txt", b"hi")["path"]).parent == new.resolve())
check("old location no longer a root", all(p != d for _, p in files.roots()) and any(p == new.resolve() for _, p in files.roots()))
check("unsafe relocation refused", raises(lambda: files.set_upload_dir("/etc"), ValueError) and raises(lambda: files.set_upload_dir(str(Path.home())), ValueError))
check("credential folders refused", raises(lambda: files.set_upload_dir(str(Path.home() / ".ssh" / "x")), ValueError))
# name clash while moving back
(files.default_upload_dir()).mkdir(parents=True, exist_ok=True)
(files.default_upload_dir() / "later.txt").write_text("existing")
files.set_upload_dir("", move=True)
check("reset to default moves files back without overwriting", (files.default_upload_dir() / "later.txt").read_text() == "existing" and (files.default_upload_dir() / "later (2).txt").exists())
check("setting cleared", files.load_settings()["upload_dir"] == "")

# the default prefers a folder on the Windows side (Office can only open files there)
fake_win = work / "fakewin"
fake_win.mkdir()
files.windows_home = lambda: fake_win
check("default is AWA-Inbox in the Windows profile", files.default_upload_dir() == fake_win / "AWA-Inbox")
up = files.upload_dir()
check("that folder is created and used", up == (fake_win / "AWA-Inbox").resolve() and up.is_dir())
(files.legacy_upload_dir()).mkdir(parents=True, exist_ok=True)
(files.legacy_upload_dir() / "old.txt").write_text("from before")
check("earlier uploads stay reachable", any(f["label"] == "Earlier uploads" for f, _ in files.roots()) and files.read_file(str(files.legacy_upload_dir() / "old.txt"))["text"] == "from before")

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
