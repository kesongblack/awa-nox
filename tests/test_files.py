"""Self-test for files.py. Run: python3 test_files.py   (uses a throwaway folder, removes it afterwards)."""
import os, shutil, sys, tempfile, zipfile, xml.dom.minidom
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import files

home = Path.home()
work = home / "awa-selftest"
shutil.rmtree(work, ignore_errors=True)
(work / "docs").mkdir(parents=True)
files.init(work / "data")

DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"><w:body>'
       '<w:p w:rsidR="00A"><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>Weekly audit</w:t></w:r></w:p>'
       '<w:p><w:r><w:t xml:space="preserve">The audit was completed on 27 November. </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>Two findings.</w:t></w:r></w:p>'
       '<w:p><w:r><w:t>Actions are due 4 December &amp; reviewed weekly.</w:t></w:r></w:p>'
       '<w:p/>'
       '<w:tbl><w:tr><w:tc><w:tcPr><w:tcW w:w="100" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>Owner: Jon</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
       '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>PAGE</w:instrText></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
       '<w:p><w:r><w:t>Closing line.</w:t></w:r></w:p>'
       '<w:sectPr/></w:body></w:document>')
dx = work / "docs" / "Audit.docx"
with zipfile.ZipFile(dx, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", "<Types/>")
    z.writestr("word/document.xml", DOC)
    z.writestr("word/media/image1.png", b"\x89PNGfake")
orig_bytes = dx.read_bytes()

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

# --- folder rules
check("reject nonexistent", files.folder_problem(work / "nope") != "")
check("reject home itself", files.folder_problem(home) != "")
check("reject /mnt/c root", files.folder_problem("/mnt/c") != "")
check("reject .ssh", files.folder_problem(home / ".ssh") != "" if (home / ".ssh").exists() else True)
check("accept test folder", files.folder_problem(work / "docs") == "")
check("windows path conversion", files.to_linux_path("C:\\Users\\x\\Docs") == "/mnt/c/Users/x/Docs")
from nox import dropbox
dropbox._root_override = work / "no-drop-folder-here"     # (the real drop folder may exist on this machine: not part of this check)
files.add_folder(str(work / "docs"))
check("folder listed (plus the always-allowed upload folder)", len(files.roots()) == 2 and any(p == (work / "docs").resolve() for _, p in files.roots()))

# --- access control
for bad in (str(work / "data" / "settings.json"), str(work / "docs" / ".." / "data" / "settings.json"), "/etc/passwd", str(home / ".hermes" / ".env")):
    try:
        files.read_file(bad); check("blocked: " + bad[-30:], False)
    except (PermissionError, ValueError):
        check("blocked: " + bad[-30:], True)
os.symlink("/etc", work / "docs" / "link")
try:
    files.list_dir(str(work / "docs" / "link")); check("symlink escape blocked", False)
except PermissionError:
    check("symlink escape blocked", True)

# --- read docx
r = files.read_file(str(dx))
check("docx text read (fields skipped)", r["text"].split("\n") == ["Weekly audit", "The audit was completed on 27 November. Two findings.", "Actions are due 4 December & reviewed weekly.", "Owner: Jon", "Closing line."])

# --- propose with a fake model: change a date, delete a line, add a line, keep the rest
def fake(msgs):
    return ("[P0] Weekly audit\n[P1] The audit was completed on 27 November. Two findings.\n"
            "[P2] Actions are due 11 December & reviewed weekly.\nOwner: Maria\n[P4] Closing line.")
p = files.propose(str(dx), "move due date, replace owner", fake)
check("plan: one edit", list(p["plan"]["edits"]) == [2])
check("plan: one delete (Owner: Jon)", p["plan"]["deletes"] == [3])
check("plan: one insert", p["plan"]["inserts"] == [{"after": 2, "text": "Owner: Maria"}])
check("after text", p["after"].split("\n") == ["Weekly audit", "The audit was completed on 27 November. Two findings.", "Actions are due 11 December & reviewed weekly.", "Owner: Maria", "Closing line."])

# --- save as copy leaves the original untouched
c = files.save(str(dx), p["plan"], p["sha"], "copy")
check("copy created", c["name"] == "Audit (edited).docx" and Path(c["path"]).exists())
check("original untouched after copy", dx.read_bytes() == orig_bytes)

# --- overwrite keeps a version and produces valid XML
o = files.save(str(dx), p["plan"], p["sha"], "overwrite")
check("backup exists", Path(o["backup"]).exists() and Path(o["backup"]).read_bytes() == orig_bytes)
with zipfile.ZipFile(dx) as z:
    xml_new = z.read("word/document.xml").decode()
    check("image kept", z.read("word/media/image1.png") == b"\x89PNGfake")
try:
    xml.dom.minidom.parseString(xml_new.encode()); check("xml well-formed", True)
except Exception as e:
    check("xml well-formed: %s" % e, False)
check("heading style kept", '<w:pStyle w:val="Heading1"/>' in xml_new and "<w:b/>" in xml_new)
check("untouched paragraph byte-identical (italic runs kept)", "<w:r><w:rPr><w:i/></w:rPr><w:t>Two findings.</w:t></w:r>" in xml_new)
check("field paragraph kept", "<w:instrText>PAGE</w:instrText>" in xml_new)
check("edit applied + escaped", "11 December &amp; reviewed weekly." in xml_new and "4 December" not in xml_new)
check("table cell updated", "Owner: Jon" not in xml_new and "Owner: Maria" in xml_new)
check("root namespaces intact", 'mc:Ignorable="w14"' in xml_new and 'xmlns:w14=' in xml_new)

# --- stale protection
try:
    files.save(str(dx), p["plan"], p["sha"], "overwrite"); check("stale sha refused", False)
except RuntimeError:
    check("stale sha refused", True)

# --- text file with CRLF preserved
t = work / "docs" / "note.txt"
t.write_bytes(b"line one\r\nline two\r\n")
pt = files.propose(str(t), "change two", lambda m: "line one\nline 2")
files.save(str(t), pt["plan"], pt["sha"], "overwrite")
check("CRLF kept in text file", t.read_bytes() == b"line one\r\nline 2\r\n")
check("text backup in .awa-versions", len(list((work / "docs" / ".awa-versions").glob("note.*.txt"))) == 1)

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
