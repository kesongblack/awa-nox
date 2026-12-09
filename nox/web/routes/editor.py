"""The document editor (ONLYOFFICE) and the diagram editor (draw.io). Both work on a copy until you save it."""
import base64
from contextlib import contextmanager

from fastapi import Request

from ... import dio, files, oo, server
from ..common import Body, Params, Refused, chat_key, job, local_model, send_data, workspace_router

router = workspace_router()
routers = [router]


@contextmanager
def editor_errors(*also):
    try:
        yield
    except (oo.OOError, *also) as e:
        raise Refused(400, str(e))


def host_of(request):
    return (request.headers.get("Host") or "localhost").split(":")[0]


# ---------- documents ----------

@router.get("/oo/status")
def editor_status(q: Params):
    """Is the editor running, and has the open session received a save yet."""
    try:
        return {"healthy": oo.healthy(), "dio_healthy": oo.dio_healthy(), "configured": oo.configured(),
                **(oo.status(q["id"]) if q.get("id") else {})}
    except oo.OOError as e:
        raise Refused(404, str(e))


@router.post("/oo/open")
def open_document(body: Body, request: Request):
    """A working copy for the editor (your file is not touched)."""
    with editor_errors(PermissionError):
        session = oo.open_session(body["path"])
        host = host_of(request)
        # phones use their own address (:8445, same editor) so their saved editor preferences start fresh with the slim phone layout
        if host in ("localhost", "127.0.0.1"):
            origin = "http://localhost:%d" % oo.EDITOR_PORT
        else:
            origin = "https://%s:%d" % (host, 8445 if body.get("mobile") else 8443)
        return {"sid": session["sid"], "name": session["name"], "origin": origin,
                "config": oo.editor_config(session["sid"], None, bool(body.get("mobile")))}


@router.post("/oo/ask")
def ask_about_open_document(body: Body):
    """A question about the document being edited (local model only)."""
    question = str(body.get("question", "")).strip()
    if not question:
        raise Refused(400, "Type a question first.")
    with editor_errors():
        oo.meta(body["id"])
    model = local_model(body.get("model"))

    def answer():
        prompt = oo.ask_prompt(oo.doc_text(body["id"]), question, str(body.get("selection", "")), body.get("history") or [])
        return {"text": server.call_ollama(prompt, model, 0.3).strip()}

    return job(body["cid"], "oo|ask", answer)


@router.post("/oo/finish")
def finish_editing(body: Body):
    """Puts the edited copy into your folder: overwrite (backup kept) or a new copy."""
    with editor_errors(PermissionError, RuntimeError), server.LOCK:
        return oo.finish(body["id"], body.get("mode", "copy"))


@router.post("/oo/cancel")
def cancel_editing(body: Body):
    with editor_errors():
        return {"ok": oo.cancel(body["id"])}


# ---------- diagrams ----------

@router.get("/diagram/svg")
def diagram_picture(q: Params):
    """A quick picture of a .drawio file."""
    try:
        path = files.inside_roots(q.get("path", ""))
        if path.suffix.lower() != ".drawio" or path.stat().st_size > 5 * 1024 * 1024:
            raise dio.DiagramError("That isn't a drawing I can show.")
        return send_data(dio.to_svg(path.read_text(encoding="utf-8")).encode("utf-8"), "image/svg+xml")
    except PermissionError as e:
        raise Refused(403, str(e))
    except (dio.DiagramError, OSError, ValueError, KeyError) as e:
        raise Refused(400, str(e) or "I couldn't draw that.")
    except Exception:
        raise Refused(400, "I couldn't draw a picture of that file.")


@router.post("/diagram/make")
def make_diagram(body: Body):
    """"/diagram Name: description" in Chat."""
    name, description = str(body.get("name", "")).strip(), str(body.get("description", "")).strip()[:3000]
    if not description:
        raise Refused(400, "Say what the diagram should show.")
    return job(body["cid"], chat_key(body), lambda: server.make_diagram(body["topic"], body.get("conv"), name, description, body.get("model")))


@router.post("/dio/open")
def open_diagram(body: Body, request: Request):
    """A working copy of a drawing for the draw.io editor."""
    with editor_errors(PermissionError):
        if files.inside_roots(body["path"]).suffix.lower() != ".drawio":
            raise oo.OOError("That isn't a drawing (.drawio).")
        session = oo.open_session(body["path"])
        host = host_of(request)
        origin = "http://localhost:%d" % oo.DIO_PORT if host in ("localhost", "127.0.0.1") else "https://%s:8444" % host
        return {"sid": session["sid"], "name": session["name"], "origin": origin,
                "xml": oo.work_file(session["sid"]).read_text(encoding="utf-8")}


@router.post("/dio/save")
def save_diagram(body: Body):
    """The editor saved: keep it as the working copy."""
    with editor_errors():
        return oo.save_xml(body["id"], body.get("xml", ""))


@router.post("/dio/export")
def export_diagram(body: Body):
    """A PNG or SVG made by the editor, saved next to the drawing as a new file."""
    with editor_errors(PermissionError, ValueError):
        session = oo.meta(body["id"])
        kind = body.get("format")
        raw = body.get("data", "")
        picture = base64.b64decode(raw.split(",", 1)[1] if raw.startswith("data:") else raw) if kind == "png" else None
        if kind == "png" and not (picture and picture[1:4] == b"PNG"):
            raise oo.OOError("That isn't a PNG picture.")
        if kind == "svg":
            picture = base64.b64decode(raw.split(",", 1)[1]) if raw.startswith("data:") else raw.encode("utf-8")
            if b"<svg" not in picture[:2000]:
                raise oo.OOError("That isn't an SVG picture.")
        if kind not in ("png", "svg") or len(picture) > 20 * 1024 * 1024:
            raise oo.OOError("Choose PNG or SVG (up to 20 MB).")
        drawing = files.inside_roots(session["orig"])
        target, n = drawing.with_suffix("." + kind), 1
        while target.exists():
            n += 1
            target = drawing.with_name("%s (%d).%s" % (drawing.stem, n, kind))
        target.write_bytes(picture)
        return {"path": str(target), "name": target.name}
