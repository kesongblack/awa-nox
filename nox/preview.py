"""AWA: see what an Office change will look like, and make a PDF of a Word/Excel/PowerPoint file.

* preview(): the proposed change is applied to a TEMPORARY COPY (your file is never opened for writing), the copy is turned into a PDF by the
  real Office application (Word shows tracked changes), and the first pages are drawn as pictures you can look at before you accept.
* export_pdf(): the finished file is turned into a PDF next to it, as a NEW file (an existing PDF is never overwritten). The PDF is made from
  a temporary copy with the tracked changes accepted, so it shows the clean final text.
Each Office request runs in its own private, invisible process (see word.py), and everything temporary is deleted afterwards.
"""
import os, re, shutil, time, uuid
from pathlib import Path

from . import docreader, files, office, word
from .word import _run, win_path

KINDS = {".docx": "word", ".xlsx": "excel", ".pptx": "ppt"}
MAX_SHOWN = 8
KEEP_SECONDS = 2 * 3600

EXPORT = r'''
param([string]$Job)
$ErrorActionPreference = "Stop"
$j = Get-Content -Raw -Encoding UTF8 $Job | ConvertFrom-Json
$app = $null; $doc = $null
function Done($obj) { [IO.File]::WriteAllText($j.out, (ConvertTo-Json -InputObject $obj -Depth 4 -Compress), (New-Object Text.UTF8Encoding($false))) }
try {
  if ($j.kind -eq "word") {
    $app = New-Object -ComObject Word.Application
    $app.Visible = $false; $app.DisplayAlerts = 0; $app.AutomationSecurity = 3
    $doc = $app.Documents.Open($j.path, $false, $false, $false)
    if ([bool]$j.clean) { $doc.TrackRevisions = $false; if ($doc.Revisions.Count -gt 0) { $doc.Revisions.AcceptAll() } }
    $item = if ([bool]$j.clean) { 0 } else { 7 }     # 7 = with markup (tracked changes visible), 0 = the document as it reads
    $doc.ExportAsFixedFormat($j.pdf, 17, $false, 0, 0, 0, 0, $item)
  } elseif ($j.kind -eq "excel") {
    $app = New-Object -ComObject Excel.Application
    $app.Visible = $false; $app.DisplayAlerts = $false; $app.AutomationSecurity = 3
    $doc = $app.Workbooks.Open($j.path, 0, $false)
    $doc.ExportAsFixedFormat(0, $j.pdf)
  } else {
    $app = New-Object -ComObject PowerPoint.Application
    $doc = $app.Presentations.Open($j.path, 0, 0, 0)
    $doc.SaveAs($j.pdf, 32)
  }
  Done @{ ok = $true }
} catch { Done @{ ok = $false; error = "$($_.Exception.Message)" } }
finally {
  if ($doc) { try { if ($j.kind -eq "word") { $doc.Close($false) } elseif ($j.kind -eq "excel") { $doc.Close($false) } else { $doc.Close() } } catch {} }
  if ($app) { try { $app.Quit() } catch {} ; [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($app) }
}
'''


def cache_dir():
    d = files.DATA / "cache" / "preview"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sweep():
    now = time.time()
    for d in cache_dir().iterdir():
        try:
            if now - d.stat().st_mtime > KEEP_SECONDS:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    try:
        for d in word._tmpdir().glob("preview-*"):
            if now - d.stat().st_mtime > KEEP_SECONDS:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def kind_of(path):
    k = KINDS.get(Path(path).suffix.lower())
    if not k:
        raise ValueError("A preview is only available for Word, Excel and PowerPoint files.")
    if not (word.available() if k == "word" else office.available("xlsx" if k == "excel" else "pptx")):
        raise ValueError("Microsoft %s isn't available on this laptop." % {"word": "Word", "excel": "Excel", "ppt": "PowerPoint"}[k])
    return k


def _to_pdf(copy, kind, clean):
    pdf = copy.with_suffix(".pdf")
    wp, wpdf = win_path(copy), win_path(pdf.parent)
    if not wp or not wpdf:
        raise RuntimeError("Office can't reach that file.")
    _run(EXPORT, {"kind": kind, "path": wp, "pdf": wpdf.rstrip("\\") + "\\" + pdf.name, "clean": bool(clean)}, timeout=300)
    if not pdf.exists():
        raise RuntimeError("Office did not make the PDF.")
    return pdf


def _apply(copy, kind, plan, mark, allow_formulas):
    ops = plan["ops"]
    if kind == "excel":
        ops = [o for o in ops if not o["formula_overwrite"] or allow_formulas]
    if not ops:
        raise ValueError("Nothing to preview: the assistant proposed no changes.")
    if kind == "word":
        word.apply_ops(copy, ops, mark)
    elif kind == "excel":
        office.excel_apply(copy, ops, mark)
    else:
        office.ppt_apply(copy, ops, mark)


def preview(path, plan, digest, mark=True, allow_formulas=False):
    """Returns {id, total, shown}: page pictures are in cache/preview/<id>/p<n>.png."""
    rp = files.inside_roots(path)
    kind = kind_of(rp)
    if files.sha(rp) != digest:
        raise RuntimeError("The file changed on disk since the proposal was made. Ask again so the preview matches the current version.")
    if word.is_open_in_word(rp):
        raise RuntimeError("This file is open in Office. Close it there first.")
    if plan.get("engine") not in ("word", "excel", "ppt"):
        raise ValueError("A picture preview is only available for changes made through Word, Excel or PowerPoint.")
    _sweep()
    pid = uuid.uuid4().hex[:12]
    work = word._tmpdir() / ("preview-" + pid)
    work.mkdir(parents=True)
    try:
        copy = work / rp.name
        shutil.copy2(rp, copy)
        _apply(copy, kind, plan, bool(mark), allow_formulas)
        pdf = _to_pdf(copy, kind, clean=False)
        out = cache_dir() / pid
        out.mkdir()
        info = docreader.render(pdf, out, MAX_SHOWN)
        return {"id": pid, "total": info["pages"], "shown": len(info["files"])}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def image_path(pid, n):
    pid = re.sub(r"[^a-f0-9]", "", str(pid or ""))
    n = int(n)
    p = cache_dir() / pid / ("p%d.png" % n)
    if not pid or n < 1 or not p.is_file():
        raise FileNotFoundError("preview page")
    return p


def export_pdf(path):
    """A PDF of the finished file, saved next to it under a free name. Returns {path, name}."""
    rp = files.inside_roots(path)
    kind = kind_of(rp)
    if word.is_open_in_word(rp):
        raise RuntimeError("This file is open in Office. Close it there first, so the PDF matches the saved file.")
    _sweep()
    work = word._tmpdir() / ("preview-" + uuid.uuid4().hex[:12])
    work.mkdir(parents=True)
    try:
        copy = work / rp.name
        shutil.copy2(rp, copy)
        pdf = _to_pdf(copy, kind, clean=True)
        target = rp.with_suffix(".pdf")
        n = 1
        while target.exists():
            n += 1
            target = rp.with_name("%s (%d).pdf" % (rp.stem, n))
        shutil.copy2(pdf, target)
        return {"path": str(target), "name": target.name}
    finally:
        shutil.rmtree(work, ignore_errors=True)
