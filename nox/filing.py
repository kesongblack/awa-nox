"""New documents also get a Word copy in the Files folder, under <workspace> / <topic>. Meeting transcripts, minutes and action items
go one folder further, named after the meeting. The app's own document stays the master: when it changes (an edit, speaker names added
after transcription) the copy is refreshed, unless you changed, moved or deleted the copy, which is then left alone. Documents that
existed before are not filed. The recording, when it is kept, is copied beside its transcript. Copies of local-only documents, and all
meeting copies, are treated as local-only. Filing never stops a document from being saved."""
import hashlib, io, json, os, re, shutil, threading, zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import dropbox
from . import files

PREFIXES = ("Meeting - ", "Minutes - ", "Action items - ")
LOCAL_MARK = b"nox:local-only"     # kept in the Word file itself, so a copy you move or rename is still known
RECORD = "filed.json"     # in the workspace's data folder: which copy belongs to which document, and what was written
_lock = threading.Lock()


def is_meeting_doc(name):
    return str(name).startswith(PREFIXES)


def meeting_title(name):
    """"Minutes - PDMS Meeting 2026-12-10 - 2" -> "PDMS Meeting": the transcript, its minutes and action items share a folder."""
    t = next((name[len(p):] for p in PREFIXES if name.startswith(p)), name)
    return re.sub(r"\s*\b\d{4}-\d{2}-\d{2}\b.*$", "", t).strip(" .-") or "Meeting"


def short_topic(topic):
    """A short name in brackets at the end is used: "Patrol Deployment and Monitoring System (PDMS)" -> "PDMS"."""
    m = re.search(r"\(([^()]{2,20})\)\s*$", topic)
    return m.group(1) if m else topic


def _folder_name(text, fallback):
    try:
        return dropbox.clean_name(str(text).replace("/", " ").replace("\\", " "))[:60].strip(" .") or fallback
    except ValueError:
        return fallback


def to_docx(markdown, local_only=True):
    """A plain Word file from the simple text Nox writes: headings, bullets, tick boxes and paragraphs."""
    paras = []
    for line in str(markdown).split("\n"):
        line = re.sub(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]", "", line).rstrip()
        size, bold = 22, False
        h = re.match(r"(#{1,6})\s+(.*)", line)
        if h:
            line, size, bold = h.group(2), {1: 32, 2: 28}.get(len(h.group(1)), 24), True
        line = re.sub(r"^(\s*)[-*]\s+\[ \]\s+", "\\1\u2610 ", line)
        line = re.sub(r"^(\s*)[-*]\s+\[[xX]\]\s+", "\\1\u2611 ", line)
        line = re.sub(r"^(\s*)[-*]\s+", "\\1\u2022 ", line)
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", line)
        props = '<w:rPr>%s<w:sz w:val="%d"/></w:rPr>' % ("<w:b/>" if bold else "", size)
        paras.append('<w:p><w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p>' % (props, escape(line)))
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<w:document %s><w:body>%s<w:sectPr/></w:body></w:document>' % (ns, "".join(paras)),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, x in parts.items():
            z.writestr(n, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + x)
        if local_only:
            z.comment = LOCAL_MARK
    return out.getvalue()


def _drop_root():
    # a test or trial copy of the data must never write into the real Files folder
    if dropbox._root_override is None and not os.environ.get("AWA_DROP") and Path(files.DATA) != Path.home() / "AWA-data":
        return None
    return dropbox.root()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _folder(ws, topic, name):
    parts = [_folder_name(ws.record().get("name") or "Current job", "Current job"),
             _folder_name(short_topic(topic), "Topic")]
    if is_meeting_doc(name):
        parts.append(_folder_name(meeting_title(name), "Meeting"))
    folder = dropbox.resolve("/".join(parts), must_exist=False)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def upload_folder(ws, topic):
    """Where something uploaded or drawn in a chat goes: Files/<workspace>/<topic>, or <workspace>/Uploads without a topic.
    None = use the upload folder as before (you chose one in Settings, or this is a test copy of the data)."""
    try:
        if files.load_settings().get("upload_dir") or _drop_root() is None:
            return None
        parts = [_folder_name(ws.record().get("name") or "Current job", "Current job"),
                 _folder_name(short_topic(topic), "Topic") if topic else "Uploads"]
        folder = dropbox.resolve("/".join(parts), must_exist=False)
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    except (OSError, ValueError, KeyError) as e:
        print("filing: no topic folder for an upload: %s" % e, flush=True)
        return None


def _unused(folder, name, suffix):
    target, n = folder / (name + suffix), 1
    while target.exists():
        n += 1
        target = folder / ("%s (%d)%s" % (name, n, suffix))
    return target


def _load(ws):
    try:
        return json.loads((ws.data / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _store(ws, rec):
    tmp = (ws.data / RECORD).with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, ws.data / RECORD)


def recording(ws, topic, name, audio):
    """Copies a meeting's recording beside its transcript, once. Returns its path inside the Files folder, or None."""
    try:
        with _lock:
            if _drop_root() is None:
                return None
            rec = _load(ws)
            key = "audio:" + topic + "/" + name
            if key in rec:
                return None          # filed before; if you moved or deleted it, it stays that way
            beside = rec.get(topic + "/" + name)
            folder = dropbox.resolve(beside["path"], must_exist=False).parent if beside else None
            if folder is None or not folder.is_dir():
                folder = _folder(ws, topic, name)
            target = _unused(folder, name, Path(audio).suffix.lower())
            tmp = target.with_name(".filing.tmp")
            shutil.copyfile(audio, tmp)
            os.replace(tmp, target)
            rec[key] = {"path": dropbox.rel_of(target)}
            _store(ws, rec)
            return rec[key]["path"]
    except (OSError, ValueError, KeyError) as e:
        print("filing: could not file the recording of %r: %s" % (name, e), flush=True)
        return None


def saved(ws, topic, name, body, is_new, label="local-only"):
    """Called after a document is saved. Returns the copy's path inside the Files folder, or None if nothing was written."""
    try:
        with _lock:
            root = _drop_root()
            if root is None:
                return None
            rec = _load(ws)
            key = topic + "/" + name
            data = to_docx(body, label != "cloud-allowed" or is_meeting_doc(name))
            if is_new:
                target = _unused(_folder(ws, topic, name), name, ".docx")
            else:
                old = rec.get(key)
                if not old:
                    return None
                target = dropbox.resolve(old["path"], must_exist=False)
                if not target.is_file() or _sha(target.read_bytes()) != old["sha"]:
                    return None      # you moved, deleted or changed it: it is yours now
            tmp = target.with_name(".filing.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            rec[key] = {"path": dropbox.rel_of(target), "sha": _sha(data)}
            _store(ws, rec)
            return rec[key]["path"]
    except (OSError, ValueError, KeyError) as e:
        print("filing: could not file %r: %s" % (name, e), flush=True)
        return None


def source_of(ws, path):
    """The meeting document a file in the Files folder is a copy of (its Word copy or its recording), as {"topic", "name"}, else None.
    The app opens that document instead, so a meeting looks the same wherever you open it. A Word copy you changed yourself is
    not matched: it is opened as the file it now is."""
    try:
        p = Path(path).resolve()
        if _drop_root() is None or dropbox.path().resolve() not in p.parents or not p.is_file():
            return None
        rel = dropbox.rel_of(p)
        rec = _load(ws)
        digest = _sha(p.read_bytes()) if p.suffix.lower() == ".docx" else None
        found = None
        for key, v in rec.items():
            audio = key.startswith("audio:")
            if digest is None:
                hit = audio and v["path"] == rel
            else:
                hit = not audio and v.get("sha") == digest
            if hit:
                found = key[6:] if audio else key
                if v["path"] == rel:
                    break            # the record for this very file wins over another with the same text
        if not found:
            return None
        topic, _, name = found.rpartition("/")
        return {"topic": topic, "name": name} if topic and is_meeting_doc(name) else None
    except (OSError, ValueError, KeyError):
        return None


def file_label(path, otherwise):
    """The privacy label of a file used in chat: a local-only copy in the Files folder stays local-only whatever topic it is asked in."""
    try:
        p = Path(path).resolve()
        if dropbox.path().resolve() in p.parents:
            if is_meeting_doc(p.name):
                return "local-only"
            if p.suffix.lower() == ".docx" and zipfile.is_zipfile(p):
                with zipfile.ZipFile(p) as z:
                    if z.comment == LOCAL_MARK:
                        return "local-only"
    except (OSError, zipfile.BadZipFile):
        return "local-only"
    return otherwise
