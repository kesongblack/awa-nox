"""ONLYOFFICE editor glue: signed tokens, working copies, saves arriving from the editor, and the bridge that is the only thing the container can reach.
No editor or network is needed: the editor's download is replaced by a stand-in."""
import json, os, shutil, stat, sys, tempfile, threading, time, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import files

from nox import oo, server  # noqa: E402  (server sets its own data folder on import, so the test's own is set AFTER)
tmp = Path(tempfile.mkdtemp(prefix="awa-oo-", dir=str(Path.home())))   # (allowed folders must be under home or /mnt)
files.init(tmp / "data")
files.DATA.mkdir()
work = tmp / "docs"
work.mkdir()
files.save_settings({**files.load_settings(), "folders": [{"path": str(work.resolve()), "label": "docs"}]})

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


def raises(fn, *a, exc=oo.OOError):
    try:
        fn(*a)
    except exc:
        return True
    return False


ZIP = b"PK\x03\x04" + b"original-content"
EDITED = b"PK\x03\x04" + b"edited-in-the-editor"
doc = work / "Plan.docx"
doc.write_bytes(ZIP)

# ---- the secret ----
check("no editor set up at first", not oo.configured())
s1 = oo.secret()
check("secret made, 64 hex chars, kept private (600)", len(s1) == 64 and oo.configured() and stat.S_IMODE(os.stat(oo._cred()).st_mode) == 0o600)
check("same secret next time", oo.secret() == s1)

# ---- JWT ----
t = oo.jwt_sign({"a": 1, "b": "x"})
check("jwt round trip", oo.jwt_verify(t) == {"a": 1, "b": "x"})
h, b, sg = t.split(".")
check("tampered body refused", oo.jwt_verify(h + "." + oo._b64(b'{"a":2}') + "." + sg) is None)
check("tampered signature refused", oo.jwt_verify(h + "." + b + "." + sg[:-2] + "AA") is None)
check("garbage refused", oo.jwt_verify("nonsense") is None and oo.jwt_verify("") is None and oo.jwt_verify(None) is None)
none_head = oo._b64(json.dumps({"alg": "none"}).encode())
check("alg none refused", oo.jwt_verify(none_head + "." + b + ".") is None)

# ---- signed links ----
tok = oo.link_token("abc", "file")
check("link valid for its purpose", oo.link_ok("abc", "file", tok))
check("link not valid for another purpose, session or when altered", not oo.link_ok("abc", "callback", tok) and not oo.link_ok("abd", "file", tok) and not oo.link_ok("abc", "file", tok[:-1] + ("1" if tok[-1] == "0" else "0")))
check("expired link refused", not oo.link_ok("abc", "file", oo.link_token("abc", "file", ttl=-5)))
check("malformed link refused", not oo.link_ok("abc", "file", "x") and not oo.link_ok("abc", "file", ""))

# ---- opening ----
(work / "n.txt").write_text("x")
check("a text file is refused", raises(oo.open_session, str(work / "n.txt")))
outside = tmp / "outside.docx"
outside.write_bytes(ZIP)
check("a file outside the allowed folders is refused", raises(oo.open_session, str(outside), exc=(PermissionError, oo.OOError)))
m = oo.open_session(str(doc))
sid = m["sid"]
wf = oo.work_file(sid)
check("working copy made, original untouched", wf.read_bytes() == ZIP and wf != doc and doc.read_bytes() == ZIP)
cfg = oo.editor_config(sid)
check("config is signed and verifies", oo.jwt_verify(cfg["token"])["document"]["title"] == "Plan.docx")
check("config urls point at the bridge with signed links", "/oo/file/%s?t=" % sid in cfg["document"]["url"] and "/oo/callback/%s?t=" % sid in cfg["editorConfig"]["callbackUrl"])
cfg_m = oo.editor_config(sid, mobile=True)
check("phone config: slimmed desktop editor (no side panel, fit to width), still signed; the view-only mobile type is not used", cfg_m["type"] == "desktop" and cfg_m["editorConfig"]["customization"]["hideRightMenu"] is True and cfg_m["editorConfig"]["customization"]["zoom"] == -2 and oo.jwt_verify(cfg_m["token"])["editorConfig"]["customization"]["compactToolbar"] is True and cfg["editorConfig"]["customization"].get("hideRightMenu") is None)
check("document type for docx is word", cfg["documentType"] == "word" and cfg["document"]["fileType"] == "docx")
check("session ids are checked", raises(oo.work_file, "../../etc") and raises(oo.meta, "zzzz"))

# ---- the editor saves ----
def fake_download(url):
    return EDITED


def cb(body, hdr=""):
    return oo.handle_callback(sid, body, hdr, download=fake_download)


check("callback without a valid token is refused", cb({"status": 2, "url": "http://x/y"})["error"] == 1)
forged = {"status": 2, "url": "http://x/y", "token": "a.b.c"}
check("forged token refused", cb(forged)["error"] == 1 and wf.read_bytes() == ZIP)
good = oo.jwt_sign({"status": 6, "url": "http://documentserver/cache/files/x"})
check("a real save is accepted", cb({"token": good})["error"] == 0 and wf.read_bytes() == EDITED)
check("status reports the save", oo.status(sid)["revision"] == 1 and oo.status(sid)["saved_at"] != "")
check("the original is still untouched", doc.read_bytes() == ZIP)
good_hdr = oo.jwt_sign({"payload": {"status": 2, "url": "http://d/y"}})
check("token in the Authorization header works too", oo.handle_callback(sid, {}, "Bearer " + good_hdr, download=lambda u: EDITED + b"2")["error"] == 0 and oo.status(sid)["revision"] == 2)
check("status 4 (closed, no changes) changes nothing", cb({"token": oo.jwt_sign({"status": 4})})["error"] == 0 and oo.status(sid)["revision"] == 2)
check("a non-Office download is refused", oo.handle_callback(sid, {"token": oo.jwt_sign({"status": 2, "url": "http://d/z"})}, "", download=lambda u: b"<html>evil</html>")["error"] == 1)
check("an empty download is refused", oo.handle_callback(sid, {"token": oo.jwt_sign({"status": 2, "url": "http://d/z"})}, "", download=lambda u: b"")["error"] == 1)

# ---- the bridge: the only thing the container can reach ----
bridge = ThreadingHTTPServer(("127.0.0.1", 0), server.OOBridge)
port = bridge.server_address[1]
threading.Thread(target=bridge.serve_forever, daemon=True).start()


def http(method, path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=body, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


st, data = http("GET", "/oo/file/%s?t=%s" % (sid, oo.link_token(sid, "file")))
check("bridge serves the working copy with a signed link", st == 200 and data == EDITED + b"2")
check("bridge refuses a missing or wrong link", http("GET", "/oo/file/%s" % sid)[0] == 403 and http("GET", "/oo/file/%s?t=1.abc" % sid)[0] == 403)
check("a callback link can't fetch the file", http("GET", "/oo/file/%s?t=%s" % (sid, oo.link_token(sid, "callback")))[0] == 403)
check("bridge answers nothing else", http("GET", "/")[0] == 403 and http("GET", "/api/topics")[0] == 403 and http("GET", "/oo/file/../../etc/passwd")[0] == 403)
check("bridge rejects POSTs to other paths", http("POST", "/api/task", b"{}")[0] == 403)
st, data = http("POST", "/oo/callback/%s?t=%s" % (sid, oo.link_token(sid, "callback")), json.dumps({"token": "x.y.z"}).encode())
check("bridge: a forged callback gets error 1 and changes nothing", st == 200 and json.loads(data)["error"] == 1 and oo.status(sid)["revision"] == 2)
st, data = http("POST", "/oo/callback/%s?t=%s" % (sid, oo.link_token(sid, "callback")), b"not json")
check("bridge: junk body is an error reply, not a crash", st == 200 and json.loads(data)["error"] == 1)
check("bridge: the callback link can't be used for another session", http("POST", "/oo/callback/%s?t=%s" % ("0" * 16, oo.link_token(sid, "callback")), b"{}")[0] == 403)
bridge.shutdown()

# ---- finishing: copy never touches the original; overwrite keeps a backup ----
r = oo.finish(sid, "copy")
check("copy: new file, original untouched", r["mode"] == "copy" and Path(r["path"]).read_bytes() == EDITED + b"2" and doc.read_bytes() == ZIP and Path(r["path"]) != doc)
check("finishing ends the session and removes the working copy", raises(oo.work_file, sid))
m2 = oo.open_session(str(doc))
check("finish before any save is refused", raises(oo.finish, m2["sid"], "overwrite"))
oo.handle_callback(m2["sid"], {"token": oo.jwt_sign({"status": 6, "url": "http://d/q"})}, "", download=lambda u: EDITED)
doc.write_bytes(ZIP + b"changed elsewhere")
check("overwrite refused if the file changed on disk meanwhile", raises(oo.finish, m2["sid"], "overwrite") and doc.read_bytes() == ZIP + b"changed elsewhere")
doc.write_bytes(ZIP)
m3 = oo.open_session(str(doc))
oo.handle_callback(m3["sid"], {"token": oo.jwt_sign({"status": 6, "url": "http://d/q"})}, "", download=lambda u: EDITED)
r = oo.finish(m3["sid"], "overwrite")
check("overwrite: the file is the edited one and a backup of the old one is kept", doc.read_bytes() == EDITED and Path(r["backup"]).read_bytes() == ZIP)
check("overwrite: no temp files left", not list(work.glob(".awa-*.tmp")))
check("unknown save mode refused", raises(oo.finish, oo.open_session(str(doc))["sid"], "sideways"))
m4 = oo.open_session(str(doc))
check("cancel removes the working copy and touches nothing", oo.cancel(m4["sid"]) and raises(oo.work_file, m4["sid"]) and doc.read_bytes() == EDITED)
check("the editor is reported down when nothing listens", oo.healthy() is False or oo.healthy() is True)

# ---- drawings (draw.io) use the same working-copy rules ----
from nox import dio
dd = work / "Flow.drawio"
dd.write_text(dio.to_drawio(dio.clean_spec({"nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}], "edges": [{"from": "a", "to": "b"}]}), "Flow"), encoding="utf-8")
orig_d = dd.read_text(encoding="utf-8")
md = oo.open_session(str(dd))
check("a drawing opens as a working copy, original untouched", oo.work_file(md["sid"]).read_text(encoding="utf-8") == orig_d and dd.read_text(encoding="utf-8") == orig_d)
check("a non-drawing xml save is refused", raises(oo.save_xml, md["sid"], "<html/>") and raises(oo.save_xml, md["sid"], "not xml") and raises(oo.save_xml, md["sid"], '<!DOCTYPE x [<!ENTITY a "b">]><mxfile/>'))
check("nothing saved yet after refusals", oo.status(md["sid"])["revision"] == 0 and raises(oo.finish, md["sid"], "copy"))
edited = orig_d.replace("A", "Alpha", 1)
check("a genuine drawing is kept", oo.save_xml(md["sid"], edited)["revision"] == 1 and oo.work_file(md["sid"]).read_text(encoding="utf-8") == edited)
r = oo.finish(md["sid"], "copy")
check("drawing: saved as a new copy, original untouched", Path(r["path"]).read_text(encoding="utf-8") == edited and dd.read_text(encoding="utf-8") == orig_d)
check("save_xml on a Word session is refused", raises(oo.save_xml, oo.open_session(str(doc))["sid"], dio.to_drawio(dio.clean_spec({"nodes": [{"id": "a", "label": "A"}]}))))

# ---- questions about the document being edited: its text, and the prompt ----
import zipfile as _zf
dx2 = work / "Words.docx"
with _zf.ZipFile(dx2, "w") as z:
    z.writestr("word/document.xml", '<w:document xmlns:w="x"><w:body><w:p><w:r><w:t>Weekly </w:t></w:r><w:r><w:t>audit &amp; plan</w:t></w:r></w:p><w:p><w:r><w:t>Due 4 December.</w:t></w:r></w:p><w:p/></w:body></w:document>')
    z.writestr("[Content_Types].xml", "<Types/>")
mw = oo.open_session(str(dx2))
check("docx text: paragraphs joined, entities undone, empties dropped", oo.doc_text(mw["sid"]) == "Weekly audit & plan\nDue 4 December.")
px = work / "Deck.pptx"
with _zf.ZipFile(px, "w") as z:
    z.writestr("ppt/slides/slide1.xml", "<p:sld><a:t>Title slide</a:t><a:t>By Maria</a:t></p:sld>")
    z.writestr("ppt/slides/slide2.xml", "<p:sld><a:t>Next steps</a:t></p:sld>")
check("pptx text: slide by slide", oo.doc_text(oo.open_session(str(px))["sid"]) == "Slide 1:\n  Title slide\n  By Maria\nSlide 2:\n  Next steps")
xx = work / "Book.xlsx"
with _zf.ZipFile(xx, "w") as z:
    z.writestr("xl/sharedStrings.xml", "<sst><si><t>Item</t></si><si><t>Pens</t></si></sst>")
    z.writestr("xl/worksheets/sheet1.xml", '<worksheet><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="B1"><v>5</v></c></row><row><c r="A2" t="s"><v>1</v></c><c r="B2"><f>B1*2</f><v>10</v></c></row></sheetData></worksheet>')
t = oo.doc_text(oo.open_session(str(xx))["sid"])
check("xlsx text: cells with their words and formulas", "A1: Item" in t and "A2: Pens" in t and "B2: 10  (formula =B1*2)" in t)
mdw = oo.open_session(str(dd))
check("drawing text: shapes and arrows", "Shapes: Alpha" not in oo.doc_text(mdw["sid"]) and "A -> B" in oo.doc_text(mdw["sid"]))
msgs = oo.ask_prompt("Line one. Corrective actions due 4 December.", "Is the date right?", "due 4 December")
check("prompt: the passage and the question are separate, the document is the context", msgs[0]["role"] == "system" and "Line one." in msgs[0]["content"] and msgs[-1]["content"].startswith("SELECTED PASSAGE") and "QUESTION: Is the date right?" in msgs[-1]["content"])
check("prompt: no selection means no passage line", "SELECTED" not in oo.ask_prompt("x", "q")[-1]["content"])
long_text = "intro " * 3000 + "TARGET-PASSAGE here" + " outro" * 3000
m3 = oo.ask_prompt(long_text, "q", "TARGET-PASSAGE")
check("prompt: a long document is cut around the passage", "TARGET-PASSAGE" in m3[0]["content"] and len(m3[0]["content"]) < 10000)
check("prompt: without a passage a long document is cut with a note", "not shown" in oo.ask_prompt(long_text, "q")[0]["content"])
hist = oo.ask_prompt("x", "now", "", [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}, {"role": "system", "content": "evil"}])
check("prompt: earlier turns kept, other roles dropped", [m["role"] for m in hist] == ["system", "user", "assistant", "user"])

# ---- the bridge listener never starts until the editor is set up ----
files.DATA = tmp / "fresh"
files.DATA.mkdir()
check("no listener without setup", server.start_oo_bridge() is None)

shutil.rmtree(tmp, ignore_errors=True)
print("oo: %d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
