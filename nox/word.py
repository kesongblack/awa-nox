"""AWA: edit .docx files through Microsoft Word itself (COM automation via powershell.exe).

Word does the actual editing, so formatting, fields, tables, headers, comments and page setup are handled by Word.
Only the words that changed are touched, and the changes can be shown as tracked changes.

Safety rules baked in:
  * a file that is open in Word is refused (never edited underneath the user);
  * every request runs in its own private, invisible Word process, which is always quit afterwards, so a Word
    window of yours is never touched or closed;
  * every position is verified against the text we expect before the first change; any mismatch aborts without saving;
  * paragraphs with fields, shapes or existing revisions are treated as locked and left alone.
"""
import difflib, json, os, re, subprocess, tempfile, uuid
from pathlib import Path

PS = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
WORD_EXE = ("/mnt/c/Program Files/Microsoft Office/root/Office16/WINWORD.EXE",
            "/mnt/c/Program Files (x86)/Microsoft Office/root/Office16/WINWORD.EXE")
_win_tmp = None


def available():
    return os.path.exists(PS) and any(os.path.exists(p) for p in WORD_EXE)


def win_path(p):
    """Windows form of a file path, or None if Word can't reach it (for example files inside Ubuntu's own disk)."""
    try:
        w = subprocess.run(["wslpath", "-w", str(p)], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return w if re.match(r"^[A-Za-z]:\\", w) else None


def usable_for(p):
    return available() and win_path(p) is not None


def _tmpdir():
    global _win_tmp
    if _win_tmp is None:
        out = subprocess.run([PS, "-NoProfile", "-Command", "[Console]::Out.Write($env:TEMP)"], capture_output=True, text=True, timeout=30, env={}).stdout.strip()
        _win_tmp = subprocess.run(["wslpath", "-u", out], capture_output=True, text=True).stdout.strip()
    d = Path(_win_tmp) / "awa-word"
    d.mkdir(exist_ok=True)
    return d


PREAMBLE = r'''
param([string]$Job)
$ErrorActionPreference = "Stop"
$j = Get-Content -Raw -Encoding UTF8 $Job | ConvertFrom-Json
$w = $null; $d = $null
function Done($obj) { [IO.File]::WriteAllText($j.out, (ConvertTo-Json -InputObject $obj -Depth 6 -Compress), (New-Object Text.UTF8Encoding($false))) }
try {
  # Each COM request gets its own private, invisible Word process, separate from any Word window you have open,
  # so it is always safe to quit it at the end.
  $w = New-Object -ComObject Word.Application
  $w.Visible = $false; $w.DisplayAlerts = 0; $w.AutomationSecurity = 3
'''

READ = PREAMBLE + r'''
  $d = $w.Documents.Open($j.path, $false, $true, $false)
  $items = New-Object System.Collections.ArrayList
  $n = $d.Paragraphs.Count
  for ($i = 1; $i -le $n; $i++) {
    $r = $d.Paragraphs.Item($i).Range
    $t = $r.Text
    $cell = $t.EndsWith("`r" + [char]7)
    $content = if ($cell) { $t.Substring(0, $t.Length - 2) } elseif ($t.EndsWith("`r")) { $t.Substring(0, $t.Length - 1) } else { $t }
    if (-not $content.Trim()) { continue }
    $cend = $r.Start + $content.Length
    $locked = ($content.Length -ne (($r.End - $r.Start) - 1)) -or ($r.Fields.Count -gt 0) -or ($r.InlineShapes.Count -gt 0) -or ($r.Revisions.Count -gt 0)
    [void]$items.Add([pscustomobject]@{ start = $r.Start; cend = $cend; end = $r.End; cell = $cell; text = $content; locked = [bool]$locked })
  }
  Done @{ ok = $true; paras = @($items) }
} catch { Done @{ ok = $false; error = "$($_.Exception.Message)" } }
finally {
  if ($d) { try { $d.Close($false) } catch {} }
  if ($w) { try { $w.Quit() } catch {} ; [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($w) }
}
'''

APPLY = PREAMBLE + r'''
  # Note: never set $w.UserName here. In Office that property is saved into the user's own settings.
  $d = $w.Documents.Open($j.path, $false, $false, $false)
  if ($d.ReadOnly) { throw "This file is open in Word (or locked). Close it there first, then try again." }
  $ops = @($j.ops)
  foreach ($o in $ops) {   # verify everything first; change nothing if any position drifted
    if ($o.expect -ne $null) {
      $got = [string]$d.Range([int]$o.start, [int]$o.end).Text   # (an empty range comes back from Word as $null: compare as text, or "nothing" never equals "")
      $exp = [string]$o.expect
      if ($got -cne $exp) { throw "The document no longer matches what was proposed (position $($o.start)). Nothing was changed." }
    }
  }
  $d.TrackRevisions = [bool]$j.track
  foreach ($o in ($ops | Sort-Object { [int]$_.start } -Descending)) {
    $rg = $d.Range([int]$o.start, [int]$o.end)
    if ($o.kind -eq "replace") { $rg.Text = $o.text }
    elseif ($o.kind -eq "delete") { [void]$rg.Delete() }
    elseif ($o.kind -eq "insert") { $rg.InsertAfter($o.text) }
  }
  $rev = $d.Revisions.Count
  $d.TrackRevisions = $false
  $d.Save()
  Done @{ ok = $true; revisions = $rev }
} catch { Done @{ ok = $false; error = "$($_.Exception.Message)" } }
finally {
  if ($d) { try { $d.Close($false) } catch {} }
  if ($w) { try { $w.Quit() } catch {} ; [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($w) }
}
'''


def is_open_in_word(path):
    """Word keeps a hidden ~$ owner file beside every document it has open."""
    p = Path(path)
    return any(p.name.endswith(f.name[2:]) and len(f.name[2:]) >= len(p.name) - 2 for f in p.parent.glob("~$*"))


def _run(script, job, timeout=180):
    d = _tmpdir()
    tag = uuid.uuid4().hex[:8]
    sp, jp, op = d / ("s-%s.ps1" % tag), d / ("j-%s.json" % tag), d / ("o-%s.json" % tag)
    to_win = lambda p: subprocess.run(["wslpath", "-w", str(p)], capture_output=True, text=True).stdout.strip()
    try:
        sp.write_text(script, encoding="utf-8-sig")
        jp.write_text(json.dumps({**job, "out": to_win(op)}, ensure_ascii=False), encoding="utf-8")
        try:
            subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", to_win(sp), "-Job", to_win(jp)],
                           capture_output=True, timeout=timeout, env={})
        except subprocess.TimeoutExpired:
            raise RuntimeError("Word took too long to respond. If a dialog is open in Word, close it and try again.")
        if not op.exists():
            raise RuntimeError("Word did not return a result. Is Word installed and signed in?")
        res = json.loads(op.read_text(encoding="utf-8"))
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "Word reported an error.")
        return res
    finally:
        for p in (sp, jp, op):
            try:
                p.unlink()
            except OSError:
                pass


def read_paragraphs(path):
    """Non-empty paragraphs as Word sees them: [{start, cend, end, cell, text, locked}] (positions are Word character offsets)."""
    wp = win_path(path)
    if not wp:
        raise RuntimeError("Word can't reach that file.")
    res = _run(READ, {"path": wp})
    paras = res.get("paras") or []
    return paras if isinstance(paras, list) else [paras]


_TOK = re.compile(r"\s+|\w+|[^\w\s]", re.U)


def _word_edits(old, new):
    """Word-level differences between two strings as [(start, end, replacement)] in `old` coordinates."""
    a, b = _TOK.findall(old), _TOK.findall(new)
    offs = [0]
    for t in a:
        offs.append(offs[-1] + len(t))
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            out.append((offs[i1], offs[i2], "".join(b[j1:j2])))
    return out


def build_ops(paras, plan):
    """Turns {edits, deletes, inserts} (keyed by index into the editable paragraph list) into Word operations."""
    edits = {int(k): v for k, v in plan.get("edits", {}).items()}
    deletes = set(int(i) for i in plan.get("deletes", []))
    inserts = {}
    for ins in plan.get("inserts", []):
        inserts.setdefault(int(ins["after"]), []).append(ins["text"])
    for i in list(deletes):  # a paragraph that is both deleted and followed by new text is simply rewritten
        if inserts.get(i):
            edits[i] = inserts[i].pop(0)
            deletes.discard(i)
    ops = []
    for i, p in enumerate(paras):
        s, ce, e = int(p["start"]), int(p["cend"]), int(p["end"])
        if i in deletes:
            ops.append({"kind": "delete", "start": s, "end": ce if p["cell"] else e, "expect": p["text"] if p["cell"] else p["text"] + "\r"})
        elif i in edits and edits[i] != p["text"]:
            for a, b, rep in _word_edits(p["text"], edits[i]):
                ops.append({"kind": "replace", "start": s + a, "end": s + b, "text": rep, "expect": p["text"][a:b]})
        for t in inserts.get(i, []):
            ops.append({"kind": "insert", "start": ce, "end": ce, "text": "\r" + t, "expect": None})
    return ops


def apply_ops(path, ops, track=True):
    wp = win_path(path)
    if not wp:
        raise RuntimeError("Word can't reach that file.")
    return _run(APPLY, {"path": wp, "ops": ops, "track": bool(track)})
