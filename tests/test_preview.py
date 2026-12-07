"""Live test of the Office preview and PDF export (needs Microsoft Word on this laptop). Run: python3 test_preview.py"""
import os, re, shutil, subprocess, sys, time, zipfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import files, word, preview, docreader

if not word.available():
    print("Word not available; skipping"); sys.exit(0)

work = Path("/mnt/c/Users/rocal/AWA-preview-test/run")
shutil.rmtree(work, ignore_errors=True)
work.mkdir(parents=True)
files.init(Path.home() / "awa-previewtest-data")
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


def fake(msgs):
    return ("[P0] Weekly warehouse audit\n"
            "[P1] The audit was completed on 27 November. Corrective actions are due by 11 December.\n"
            "[P3] Owner: Maria\n[P4] Closing line.")
p = files.propose(str(dx), "edit", fake)
before = dx.read_bytes()

pv = preview.preview(str(dx), p["plan"], p["sha"])
check("preview: pictures were made", pv["total"] >= 1 and pv["shown"] >= 1)
img = preview.image_path(pv["id"], 1)
check("preview: page 1 is a real PNG", img.read_bytes()[1:4] == b"PNG" and img.stat().st_size > 2000)
check("preview: your file was not touched", dx.read_bytes() == before == orig)
check("preview: nothing left in Word's temp folder", not list(word._tmpdir().glob("preview-*")))
try:
    preview.image_path("../../etc", 1); bad = False
except (FileNotFoundError, ValueError):
    bad = True
check("preview: path tricks refused", bad)
try:
    preview.image_path(pv["id"], 99); bad = False
except FileNotFoundError:
    bad = True
check("preview: a page that doesn't exist is refused", bad)
try:
    preview.preview(str(dx), p["plan"], "0" * 40); bad = False
except RuntimeError:
    bad = True
check("preview: a stale proposal is refused", bad)

# a PDF of the finished file, as a new file
r = preview.export_pdf(str(dx))
pdf = Path(r["path"])
check("export: a PDF next to the file", pdf.exists() and pdf.suffix == ".pdf" and pdf.read_bytes()[:4] == b"%PDF" and pdf.parent == dx.parent)
r2 = preview.export_pdf(str(dx))
check("export: an existing PDF is never overwritten", r2["name"] != r["name"] and Path(r2["path"]).exists() and pdf.exists())
check("export: the Word file itself is untouched", dx.read_bytes() == orig)
# the clean PDF of an edited-with-tracking copy shows the final text, not the markup
s = files.load_settings(); s["track_changes"] = True; files.save_settings(s)
c = files.save(str(dx), p["plan"], p["sha"], "copy")
r3 = preview.export_pdf(c["path"])
txt = docreader.read(r3["path"], "1-1", data_dir=files.DATA)
t = txt["text"] if isinstance(txt, dict) else str(txt)
check("export: tracked changes are accepted in the PDF (final text, no 'Deleted' marks)", "11 December" in t and "4 December" not in t)
check("no stray Word process", word_procs() == procs_before)
print("\n%d passed, %d failed" % (ok, fail))
shutil.rmtree(work.parent, ignore_errors=True); shutil.rmtree(files.DATA, ignore_errors=True)
sys.exit(1 if fail else 0)
