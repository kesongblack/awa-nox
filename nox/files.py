"""AWA: settings, allowed folders, and safe editing of existing files (.md, .txt, .docx).

Standard library only. Rules that matter:
  * The app can only touch files inside folders listed in Settings ("allowed folders").
  * Nothing is written without a proposal the user accepted; every overwrite first keeps the previous copy in a
    hidden .awa-versions folder next to the file; "save as copy" never touches the original.
  * .docx files are edited paragraph by paragraph inside the zip, so styles, tables, headers and images stay
    exactly as they were. Only paragraphs whose text actually changed are rewritten.
"""
import hashlib, html, json, os, re, shutil, tempfile, time, zipfile
from pathlib import Path

from . import word  # editing .docx through Microsoft Word itself, when it is installed
from . import office  # editing .xlsx / .pptx through Excel / PowerPoint

TEXT_EXT = {".md", ".txt"}
READ_ONLY_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}   # can be read and asked about, never changed
EDITABLE = TEXT_EXT | {".docx", ".xlsx", ".pptx"}
SUPPORTED = EDITABLE | READ_ONLY_EXT
MAX_CHARS = 60000
OFFICE_EXT = {".docx", ".xlsx", ".pptx"}
BLOCKED_PARTS = {".ssh", ".gnupg", ".hermes", ".aws", ".config", ".claude", ".git", "AppData", ".awa-versions"}

DATA = Path.home() / "AWA-data"


def init(data_dir):
    global DATA
    DATA = Path(data_dir)


# ---------- settings ----------
def settings_path():
    return DATA / "settings.json"


def load_settings():
    s = {"folders": [], "ask_overwrite": True, "docx_engine": "auto", "track_changes": True, "upload_dir": "",
         "claude_model": "claude-sonnet-5-5", "claude_effort": "medium", "cloud_auto_until": 0,
         "stt_language": "", "stt_device": "cuda", "keep_recordings": True, "live_transcribe": True, "auto_tasks": True, "nox_change_intro": "describe", "speaker_labels": True, "tts_voice": "af_heart", "tts_speed": 1.0,
         "persona_enabled": True, "persona_name": "Nox", "persona_style": "", "persona_address": "", "persona_notes": ""}
    try:
        s.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = settings_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, settings_path())


def to_linux_path(p):
    """Accepts a Windows path (C:\\Users\\me\\Docs) or a Linux one and returns the Linux form."""
    p = str(p or "").strip().strip('"')
    m = re.match(r"^([A-Za-z]):[\\/]*(.*)$", p)
    if m:
        p = "/mnt/%s/%s" % (m.group(1).lower(), m.group(2).replace("\\", "/"))
    if p.startswith("~"):
        p = str(Path.home()) + p[1:]
    return os.path.normpath(p)


def folder_problem(p, must_exist=True):
    """Why a folder can't be used, or '' if it is fine."""
    path = Path(p)
    home = str(Path.home())
    try:
        if must_exist and not path.is_dir():
            return "That folder doesn't exist (or isn't reachable from Ubuntu)."
        real = str(path.resolve())
    except OSError:
        return "I'm not allowed to read that folder."
    parts = Path(real).parts
    in_mnt = len(parts) >= 3 and parts[1] == "mnt"
    in_home = real.startswith(home + "/")
    if not (in_mnt or in_home):
        return "Only folders under your Windows drives (/mnt/…) or your Ubuntu home can be added."
    if in_mnt and len(parts) < 5:
        return "That folder is too broad. Pick a specific folder, for example Documents or a project folder."
    if real == home:
        return "Your whole home folder is too broad. Pick a folder inside it."
    if any(x in BLOCKED_PARTS for x in parts):
        return "That folder holds settings or credentials, so it can't be added."
    return ""


UPLOAD_EXT = {".docx", ".xlsx", ".pptx", ".md", ".txt"} | READ_ONLY_EXT
MAX_UPLOAD = 25 * 1024 * 1024


def windows_home():
    """Your Windows profile folder as seen from Ubuntu (same user name as in Ubuntu), or None."""
    p = Path("/mnt/c/Users") / Path.home().name
    return p if p.is_dir() else None


def legacy_upload_dir():
    return DATA / "Inbox"


def default_upload_dir():
    """Uploads go to a folder on the Windows side when there is one, because Word, Excel and PowerPoint can only open
    files on a Windows drive. Otherwise they go to <data folder>/Inbox."""
    wh = windows_home()
    return (wh / "AWA-Inbox") if wh else legacy_upload_dir()


def upload_dir():
    """Where uploads from the phone are stored: the folder chosen in Settings, else <data folder>/Inbox."""
    custom = load_settings().get("upload_dir") or ""
    if custom and not folder_problem(custom):
        return Path(custom).resolve()
    d = default_upload_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d.resolve()


def roots():
    out = []
    for f in load_settings()["folders"]:
        try:
            p = Path(f["path"]).resolve()
            if p.is_dir() and not folder_problem(p):
                out.append((f, p))
        except OSError:
            pass
    try:   # the Files (drop) folder, once it exists, so a dropped file can be used in chat
        from . import dropbox
        dp = dropbox.path()
        if dp.is_dir() and all(dp.resolve() != p for _, p in out):
            out.append(({"path": str(dp.resolve()), "label": "Files (drop folder)"}, dp.resolve()))
    except OSError:
        pass
    proj = DATA / "projects"   # repositories cloned from GitHub live here and are always reachable by "Code repository"
    try:
        if proj.is_dir() and all(proj.resolve() != p for _, p in out):
            out.append(({"path": str(proj.resolve()), "label": "Projects (GitHub)"}, proj.resolve()))
    except OSError:
        pass
    try:  # the upload folder is always usable, whether or not it is also in the list above
        up = upload_dir()
        if all(up != p for _, p in out):
            out.append(({"path": str(up), "label": "Uploads"}, up))
        old = legacy_upload_dir()  # files uploaded before the default moved stay reachable
        if old.is_dir() and old.resolve() != up and any(old.iterdir()) and all(old.resolve() != p for _, p in out):
            out.append(({"path": str(old.resolve()), "label": "Earlier uploads"}, old.resolve()))
    except OSError:
        pass
    return out


def set_upload_dir(path, move=True):
    """Relocate uploads. An empty path restores the default. Existing uploads are moved along (name clashes get a number)."""
    old = upload_dir()
    if str(path or "").strip():
        p = to_linux_path(path)
        why = folder_problem(p, must_exist=False)
        if why:
            raise ValueError(why)
        Path(p).mkdir(parents=True, exist_ok=True)
        new = Path(p).resolve()
        value = str(new)
    else:
        new = default_upload_dir()
        new.mkdir(parents=True, exist_ok=True)
        new = new.resolve()
        value = ""
    moved = 0
    if move and new != old and old.is_dir():
        for e in sorted(old.iterdir()):
            dest = new / e.name
            n = 1
            while dest.exists():
                n += 1
                dest = new / ("%s (%d)%s" % (e.stem, n, e.suffix) if e.is_file() else "%s (%d)" % (e.name, n))
            shutil.move(str(e), str(dest))
            moved += 1
    s = load_settings()
    s["upload_dir"] = value
    save_settings(s)
    return {"upload_dir": str(new), "moved": moved}


def save_upload(name, data, folder=None):
    """Stores an uploaded file in `folder` (or the upload folder) after checking its type, size and content. Returns its path."""
    if len(data) > MAX_UPLOAD:
        raise ValueError("That file is larger than %d MB." % (MAX_UPLOAD // 1024 // 1024))
    base = re.sub(r"[^\w .()\-]", "", Path(str(name or "").replace("\\", "/")).name).strip(" .")
    ext = Path(base).suffix.lower()
    if not base or ext not in UPLOAD_EXT:
        raise ValueError("Only Word, Excel, PowerPoint, text, PDF and picture files can be uploaded.")
    magic = {".pdf": (b"%PDF",), ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".bmp": (b"BM",), ".tif": (b"II*\x00", b"MM\x00*"), ".tiff": (b"II*\x00", b"MM\x00*")}
    if ext in magic and not data.startswith(magic[ext]):
        raise ValueError("That doesn't look like a real %s file." % ext)
    if ext == ".webp" and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise ValueError("That doesn't look like a real .webp file.")
    if ext in (".docx", ".xlsx", ".pptx") and not data.startswith(b"PK\x03\x04"):
        raise ValueError("That doesn't look like a real %s file." % ext)
    if ext in (".md", ".txt") and b"\x00" in data:
        raise ValueError("That doesn't look like a text file.")
    d = Path(folder) if folder else upload_dir()
    d.mkdir(parents=True, exist_ok=True)
    target = d / base
    n = 1
    while target.exists():
        n += 1
        target = d / ("%s (%d)%s" % (Path(base).stem, n, ext))
    target.write_bytes(data)
    return {"path": str(target), "name": target.name, "size": len(data)}


def inside_roots(path):
    """Resolves a path and checks it is inside an allowed folder (symlinks and .. can't escape)."""
    rp = Path(to_linux_path(path)).resolve()
    for _, root in roots():
        if rp == root or root in rp.parents:
            if any(x in BLOCKED_PARTS for x in rp.parts):
                raise PermissionError("That location can't be used.")
            return rp
    raise PermissionError("That file isn't inside one of your allowed folders. Add the folder in Settings first.")


def suggestions():
    """Common Windows folders that exist, offered as one-tap additions."""
    out = []
    users = Path("/mnt/c/Users")
    if users.is_dir():
        for u in users.iterdir():
            if u.name in ("Public", "Default", "Default User", "All Users") or not u.is_dir():
                continue
            for sub in ("Documents", "Desktop", "Downloads"):
                p = u / sub
                try:
                    if p.is_dir() and not folder_problem(p):
                        out.append(str(p))
                except OSError:  # other Windows accounts are not readable from Ubuntu
                    continue
    return out


def add_folder(path):
    p = to_linux_path(path)
    why = folder_problem(p)
    if why:
        raise ValueError(why)
    p = str(Path(p).resolve())
    s = load_settings()
    if any(f["path"] == p for f in s["folders"]):
        return s
    s["folders"].append({"path": p, "label": Path(p).name or p})
    save_settings(s)
    return s


def remove_folder(path):
    s = load_settings()
    s["folders"] = [f for f in s["folders"] if f["path"] != to_linux_path(path)]
    save_settings(s)
    return s


# ---------- browsing ----------
def list_dir(path=""):
    if not path:
        return {"path": "", "parent": None, "dirs": [{"name": f["label"], "path": str(p)} for f, p in roots()], "files": [], "others": 0}
    rp = inside_roots(path)
    dirs, files, others = [], [], 0
    try:
        entries = sorted(rp.iterdir(), key=lambda e: e.name.lower())
    except OSError as e:
        raise PermissionError("Can't read that folder: %s" % e)
    for e in entries:
        if e.name.startswith((".", "~$")):
            continue
        try:
            if e.is_dir():
                dirs.append({"name": e.name, "path": str(e)})
            elif e.suffix.lower() in SUPPORTED:
                st = e.stat()
                files.append({"name": e.name, "path": str(e), "size": st.st_size, "mtime": int(st.st_mtime)})
            else:
                others += 1
        except OSError:
            continue
    is_root = any(rp == root for _, root in roots())
    return {"path": str(rp), "parent": "" if is_root else str(rp.parent), "dirs": dirs, "files": files, "others": others}


# ---------- docx internals ----------
_P = re.compile(r"<w:p(?=[ >/])(?:[^>]*?/>|[^>]*>.*?</w:p>)", re.S)
_T = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|(<w:tab/>)|(<w:br/>)", re.S)
_LOCKED = ("<w:txbxContent", "<mc:AlternateContent", "w:fldChar", "w:fldSimple", "w:instrText")


def _docx_xml(path):
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode("utf-8")


def _paras(xml):
    """Editable paragraphs in document order: [(start, end, text)]. Includes table cells; skips fields/text boxes."""
    out = []
    for m in _P.finditer(xml):
        blk = m.group(0)
        if blk.endswith("/>") and "</w:p>" not in blk:
            continue
        if any(x in blk for x in _LOCKED):
            continue
        text = ""
        for t in _T.finditer(blk):
            text += html.unescape(t.group(1)) if t.group(1) is not None else ("\t" if t.group(2) else " ")
        if text.strip():
            out.append((m.start(), m.end(), text))
    return out


def _run(rpr, text):
    parts = text.split("\t")
    inner = "<w:tab/>".join('<w:t xml:space="preserve">%s</w:t>' % html.escape(p, quote=False) if p else "" for p in parts)
    return "<w:r>%s%s</w:r>" % (rpr, inner)


def _rebuild(blk, text):
    head = re.match(r"<w:p(?:\s[^>]*)?>", blk).group(0)
    ppr = re.search(r"<w:pPr>.*?</w:pPr>|<w:pPr/>", blk, re.S)
    rm = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)?", blk, re.S)
    return head + (ppr.group(0) if ppr else "") + _run((rm.group(1) or "") if rm else "", text) + "</w:p>"


def _new_para(ref_blk, text):
    ppr = re.search(r"<w:pPr>.*?</w:pPr>|<w:pPr/>", ref_blk, re.S)
    rm = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)?", ref_blk, re.S)
    return "<w:p>" + (ppr.group(0) if ppr else "") + _run((rm.group(1) or "") if rm else "", text) + "</w:p>"


def _apply_docx(xml, plan):
    ps = _paras(xml)
    edits = {int(k): v for k, v in plan.get("edits", {}).items()}
    deletes = set(int(i) for i in plan.get("deletes", []))
    inserts = {}
    for ins in plan.get("inserts", []):
        inserts.setdefault(int(ins["after"]), []).append(ins["text"])
    ops = []  # (start, end, replacement); applied from the end so earlier offsets stay valid
    for i, (s, e, text) in enumerate(ps):
        blk = xml[s:e]
        rep = blk
        if i in deletes:
            before, after = xml[:s].rstrip(), xml[e:].lstrip()
            in_cell = after.startswith("</w:tc>") and (before.endswith("</w:tcPr>") or before.endswith("<w:tc>"))
            rep = _rebuild(blk, "") if in_cell else ""
        elif i in edits and edits[i] != text:
            rep = _rebuild(blk, edits[i])
        for t in inserts.get(i, []):
            rep += _new_para(blk, t)
        if rep != blk:
            ops.append((s, e, rep))
    for s, e, rep in sorted(ops, reverse=True):
        xml = xml[:s] + rep + xml[e:]
    return xml


def _write_docx(src, dst, new_xml):
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            data = new_xml.encode("utf-8") if item.filename == "word/document.xml" else zin.read(item.filename)
            zout.writestr(item, data, compress_type=item.compress_type)


# ---------- reading ----------
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_file(path, pages=""):
    """Reads a file from an allowed folder as text. For PDFs, `pages` ("1-40") limits which pages are read."""
    rp = inside_roots(path)
    ext = rp.suffix.lower()
    if ext not in SUPPORTED:
        raise ValueError("This file type can't be opened yet (supported: .md, .txt, .docx, .xlsx, .pptx, .pdf and pictures).")
    if ext in READ_ONLY_EXT:
        from . import docreader
        r = docreader.read(rp, pages, DATA, MAX_CHARS)
        return {"path": str(rp), "name": rp.name, "kind": r["kind"], "text": r["text"], "sha": sha(rp), "note": r["note"], "pages": r["total"], "read_only": True}
    if ext == ".xlsx":
        sheets, cells = office.excel_read(rp)
        return {"path": str(rp), "name": rp.name, "kind": "xlsx", "text": office.excel_prompt(sheets, cells), "sha": sha(rp)}
    if ext == ".pptx":
        items = office.ppt_read(rp)
        out = []  # readable layout for people and for questions: slide text, then that slide's speaker notes
        for n in sorted({it["slide"] for it in items}):
            out.append("Slide %d:" % n)
            out += ["  " + it["text"] for it in items if it["slide"] == n and it["kind"] == "slide"]
            notes = [it["text"] for it in items if it["slide"] == n and it["kind"] == "notes"]
            if notes:
                out.append("Speaker notes for slide %d:" % n)
                out += ["  " + t for t in notes]
        return {"path": str(rp), "name": rp.name, "kind": "pptx", "text": "\n".join(out), "sha": sha(rp)}
    if ext == ".docx":
        text = "\n".join(t for _, _, t in _paras(_docx_xml(rp)))
    else:
        text = rp.read_text(encoding="utf-8", errors="replace")
    return {"path": str(rp), "name": rp.name, "kind": "docx" if ext == ".docx" else "text", "text": text, "sha": sha(rp)}


# ---------- proposing ----------
def _squash(t):
    """Text with runs of spaces and tabs collapsed and the ends trimmed: used only to tell whether the assistant really changed a paragraph."""
    return re.sub(r"[ \t\u00a0]+", " ", t).strip()



SYSTEM = ("You edit work documents for the user. Never add a sentence, commitment, deadline, step or detail the user did not "
          "provide; change only what was asked and keep everything else exactly as it is. Do not invent names, dates or "
          "numbers; if something needed is missing, write [TO CONFIRM: what is missing].")


def propose(path, instruction, llm):
    """llm(messages) -> text. Returns {before, after, kind, plan, sha, name, path}; nothing is written."""
    rp = inside_roots(path)
    ext = rp.suffix.lower()
    if ext in READ_ONLY_EXT:
        raise ValueError("PDFs and pictures can be read and asked about, but not changed. Ask a question about it instead.")
    if ext not in SUPPORTED:
        raise ValueError("This file type can't be edited yet (supported: .md, .txt, .docx, .xlsx, .pptx).")
    digest = sha(rp)
    if ext in OFFICE_EXT and word.is_open_in_word(rp):
        raise RuntimeError("This file is open in Office. Close it there first, so the change is based on the saved file.")
    if ext == ".xlsx":
        if not office.usable_for(rp, "xlsx"):
            raise ValueError("Excel isn't available for this file, so it can't be edited.")
        sheets, cells = office.excel_read(rp)
        listing = office.excel_prompt(sheets, cells)
        if len(listing) > MAX_CHARS:
            raise ValueError("This workbook is large (%d characters of cells). Ask about a smaller part for now." % len(listing))
        user = ("Below are the filled cells of a workbook, one per line, as [Sheet!Cell] content (formulas start with =).\n"
                "Return ONLY the cells that must change or be added, one per line in the same format, with the complete new content of that "
                "cell (a formula must start with =). Do not repeat unchanged cells. Do not change a cell that holds a formula unless the "
                "instruction asks for it. Do not invent numbers or text the user did not give. Output nothing else.\n\n"
                "WORKBOOK:\n%s\n\nINSTRUCTION: %s" % (listing, instruction))
        ops, skipped = office.excel_plan(sheets, cells, llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]))
        fcells = [o["addr"] for o in ops if o["formula_overwrite"]]
        before = "\n".join("%s: %s" % (o["addr"], o["old"] or "(empty)") for o in ops)
        after = "\n".join("%s: %s" % (o["addr"], o["new"]) for o in ops)
        notes = ["Edited through Excel."]
        if fcells:
            notes.append("%d cell(s) already hold a formula and are only changed if you allow it when saving: %s." % (len(fcells), ", ".join(fcells[:6])))
        if skipped:
            notes.append("Left alone: " + "; ".join(skipped[:4]) + ".")
        if not ops:
            notes.append("The assistant proposed no changes.")
        return {"before": before, "after": after, "kind": "xlsx", "plan": {"engine": "excel", "ops": ops}, "sha": digest,
                "name": rp.name, "path": str(rp), "engine": "excel", "formula_cells": fcells, "note": " ".join(notes)}
    if ext == ".pptx":
        if not office.usable_for(rp, "pptx"):
            raise ValueError("PowerPoint isn't available for this file, so it can't be edited.")
        items = office.ppt_read(rp)
        ids, listing = office.ppt_prompt(items)
        if len(listing) > MAX_CHARS:
            raise ValueError("This presentation is large (%d characters of text). Ask about a few slides for now." % len(listing))
        user = ("Below is the text of a presentation, one paragraph per line, each with a marker like [S2.1] (slide text) or [N2.1] "
                "(speaker notes). Return ONLY the paragraphs that must change, each on one line with its marker and its complete new text. "
                "Leave out unchanged paragraphs. Paragraphs can't be added or deleted. Output nothing else.\n\n"
                "PRESENTATION:\n%s\n\nINSTRUCTION: %s" % (listing, instruction))
        ops, ignored = office.ppt_plan(items, ids, llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]))
        before = "\n".join("[%s] %s" % (o["id"], o["old"]) for o in ops)
        after = "\n".join("[%s] %s" % (o["id"], o["new"]) for o in ops)
        notes = ["Edited through PowerPoint."]
        if ignored:
            notes.append("%d extra line(s) were ignored (paragraphs can't be added)." % ignored)
        if not ops:
            notes.append("The assistant proposed no changes.")
        return {"before": before, "after": after, "kind": "pptx", "plan": {"engine": "ppt", "ops": ops}, "sha": digest,
                "name": rp.name, "path": str(rp), "engine": "ppt", "note": " ".join(notes)}
    if ext == ".docx" and word.is_open_in_word(rp):
        raise RuntimeError("This file is open in Word. Close it there first, so the change is based on the saved file.")
    if ext == ".docx":
        use_word = load_settings().get("docx_engine", "auto") != "xml" and word.usable_for(rp)
        locked = 0
        if use_word:
            allp = word.read_paragraphs(rp)
            wparas = [p for p in allp if not p["locked"]]
            locked = len(allp) - len(wparas)
            ps = [(0, 0, p["text"]) for p in wparas]
        else:
            ps = _paras(_docx_xml(rp))
        before = "\n".join(t for _, _, t in ps)
        if len(before) > MAX_CHARS:
            raise ValueError("This document is long (%d characters). Ask about one part of it for now." % len(before))
        marked = "\n".join("[P%d] %s" % (i, t) for i, (_, _, t) in enumerate(ps))
        user = ("Below is a document, one paragraph per line, each starting with a marker like [P3].\n"
                "Return the FULL document in exactly the same format. Keep the [P#] marker on every paragraph you keep or change. "
                "To add a paragraph, write it on its own line with no marker, right after the paragraph it should follow. "
                "To delete a paragraph, leave its line out. Output only the document lines, nothing else.\n\n"
                "DOCUMENT:\n%s\n\nINSTRUCTION: %s" % (marked, instruction))
        reply = llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
        edits, seen, inserts, last = {}, set(), [], None
        for line in reply.replace("\r", "").split("\n"):
            m = re.match(r"^\s*\[P(\d+)\]\s?(.*)$", line)
            if m and int(m.group(1)) < len(ps):
                i = int(m.group(1)); seen.add(i); last = i
                if _squash(m.group(2)) != _squash(ps[i][2]):      # a difference in spacing alone (trailing spaces, tabs) is not an edit
                    edits[i] = m.group(2).rstrip()
            elif line.strip() and not re.match(r"^```", line.strip()):
                inserts.append({"after": last if last is not None else 0, "text": line.strip()})
        if ps and len(seen) < max(1, len(ps) // 2):
            raise RuntimeError("The assistant didn't return the document in the expected form. Try again, or pick the 8B model.")
        deletes = [i for i in range(len(ps)) if i not in seen]
        plan = {"edits": edits, "deletes": deletes, "inserts": inserts}
        if use_word:
            plan = {**plan, "engine": "word", "ops": word.build_ops(wparas, plan)}
        after_lines = []
        for i, (_, _, t) in enumerate(ps):
            if i not in deletes:
                after_lines.append(edits.get(i, t))
            after_lines += [x["text"] for x in inserts if x["after"] == i]
        after = "\n".join(after_lines)
        note = ("Edited through Word. " if use_word else "") + ("%d paragraph(s) with fields, images or tracked changes are left untouched." % locked if locked else "")
        return {"before": before, "after": after, "kind": "docx", "plan": plan, "sha": digest, "name": rp.name, "path": str(rp),
                "engine": "word" if use_word else "xml", "note": note.strip()}
    before = rp.read_text(encoding="utf-8", errors="replace")
    if len(before) > MAX_CHARS:
        raise ValueError("This file is long (%d characters). Ask about one part of it for now." % len(before))
    user = ("CURRENT DOCUMENT:\n<<<\n%s\n>>>\n\nINSTRUCTION: %s\n\nReply with ONLY the complete new document text, "
            "no preface and no code fences." % (before, instruction))
    after = llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]).strip()
    after = re.sub(r"^```[a-z]*\n|\n```$", "", after).strip()
    after = "\n".join(l.rstrip() for l in after.splitlines())
    if before.endswith("\n"):
        after += "\n"
    return {"before": before, "after": after, "kind": "text", "plan": {"text": after}, "sha": digest, "name": rp.name, "path": str(rp)}


# ---------- saving ----------
def _unique_copy(rp):
    n = 0
    while True:
        suffix = " (edited)" if n == 0 else " (edited %d)" % (n + 1)
        c = rp.with_name(rp.stem + suffix + rp.suffix)
        if not c.exists():
            return c
        n += 1


def save(path, plan, digest, mode, opts=None):
    """mode: 'overwrite' (previous copy kept in .awa-versions next to the file) or 'copy' (original untouched).
    opts (Office files): mark = show the changes (tracked changes / highlights / comments) or None for the default;
    allow_formulas = also overwrite Excel cells that already hold a formula."""
    opts = opts or {}
    rp = inside_roots(path)
    if sha(rp) != digest:
        raise RuntimeError("The file changed on disk since the proposal was made. Ask again so the change is based on the current version.")
    ext = rp.suffix.lower()
    if mode not in ("overwrite", "copy"):
        raise ValueError("Unknown save mode.")
    if ext in OFFICE_EXT and word.is_open_in_word(rp):
        raise RuntimeError("This file is open in Office. Close it there first, then try again.")
    target = rp if mode == "overwrite" else _unique_copy(rp)
    backup = None
    engine = plan.get("engine")
    if engine in ("word", "excel", "ppt"):
        # The application makes the change itself. For an overwrite the previous version is copied aside first;
        # for a copy the original is never opened for writing at all.
        mark = opts.get("mark")
        if mark is None:
            mark = bool(load_settings().get("track_changes", True))
        mark = bool(mark)
        ops = plan["ops"]
        if engine == "excel":
            ops = [o for o in ops if not o["formula_overwrite"] or opts.get("allow_formulas")]
            if not ops:
                raise ValueError("Nothing to change: the proposed changes only overwrite formulas, and that wasn't allowed.")
        elif not ops:
            raise ValueError("Nothing to change: the assistant proposed no changes.")
        try:
            if mode == "overwrite":
                vdir = rp.parent / ".awa-versions"
                vdir.mkdir(exist_ok=True)
                backup = vdir / ("%s.%s%s" % (rp.stem, time.strftime("%Y%m%d-%H%M%S"), rp.suffix))
                shutil.copy2(rp, backup)
            else:
                shutil.copy2(rp, target)
            if engine == "word":
                r = word.apply_ops(target, ops, mark)
            elif engine == "excel":
                r = office.excel_apply(target, ops, mark)
            else:
                r = office.ppt_apply(target, ops, mark)
        except Exception:
            if mode == "copy" and target.exists():
                target.unlink()
            if backup and backup.exists():
                backup.unlink()  # nothing was changed, so there is nothing to keep
            raise
        return {"path": str(target), "name": target.name, "mode": mode, "backup": str(backup) if backup else "",
                "engine": engine, "tracked": mark, "marked": mark, "revisions": r.get("revisions", r.get("changed", 0))}
    fd, tmp = tempfile.mkstemp(dir=str(rp.parent), prefix=".awa-", suffix=".tmp")
    os.close(fd)
    try:
        if ext == ".docx":
            _write_docx(rp, tmp, _apply_docx(_docx_xml(rp), plan))
        else:
            raw = rp.read_bytes()
            nl = "\r\n" if b"\r\n" in raw else "\n"
            Path(tmp).write_bytes(plan["text"].replace("\r\n", "\n").replace("\n", nl).encode("utf-8"))
        try:
            shutil.copymode(rp, tmp)  # the temp file is created private; keep the original's permissions
        except OSError:
            pass
        if mode == "overwrite":
            vdir = rp.parent / ".awa-versions"
            vdir.mkdir(exist_ok=True)
            backup = vdir / ("%s.%s%s" % (rp.stem, time.strftime("%Y%m%d-%H%M%S"), rp.suffix))
            shutil.copy2(rp, backup)
        os.replace(tmp, target)
    except PermissionError:
        raise RuntimeError("Windows won't let me write that file. If it's open in Word, close it and try again.")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return {"path": str(target), "name": target.name, "mode": mode, "backup": str(backup) if backup else ""}
