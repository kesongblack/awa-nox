"""Live test of the Excel and PowerPoint engines (needs Microsoft Office). Run: python3 test_office.py"""
import json, os, shutil, subprocess, sys, time, uuid
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import files, office, word

if not (office.available("xlsx") and office.available("pptx")):
    print("Excel/PowerPoint not available; skipping"); sys.exit(0)

work = Path("/mnt/c/Users/rocal/AWA-office-test/run")
shutil.rmtree(work, ignore_errors=True)
work.mkdir(parents=True)
files.init(Path.home() / "awa-officetest-data")
shutil.rmtree(files.DATA, ignore_errors=True)
files.add_folder(str(work))
W = lambda p: word.win_path(p)


def ps(script):
    """Runs a PowerShell snippet on Windows, returns stdout."""
    f = word._tmpdir() / ("t-%s.ps1" % uuid.uuid4().hex[:6])
    f.write_text(script, encoding="utf-8-sig")
    try:
        return subprocess.run([word.PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", word.win_path(f)], capture_output=True, text=True, timeout=240, env={}).stdout.strip()
    finally:
        f.unlink()


def procs(name):
    return int(ps("@(Get-Process %s -ErrorAction SilentlyContinue).Count" % name) or 0)

before_x, before_p = procs("EXCEL"), procs("POWERPNT")
ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

# ---------------- Excel ----------------
xp = work / "Budget.xlsx"
ps(r'''
$xl = New-Object -ComObject Excel.Application; $xl.Visible = $false; $xl.DisplayAlerts = $false
$wb = $xl.Workbooks.Add(); $ws = $wb.Worksheets.Item(1); $ws.Name = "Budget"
$ws.Range("A1").Value2 = "Item"; $ws.Range("B1").Value2 = "Q3"; $ws.Range("A1:B1").Font.Bold = $true
$ws.Range("A2").Value2 = "Rent"; $ws.Range("B2").Value2 = 1200
$ws.Range("A3").Value2 = "Supplies"; $ws.Range("B3").Value2 = 300
$ws.Range("A4").Value2 = "Total"; $ws.Range("B4").Formula = "=SUM(B2:B3)"
$ws.Range("B2:B4").NumberFormat = "#,##0.00"
$wb.SaveAs("%s", 51); $wb.Close($false); $xl.Quit()
''' % W(xp))
orig_x = xp.read_bytes()

def xl_state(path):
    out = ps(r'''
$xl = New-Object -ComObject Excel.Application; $xl.Visible = $false; $xl.DisplayAlerts = $false
$wb = $xl.Workbooks.Open("%s", 0, $true); $ws = $wb.Worksheets.Item("Budget")
$o = @{ b3 = "$($ws.Range('B3').Value2)"; b3fmt = $ws.Range('B3').NumberFormat; b3fill = [int]$ws.Range('B3').Interior.Color
        b3note = $(if ($ws.Range('B3').Comment) { $ws.Range('B3').Comment.Text() } else { "" })
        b4 = $ws.Range('B4').Formula; b5 = $ws.Range('B5').Formula; a1bold = [bool]$ws.Range('A1').Font.Bold }
[Console]::Out.Write((ConvertTo-Json -InputObject $o -Compress))
$wb.Close($false); $xl.Quit()
''' % W(path))
    return json.loads(out)

assert xl_state(xp)["b3"] == "300"

def fake_x(msgs):
    return "[Budget!B3] 450\n[Budget!B5] =B2+B3\n[Budget!B4] =B2"
p = files.propose(str(xp), "bump supplies, add a subtotal", fake_x)
from nox import preview
_xb = xp.read_bytes()
_pv = preview.preview(str(xp), p["plan"], p["sha"])
check("excel preview: pictures made, file untouched", _pv["shown"] >= 1 and preview.image_path(_pv["id"], 1).read_bytes()[1:4] == b"PNG" and xp.read_bytes() == _xb)
_ex = preview.export_pdf(str(xp))
check("excel export: a PDF next to the workbook, workbook untouched", Path(_ex["path"]).read_bytes()[:4] == b"%PDF" and xp.read_bytes() == _xb)
check("excel: engine + ops", p["engine"] == "excel" and len(p["plan"]["ops"]) == 3)
check("excel: formula cell flagged", p["formula_cells"] == ["Budget!B4"])
check("excel: diff text", "Budget!B3: 300" in p["before"] and "Budget!B5: (empty)" in p["before"] and "Budget!B3: 450" in p["after"])

c = files.save(str(xp), p["plan"], p["sha"], "copy", {"mark": True, "allow_formulas": False})
check("excel copy: original untouched", xp.read_bytes() == orig_x)
s = xl_state(c["path"])
check("excel copy: value changed, number format kept", s["b3"] == "450" and s["b3fmt"] == "#,##0.00")
check("excel copy: new formula in empty cell", s["b5"] == "=B2+B3")
check("excel copy: existing formula NOT overwritten", s["b4"] == "=SUM(B2:B3)")
check("excel copy: header bold kept", s["a1bold"] is True)
check("excel copy: change marked (highlight + was/now note)", s["b3fill"] == 13431551 and "Was: 300" in s["b3note"] and "Now: 450" in s["b3note"])

o = files.save(str(xp), p["plan"], p["sha"], "overwrite", {"mark": False, "allow_formulas": True})
s2 = xl_state(xp)
check("excel overwrite: clean (no highlight, no note)", s2["b3"] == "450" and s2["b3fill"] != 13431551 and s2["b3note"] == "")
check("excel overwrite: formula overwritten when allowed", s2["b4"] == "=B2")
check("excel overwrite: backup kept", Path(o["backup"]).exists() and Path(o["backup"]).read_bytes() == orig_x)

try:
    files.save(str(xp), p["plan"], p["sha"], "copy", {})
    check("excel: stale file refused", False)
except RuntimeError:
    check("excel: stale file refused", True)

only_formula = {"engine": "excel", "ops": [dict(p["plan"]["ops"][2])]}
only_formula["ops"][0]["formula_overwrite"] = True
q = files.propose(str(xp), "x", lambda m: "[Budget!B4] =B3")
try:
    files.save(str(xp), q["plan"], q["sha"], "copy", {"allow_formulas": False}); check("excel: formula-only change refused unless allowed", False)
except ValueError:
    check("excel: formula-only change refused unless allowed", True)

# ---------------- PowerPoint ----------------
pp = work / "Deck.pptx"
ps(r'''
$app = New-Object -ComObject PowerPoint.Application
$pres = $app.Presentations.Add(0)
$s = $pres.Slides.Add(1, 11)
$s.Shapes.Item(1).TextFrame.TextRange.Text = "Weekly warehouse audit"
$tb = $s.Shapes.AddTextbox(1, 50, 200, 600, 100)
$tb.TextFrame.TextRange.Text = "Completed on 27 November" + [char]13 + "Actions due 4 December"
$tb.TextFrame.TextRange.Paragraphs(2).Characters(1, 7).Font.Bold = -1
$s.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text = "Remind Jon about the deadline"
$pres.SaveAs("%s", 24); $pres.Close(); $app.Quit()
''' % W(pp))
orig_p = pp.read_bytes()

def pp_state(path):
    out = ps(r'''
$app = New-Object -ComObject PowerPoint.Application
$pres = $app.Presentations.Open("%s", -1, 0, 0)
$s = $pres.Slides.Item(1)
$para = $s.Shapes.Item(2).TextFrame.TextRange.Paragraphs(2)
$o = @{ title = $s.Shapes.Item(1).TextFrame.TextRange.Text; p1 = ($s.Shapes.Item(2).TextFrame.TextRange.Paragraphs(1).Text).TrimEnd([char]13)
        p2 = $para.Text; firstBold = [int]$para.Characters(1,1).Font.Bold; lastBold = [int]$para.Characters($para.Length,1).Font.Bold
        notes = $s.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text; comments = $s.Comments.Count }
[Console]::Out.Write((ConvertTo-Json -InputObject $o -Compress))
$pres.Close(); $app.Quit()
''' % W(path))
    return json.loads(out)

def fake_p(msgs):
    return "[S1.3] Actions due 11 December\n[N1.1] Remind Maria about the deadline\nA stray extra line"
pr = files.propose(str(pp), "move deadline", fake_p)
_pb = pp.read_bytes()
_pv = preview.preview(str(pp), pr["plan"], pr["sha"])
check("powerpoint preview: pictures made, file untouched", _pv["shown"] >= 1 and preview.image_path(_pv["id"], 1).read_bytes()[1:4] == b"PNG" and pp.read_bytes() == _pb)
_ex = preview.export_pdf(str(pp))
check("powerpoint export: a PDF next to the deck, deck untouched", Path(_ex["path"]).read_bytes()[:4] == b"%PDF" and pp.read_bytes() == _pb)
check("pptx: engine + two changes", pr["engine"] == "ppt" and len(pr["plan"]["ops"]) == 2)
check("pptx: extra line ignored with a note", "ignored" in pr["note"])

c2 = files.save(str(pp), pr["plan"], pr["sha"], "copy", {"mark": True})
check("pptx copy: original untouched", pp.read_bytes() == orig_p)
t = pp_state(c2["path"])
check("pptx copy: text changed", t["p2"].strip() == "Actions due 11 December" and t["notes"].strip() == "Remind Maria about the deadline")
check("pptx copy: other text untouched", t["title"] == "Weekly warehouse audit" and t["p1"] == "Completed on 27 November")
check("pptx copy: bold formatting kept on the first word, not the rest", t["firstBold"] == -1 and t["lastBold"] == 0)
check("pptx copy: change comment added", t["comments"] >= 1)

o2 = files.save(str(pp), pr["plan"], pr["sha"], "overwrite", {"mark": False})
t2 = pp_state(pp)
check("pptx overwrite: clean (no comments) + text changed", t2["comments"] == 0 and t2["p2"].strip() == "Actions due 11 December")
check("pptx overwrite: backup kept", Path(o2["backup"]).exists() and Path(o2["backup"]).read_bytes() == orig_p)

# open file refused: Excel owner file exists while the workbook is open
hold = subprocess.Popen([word.PS, "-NoProfile", "-Command",
    "$x=New-Object -ComObject Excel.Application;$x.Visible=$false;$wb=$x.Workbooks.Open('%s');Start-Sleep 25;$wb.Close($false);$x.Quit()" % W(xp)],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={})
time.sleep(8)
try:
    files.propose(str(xp), "x", lambda m: ""); check("excel: open file refused", False)
except RuntimeError as e:
    check("excel: open file refused", "open in Office" in str(e))
hold.wait(timeout=60)
for _ in range(15):  # Office can take a few seconds to finish exiting after Quit
    if (procs("EXCEL"), procs("POWERPNT")) == (before_x, before_p):
        break
    time.sleep(2)
check("no Excel/PowerPoint processes left behind", (procs("EXCEL"), procs("POWERPNT")) == (before_x, before_p))

shutil.rmtree(work.parent, ignore_errors=True)
shutil.rmtree(files.DATA, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
