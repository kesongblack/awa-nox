"""Live test of the Word engine (needs Microsoft Word on this laptop). Run: python3 test_word.py"""
import os, re, shutil, subprocess, sys, time, zipfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import files, word

if not word.available():
    print("Word not available; skipping"); sys.exit(0)

work = Path("/mnt/c/Users/rocal/AWA-word-test/run")
shutil.rmtree(work, ignore_errors=True)
work.mkdir(parents=True)
files.init(Path.home() / "awa-wordtest-data")
shutil.rmtree(files.DATA, ignore_errors=True)
files.add_folder(str(work))

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
BODY = (
    '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Weekly warehouse audit</w:t></w:r></w:p>'
    '<w:p><w:r><w:t xml:space="preserve">The audit was completed on </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>27 November</w:t></w:r>'
    '<w:r><w:t xml:space="preserve">. Corrective actions are due by </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>4 December</w:t></w:r><w:r><w:t>.</w:t></w:r></w:p>'
    '<w:p><w:r><w:t>Obsolete line to remove.</w:t></w:r></w:p>'
    '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid><w:gridCol w:w="4000"/></w:tblGrid>'
    '<w:tr><w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>Owner: Jon</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    '<w:p><w:r><w:t xml:space="preserve">Page </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    '<w:p><w:r><w:t>Closing line.</w:t></w:r></w:p>')
DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="%s"><w:body>%s<w:sectPr/></w:body></w:document>' % (W, BODY))
CT = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
RELS = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
dx = work / "Audit.docx"
with zipfile.ZipFile(dx, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", CT); z.writestr("_rels/.rels", RELS); z.writestr("word/document.xml", DOC)
orig = dx.read_bytes()

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

def word_procs():
    out = subprocess.run([word.PS, "-NoProfile", "-Command", "@(Get-Process WINWORD -ErrorAction SilentlyContinue).Count"], capture_output=True, text=True, env={}).stdout.strip()
    return int(out or 0)
procs_before = word_procs()

def docxml(p):
    return zipfile.ZipFile(p).read("word/document.xml").decode("utf-8")

# pure logic
check("word-level diff", word._word_edits("due by 4 December.", "due by 11 December.") == [(7, 8, "11")])

# reading through Word
paras = word.read_paragraphs(dx)
texts = [p["text"] for p in paras if not p["locked"]]
check("read: editable paragraphs", texts == ["Weekly warehouse audit", "The audit was completed on 27 November. Corrective actions are due by 4 December.", "Obsolete line to remove.", "Owner: Jon", "Closing line."])
check("read: field paragraph locked", any(p["locked"] and p["text"].startswith("Page") for p in paras))

# propose with a fake model (markers refer to the editable list)
def fake(msgs):
    return ("[P0] Weekly warehouse audit\n"
            "[P1] The audit was completed on 27 November. Corrective actions are due by 11 December.\n"
            "[P3] Owner: Maria\n[P4] Closing line.\nA new final remark.")
p = files.propose(str(dx), "edit", fake)
check("engine is word", p["engine"] == "word" and p["plan"]["engine"] == "word")
check("one paragraph reported untouched", "1 paragraph" in p["note"])
kinds = sorted(o["kind"] for o in p["plan"]["ops"])
check("ops: replaces + a delete + an insert", kinds.count("delete") == 1 and kinds.count("insert") == 1 and kinds.count("replace") >= 2)

# save as a tracked copy
s = files.load_settings(); s["track_changes"] = True; files.save_settings(s)
c = files.save(str(dx), p["plan"], p["sha"], "copy")
check("copy: original untouched", dx.read_bytes() == orig)
x = docxml(c["path"])
check("copy: tracked changes present", "<w:ins " in x and "<w:del " in x and c["tracked"] is True)
check("copy: bold + italic formatting preserved", "<w:b/>" in x and "<w:i/>" in x and "27 November" in x)
check("copy: new date italic", re.search(r"<w:ins [^>]*>.*?<w:i/>.*?11", x, re.S) is not None)
check("copy: field paragraph kept", "PAGE" in x and "fldChar" in x)

# overwrite without tracking
s["track_changes"] = False; files.save_settings(s)
o = files.save(str(dx), p["plan"], p["sha"], "overwrite")
x2 = docxml(dx)
check("overwrite: backup kept", Path(o["backup"]).exists() and Path(o["backup"]).read_bytes() == orig)
plain = re.sub(r"<[^>]+>", "", x2)  # Word splits runs at the edit, so compare the visible text
check("overwrite: clean text, no tracked markup", "<w:ins " not in x2 and "<w:del " not in x2 and "due by 11 December." in plain and "4 December" not in plain)
check("overwrite: deleted line gone, table updated", "Obsolete line" not in plain and "Owner: Maria" in plain and "A new final remark." in plain)
check("overwrite: formatting + field intact", "<w:b/>" in x2 and "<w:i/>" in x2 and "PAGE" in x2)

# regression (a real document failed to save with "no longer matches what was proposed"): text added at the very END of a paragraph is an
# empty-range edit, and an assistant that re-types a paragraph with different trailing spaces must not turn into edits
spaced = work / "Spaced.docx"
SP = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="%s"><w:body>'
      '<w:p><w:r><w:t xml:space="preserve">Item one is open.   </w:t></w:r></w:p>'
      '<w:p><w:r><w:t xml:space="preserve">Item two is open. </w:t></w:r></w:p>'
      '<w:p><w:r><w:t xml:space="preserve">Closing line.</w:t></w:r></w:p><w:sectPr/></w:body></w:document>' % W)
with zipfile.ZipFile(spaced, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", CT); z.writestr("_rels/.rels", RELS); z.writestr("word/document.xml", SP)
def fake_append(msgs):
    lines = msgs[-1]["content"].split("DOCUMENT:\n", 1)[1].split("\n\nINSTRUCTION:", 1)[0].split("\n")
    out = [l.rstrip() + " Submit the report." if "Closing line" in l else l.rstrip() for l in lines]   # the assistant trims trailing spaces everywhere
    return "\n".join(out)
sp = files.propose(str(spaced), "add a sentence at the end", fake_append)
check("a paragraph re-typed without its trailing spaces is not treated as an edit", len(sp["plan"]["ops"]) == 1)
check("text added at the end of a paragraph is a single empty-range edit", sp["plan"]["ops"][0]["start"] == sp["plan"]["ops"][0]["end"] and sp["plan"]["ops"][0]["expect"] == "")
res = files.save(str(spaced), sp["plan"], sp["sha"], "copy", {"mark": False})
copy_text = re.sub(r"<[^>]+>", "", docxml(res["path"]))
check("and it saves (it used to stop with 'no longer matches')", "Closing line. Submit the report." in copy_text and "Item one is open.   " in copy_text)

# a file open in Word is refused
hold = subprocess.Popen([word.PS, "-NoProfile", "-Command",
    "$w=New-Object -ComObject Word.Application;$w.Visible=$false;$d=$w.Documents.Open('%s');Start-Sleep 25;$d.Close($false);$w.Quit()" % word.win_path(dx).replace("'", "''")],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={})
time.sleep(8)
try:
    files.propose(str(dx), "edit", fake); check("open-in-Word refused", False)
except RuntimeError as e:
    check("open-in-Word refused (%s)" % str(e)[:40], "open in Office" in str(e) or "open in Word" in str(e))
hold.wait(timeout=60)
time.sleep(3)
check("no Word processes left behind", word_procs() == procs_before)

shutil.rmtree(work, ignore_errors=True)
shutil.rmtree(files.DATA, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
