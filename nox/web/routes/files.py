"""Your files: the folders Nox may see, uploads, proposed changes, and the drop folder."""
import re
from contextlib import contextmanager
from pathlib import Path

from fastapi import Request

from ... import docreader, dropbox, filelib, filing, files, preview, server
from ..common import Body, Params, Refused, chat_key, download, job, local_model, send_data, workspace_router
from ..uploads import body_reader, declared_size

router = workspace_router()
routers = [router]


@contextmanager
def file_errors():
    try:
        yield
    except PermissionError as e:
        raise Refused(403, str(e))
    except (FileNotFoundError, KeyError):
        raise Refused(404, "File not found.")
    except (ValueError, OSError) as e:
        raise Refused(400, str(e))


# ---------- reading ----------

@router.get("/files")
def list_folder(q: Params):
    with file_errors():
        return files.list_dir(q.get("path", ""))


@router.get("/files/library")
def recent_files():
    return filelib.listing()


@router.get("/file")
def read_file(q: Params):
    with file_errors():
        pages = q.get("pages") or ("1-3" if files.inside_roots(q["path"]).suffix.lower() == ".pdf" else "")
        return files.read_file(q["path"], pages)


@router.get("/file/meeting")
def meeting_of_file(q: Params):
    """Is this file the Word copy or the recording of a meeting? Then the app opens the meeting itself."""
    with file_errors():
        doc = filing.source_of(server.WS(), files.inside_roots(q["path"]))
    if doc and server.doc_path(doc["topic"], doc["name"]).is_file():
        return {"doc": doc}
    return {"doc": None}


@router.get("/file/download")
def download_file(q: Params):
    with file_errors():
        path = files.inside_roots(q["path"])
        return download(path.read_bytes(), path.name)


@router.get("/pdf/info")
def pdf_info(q: Params):
    """How long is this PDF, and which pages are scans (for the page-range choice)."""
    with file_errors():
        path = files.inside_roots(q["path"])
        if path.suffix.lower() not in files.READ_ONLY_EXT:
            return {"kind": "other"}
        return {**docreader.info(path), "available": docreader.available()}


@router.get("/pdf/source")
def pdf_source(q: Params):
    """The Word file a PDF was probably made from (same name, same folder)."""
    try:
        pdf = files.inside_roots(q.get("path", ""))
    except PermissionError as e:
        raise Refused(403, str(e))

    def plain(stem):
        return re.sub(r"\s*\(\d+\)$", "", stem).lower()

    return {"candidates": [{"name": f.name, "path": str(f)} for f in sorted(pdf.parent.glob("*.docx"))
                           if plain(f.stem) == plain(pdf.stem) and not f.name.startswith("~$")]}


@router.get("/preview/img")
def preview_page(q: Params):
    """A page picture of a change preview."""
    try:
        return send_data(preview.image_path(q.get("id", ""), q.get("n", "0")).read_bytes(), "image/png")
    except (FileNotFoundError, ValueError):
        raise Refused(404, "Not found.")


# ---------- upload ----------

@router.post("/upload")
def upload(request: Request, q: Params, read=body_reader):
    """The file's bytes are the body; its name is in ?name=."""
    if declared_size(request) > files.MAX_UPLOAD:
        raise Refused(413, "That file is larger than %d MB." % (files.MAX_UPLOAD // 1024 // 1024))
    topic = q.get("topic", "")
    topic = topic if any(t["name"] == topic for t in server.load_topics()) else ""
    return files.save_upload(q.get("name", ""), read(), filing.upload_folder(server.WS(), topic))


# ---------- asking about files, and changing them ----------

@router.post("/file/ask")
def ask_about_file(body: Body):
    return job(body["cid"], chat_key(body), lambda: server.ask_file(
        body["topic"], body.get("conv"), body["path"], body["question"], body.get("model"), None, body.get("pages", "")))


@router.post("/image/ask")
def ask_about_picture(body: Body):
    return job(body["cid"], chat_key(body), lambda: server.ask_image(body["topic"], body.get("conv"), body["path"], body["question"]))


@router.post("/file/propose")
def propose_change(body: Body):
    model = local_model(body.get("model"))
    return job(body["cid"], body["topic"] + "|doc", lambda: files.propose(
        body["path"], body["instruction"], lambda messages: server.call_ollama(messages, model)))


@router.post("/file/preview")
def preview_change(body: Body):
    """What the proposed change will look like (a temporary copy, rendered by Office)."""
    return job(body["cid"], body.get("topic", "") + "|preview", lambda: preview.preview(
        body["path"], body["plan"], body["sha"], body.get("mark", True), bool(body.get("allow_formulas"))))


@router.post("/file/export_pdf")
def export_pdf(body: Body):
    """A PDF of a finished Word/Excel/PowerPoint file, saved next to it as a new file."""
    files.inside_roots(body["path"])
    return job(body["cid"], body.get("topic", "") + "|export", lambda: preview.export_pdf(body["path"]))


@router.post("/file/save")
def save_change(body: Body):
    with server.LOCK:
        result = files.save(body["path"], body["plan"], body["sha"], body.get("mode", "overwrite"),
                            {"mark": body.get("mark"), "allow_formulas": bool(body.get("allow_formulas"))})
        if body.get("topic") and body.get("chat_instruction"):
            server.append_chat(body["topic"], "user", "📁 %s: %s" % (Path(body["path"]).name, body["chat_instruction"]), body.get("conv"))
            done = "Changed “%s”." if result["mode"] == "overwrite" else "Saved a changed copy: “%s”."
            server.append_chat(body["topic"], "assistant", done % result["name"], body.get("conv"),
                               file={"path": result["path"], "name": result["name"]})
    return result


# ---------- the drop folder ----------

@contextmanager
def drop_errors():
    try:
        yield
    except (ValueError, FileNotFoundError, OSError) as e:
        raise Refused(400, str(e) or "Not found.")


@router.get("/drop/list")
def drop_list(q: Params):
    try:
        return dropbox.listing(q.get("path", ""))
    except FileNotFoundError:
        raise Refused(404, "Not found.")
    except (ValueError, OSError) as e:
        raise Refused(400, str(e))


@router.get("/drop/download")
def drop_download(q: Params):
    try:
        path = dropbox.read_for_download(q.get("path", ""))
        return download(path.read_bytes(), path.name)
    except FileNotFoundError:
        raise Refused(404, "Not found.")
    except (ValueError, OSError) as e:
        raise Refused(400, str(e))


@router.post("/drop/upload")
def drop_upload(request: Request, q: Params, read=body_reader):
    """The file's bytes are the body; ?path= is the folder, ?name= the file name."""
    if declared_size(request) > dropbox.MAX_FILE:
        raise Refused(413, "That file is larger than %d MB." % (dropbox.MAX_FILE // 1024 // 1024))
    with drop_errors():
        return dropbox.upload(q.get("path", ""), q.get("name", ""), read())


@router.post("/drop/mkdir")
def drop_new_folder(body: Body):
    with drop_errors(), server.LOCK:
        return dropbox.mkdir(body.get("path", ""), body.get("name", ""))


@router.post("/drop/rename")
def drop_rename(body: Body):
    with drop_errors(), server.LOCK:
        return dropbox.rename(body.get("path", ""), body.get("name", ""))


@router.post("/drop/move")
def drop_move(body: Body):
    with drop_errors(), server.LOCK:
        return dropbox.move(body.get("path", ""), body.get("to", ""))


@router.post("/drop/delete")
def drop_delete(body: Body):
    with drop_errors(), server.LOCK:
        return dropbox.delete(body.get("path", ""))
