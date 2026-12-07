"""AWA: edit Excel (.xlsx) and PowerPoint (.pptx) files through the real applications (COM automation).

Same safety model as word.py: each request runs in its own private, invisible Office process that is always quit;
files open elsewhere are refused; every cell/paragraph is verified against the text we expect before the first change,
and any mismatch aborts without saving. Never set Application.UserName (Office stores it in the user's own settings).
"""
import os, re

from . import word
from .word import _run, win_path, PS

EXCEL_EXE = "/mnt/c/Program Files/Microsoft Office/root/Office16/EXCEL.EXE"
PPT_EXE = "/mnt/c/Program Files/Microsoft Office/root/Office16/POWERPNT.EXE"


def available(kind):
    return os.path.exists(PS) and os.path.exists(EXCEL_EXE if kind == "xlsx" else PPT_EXE)


def usable_for(path, kind):
    return available(kind) and win_path(path) is not None


# ============================ Excel ============================
XL_PRE = r'''
param([string]$Job)
$ErrorActionPreference = "Stop"
$j = Get-Content -Raw -Encoding UTF8 $Job | ConvertFrom-Json
$xl = $null; $wb = $null
function Done($obj) { [IO.File]::WriteAllText($j.out, (ConvertTo-Json -InputObject $obj -Depth 6 -Compress), (New-Object Text.UTF8Encoding($false))) }
try {
  $xl = New-Object -ComObject Excel.Application
  $xl.Visible = $false; $xl.DisplayAlerts = $false; $xl.AutomationSecurity = 3; $xl.ScreenUpdating = $false
'''
XL_POST = r'''
} catch { Done @{ ok = $false; error = "$($_.Exception.Message)" } }
finally {
  if ($wb) { try { $wb.Close($false) } catch {} }
  if ($xl) { try { $xl.Quit() } catch {} ; [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($xl) }
}
'''

XL_READ = XL_PRE + r'''
  $wb = $xl.Workbooks.Open($j.path, 0, $true)
  $cells = New-Object System.Collections.ArrayList
  $sheets = New-Object System.Collections.ArrayList
  foreach ($ws in $wb.Worksheets) {
    [void]$sheets.Add($ws.Name)
    $prot = [bool]$ws.ProtectContents
    $ur = $ws.UsedRange
    $rows = $ur.Rows.Count; $cols = $ur.Columns.Count
    if ($rows * $cols -gt 200000) { throw "Sheet '$($ws.Name)' is too large to read in one go." }
    $f = $ur.Formula; $v = $ur.Value2
    $r0 = $ur.Row; $c0 = $ur.Column
    $mixedMerge = ($ur.MergeCells -ne $false)
    for ($i = 1; $i -le $rows; $i++) {
      for ($k = 1; $k -le $cols; $k++) {
        if ($rows -eq 1 -and $cols -eq 1) { $ft = "$f"; $vt = "$v" } else { $ft = "$($f[$i,$k])"; $vt = "$($v[$i,$k])" }
        if ($ft -eq "") { continue }
        $locked = $prot
        if ($mixedMerge -and -not $locked) {
          $cell = $ws.Cells.Item($r0 + $i - 1, $c0 + $k - 1)
          if ($cell.MergeCells -and ($cell.Address() -ne $cell.MergeArea.Cells.Item(1,1).Address())) { $locked = $true }
        }
        [void]$cells.Add([pscustomobject]@{ s = $ws.Name; r = $r0 + $i - 1; c = $c0 + $k - 1; f = $ft; v = $vt; isf = $ft.StartsWith("="); locked = [bool]$locked })
        if ($cells.Count -gt 20000) { throw "This workbook has too many filled cells to read in one go." }
      }
    }
  }
  Done @{ ok = $true; sheets = @($sheets); cells = @($cells) }
''' + XL_POST

XL_APPLY = XL_PRE + r'''
  $wb = $xl.Workbooks.Open($j.path, 0, $false)
  if ($wb.ReadOnly) { throw "This file is open in Excel (or locked). Close it there first, then try again." }
  $ops = @($j.ops)
  foreach ($o in $ops) {   # verify everything first; change nothing if any cell differs from what was proposed
    $ws = $wb.Worksheets.Item($o.s)
    if ($ws.ProtectContents) { throw "Sheet '$($o.s)' is protected, so it can't be changed." }
    $cell = $ws.Cells.Item([int]$o.r, [int]$o.c)
    if ("$($cell.Formula)" -cne $o.old) { throw "Cell $($o.s)!$($cell.Address($false,$false)) changed since the proposal. Nothing was changed." }
  }
  foreach ($o in $ops) {
    $ws = $wb.Worksheets.Item($o.s)
    $cell = $ws.Cells.Item([int]$o.r, [int]$o.c)
    $cell.Formula = $o.new
    if ([bool]$j.mark) {
      $cell.Interior.Color = 13431551
      $note = "Was: " + $(if ($o.old -eq "") { "(empty)" } else { $o.old }) + "`nNow: " + $o.new
      if ($cell.Comment -ne $null) { $cell.Comment.Text($cell.Comment.Text() + "`n" + $note) | Out-Null } else { [void]$cell.AddComment($note); $cell.Comment.Visible = $false }
    }
  }
  $wb.Save()
  Done @{ ok = $true; changed = $ops.Count }
''' + XL_POST


def col_letters(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def col_number(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def excel_read(path):
    wp = win_path(path)
    if not wp:
        raise RuntimeError("Excel can't reach that file.")
    res = _run(XL_READ, {"path": wp}, timeout=240)
    cells = res.get("cells") or []
    cells = cells if isinstance(cells, list) else [cells]
    sheets = res.get("sheets") or []
    sheets = sheets if isinstance(sheets, list) else [sheets]
    return sheets, cells


_CELL_LINE = re.compile(r"^\s*\[(?:(.+?)!)?([A-Za-z]{1,3}[0-9]{1,7})\]\s?(.*)$")


def excel_prompt(sheets, cells):
    lines = []
    for c in cells:
        addr = "%s!%s%d" % (c["s"], col_letters(c["c"]), c["r"])
        extra = "   (formula; currently %s)" % c["v"] if c["isf"] else ""
        lines.append("[%s] %s%s" % (addr, c["f"], extra))
    return "\n".join(lines)


def excel_plan(sheets, cells, reply):
    """Parses the model's reply into operations. Cells that already hold a formula are flagged: they are only
    changed if the user explicitly allows it when accepting."""
    by = {(c["s"], c["r"], c["c"]): c for c in cells}
    ops, skipped = [], []
    for line in reply.replace("\r", "").split("\n"):
        m = _CELL_LINE.match(line)
        if not m:
            continue
        sheet = m.group(1) or (sheets[0] if sheets else "")
        if sheet not in sheets:
            skipped.append("%s (no such sheet)" % line.strip()[:40])
            continue
        col, row = re.match(r"([A-Za-z]+)(\d+)", m.group(2)).groups()
        key = (sheet, int(row), col_number(col))
        new = re.sub(r"\s{3,}\(formula; currently .*\)\s*$", "", m.group(3)).rstrip()
        old = by.get(key)
        if old and old["locked"]:
            skipped.append("%s!%s (protected or merged)" % (sheet, m.group(2).upper()))
            continue
        oldtxt = old["f"] if old else ""
        if new == oldtxt:
            continue
        ops.append({"s": sheet, "r": key[1], "c": key[2], "old": oldtxt, "new": new,
                    "formula_overwrite": bool(old and old["isf"]), "addr": "%s!%s%d" % (sheet, col_letters(key[2]), key[1])})
    return ops, skipped


# ============================ PowerPoint ============================
PP_PRE = r'''
param([string]$Job)
$ErrorActionPreference = "Stop"
$j = Get-Content -Raw -Encoding UTF8 $Job | ConvertFrom-Json
$pp = $null; $pres = $null
function Done($obj) { [IO.File]::WriteAllText($j.out, (ConvertTo-Json -InputObject $obj -Depth 6 -Compress), (New-Object Text.UTF8Encoding($false))) }
function Clean($t) { return $t.TrimEnd([char]13, [char]11, [char]10) }
try {
  $pp = New-Object -ComObject PowerPoint.Application
'''
PP_POST = r'''
} catch { Done @{ ok = $false; error = "$($_.Exception.Message)" } }
finally {
  if ($pres) { try { $pres.Close() } catch {} }
  if ($pp) { try { $pp.Quit() } catch {} ; [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($pp) }
}
'''

PP_READ = PP_PRE + r'''
  $pres = $pp.Presentations.Open($j.path, -1, 0, 0)
  $items = New-Object System.Collections.ArrayList
  $si = 0
  foreach ($slide in $pres.Slides) {
    $si++
    $shi = 0
    foreach ($shape in $slide.Shapes) {
      $shi++
      if ($shape.HasTextFrame -and $shape.TextFrame.HasText -and -not $shape.HasTable) {
        $tr = $shape.TextFrame.TextRange
        for ($k = 1; $k -le $tr.Paragraphs().Count; $k++) {
          $t = Clean $tr.Paragraphs($k).Text
          if ($t.Trim()) { [void]$items.Add([pscustomobject]@{ slide = $si; shape = $shi; para = $k; kind = "slide"; text = $t }) }
        }
      }
    }
    $shi = 0
    foreach ($shape in $slide.NotesPage.Shapes) {
      $shi++
      if ($shape.PlaceholderFormat.Type -eq 2 -and $shape.HasTextFrame -and $shape.TextFrame.HasText) {
        $tr = $shape.TextFrame.TextRange
        for ($k = 1; $k -le $tr.Paragraphs().Count; $k++) {
          $t = Clean $tr.Paragraphs($k).Text
          if ($t.Trim()) { [void]$items.Add([pscustomobject]@{ slide = $si; shape = $shi; para = $k; kind = "notes"; text = $t }) }
        }
      }
    }
  }
  Done @{ ok = $true; items = @($items) }
''' + PP_POST

PP_APPLY = PP_PRE + r'''
  $pres = $pp.Presentations.Open($j.path, 0, 0, 0)
  if ($pres.ReadOnly) { throw "This file is open in PowerPoint (or locked). Close it there first, then try again." }
  $ops = @($j.ops)
  function GetPara($o) {
    $slide = $pres.Slides.Item([int]$o.slide)
    $shape = if ($o.kind -eq "notes") { $slide.NotesPage.Shapes.Item([int]$o.shape) } else { $slide.Shapes.Item([int]$o.shape) }
    return $shape.TextFrame.TextRange.Paragraphs([int]$o.para)
  }
  foreach ($o in $ops) {   # verify first
    $p = GetPara $o
    if ((Clean $p.Text) -cne $o.old) { throw "Slide $($o.slide) changed since the proposal. Nothing was changed." }
  }
  $commented = @{}
  foreach ($o in $ops) {
    $p = GetPara $o
    foreach ($e in (@($o.edits) | Sort-Object { [int]$_.start } -Descending)) {
      $s = [int]$e.start; $len = [int]$e.end - [int]$e.start
      if ($len -gt 0) { $p.Characters($s + 1, $len).Text = $e.text }
      elseif ($s -eq 0) { [void]$p.Characters(1, 1).InsertBefore($e.text) }
      else { [void]$p.Characters($s, 1).InsertAfter($e.text) }
    }
    if ([bool]$j.mark -and $o.kind -eq "slide") {
      try { [void]$pres.Slides.Item([int]$o.slide).Comments.Add(10, 10 + 20 * [int]$o.para, "AWA assistant", "AWA", "Was: " + $o.old + "`nNow: " + $o.new) } catch {}
    }
  }
  $pres.Save()
  Done @{ ok = $true; changed = $ops.Count }
''' + PP_POST


def ppt_read(path):
    wp = win_path(path)
    if not wp:
        raise RuntimeError("PowerPoint can't reach that file.")
    res = _run(PP_READ, {"path": wp}, timeout=240)
    items = res.get("items") or []
    return items if isinstance(items, list) else [items]


_PP_LINE = re.compile(r"^\s*\[([SN])(\d+)\.(\d+)\]\s?(.*)$")


def ppt_prompt(items):
    ids, lines, counter = [], [], {}
    for it in items:
        k = ("S" if it["kind"] == "slide" else "N", it["slide"])
        counter[k] = counter.get(k, 0) + 1
        ids.append("%s%d.%d" % (k[0], k[1], counter[k]))
        lines.append("[%s] %s" % (ids[-1], it["text"]))
    return ids, "\n".join(lines)


def ppt_plan(items, ids, reply):
    by = dict(zip(ids, items))
    ops, ignored = [], 0
    for line in reply.replace("\r", "").split("\n"):
        m = _PP_LINE.match(line)
        if not m:
            if line.strip() and not line.strip().startswith("```"):
                ignored += 1
            continue
        key = "%s%s.%s" % (m.group(1), m.group(2), m.group(3))
        it = by.get(key)
        new = m.group(4).rstrip()
        if not it or new == it["text"]:
            continue
        edits = [{"start": a, "end": b, "text": t} for a, b, t in word._word_edits(it["text"], new)]
        ops.append({"slide": it["slide"], "shape": it["shape"], "para": it["para"], "kind": it["kind"], "old": it["text"], "new": new,
                    "edits": edits, "id": key})
    return ops, ignored


def ppt_apply(path, ops, mark):
    wp = win_path(path)
    if not wp:
        raise RuntimeError("PowerPoint can't reach that file.")
    return _run(PP_APPLY, {"path": wp, "ops": ops, "mark": bool(mark)}, timeout=240)


def excel_apply(path, ops, mark):
    wp = win_path(path)
    if not wp:
        raise RuntimeError("Excel can't reach that file.")
    return _run(XL_APPLY, {"path": wp, "ops": ops, "mark": bool(mark)}, timeout=240)
