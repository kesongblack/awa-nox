"""AWA: real layout editing of Word, Excel and PowerPoint files in the browser, with ONLYOFFICE Document Server running on this laptop (Docker).

Everything stays on the laptop. How it fits together:
  * The editor runs in a local Docker container (127.0.0.1 only; reached from phones through Tailscale, never the internet).
  * You never edit your file directly: "Edit" makes a WORKING COPY. The editor saves into that copy. Only when you press "Save to my file" is
    your original replaced (the old version is kept in .awa-versions) or a new copy made. So the usual overwrite-or-copy rule still applies.
  * The editor and AWA trust each other through a secret (JWT) kept in a private file, and every file link is signed and expires after 2 hours.
  * The editor container fetches the working copy and sends saves to a small bridge listener (see server.py), which only answers those two
    signed requests and nothing else.
"""
import base64, hashlib, hmac, json, os, re, secrets, shutil, time, urllib.parse, urllib.request
from pathlib import Path

from . import files, word

KINDS = {".docx": "word", ".xlsx": "cell", ".pptx": "slide", ".drawio": "diagram"}
TTL = 2 * 3600
EDITOR_PORT = int(os.environ.get("AWA_OO_PORT", "8790"))          # the container, on 127.0.0.1
BRIDGE_PORT = int(os.environ.get("AWA_OO_BRIDGE_PORT", "8791"))   # AWA's small listener the container talks to
DIO_PORT = int(os.environ.get("AWA_DIO_PORT", "8793"))             # the draw.io container, on 127.0.0.1
CONTAINER_HOST = os.environ.get("AWA_OO_CONTAINER_HOST", "host.docker.internal")
MAX_BYTES = 100 * 1024 * 1024


class OOError(ValueError):
    pass


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ---------- the shared secret ----------
def _cred():
    return files.DATA / "onlyoffice.json"


def secret():
    try:
        s = json.loads(_cred().read_text(encoding="utf-8")).get("jwt", "")
        if s:
            return s
    except (OSError, ValueError):
        pass
    files.DATA.mkdir(parents=True, exist_ok=True)
    s = secrets.token_hex(32)
    fd = os.open(str(_cred()), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"jwt": s, "created": time.strftime("%Y-%m-%dT%H:%M:%S")}, f)
    return s


def configured():
    return _cred().exists()


# ---------- JWT (HS256) ----------
def jwt_sign(payload):
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    sig = _b64(hmac.new(secret().encode(), (head + "." + body).encode(), hashlib.sha256).digest())
    return head + "." + body + "." + sig


def jwt_verify(token):
    """The payload if the token is genuine (signed with our secret, HS256), else None."""
    try:
        head, body, sig = str(token).split(".")
        if json.loads(_unb64(head)).get("alg") != "HS256":
            return None
        good = _b64(hmac.new(secret().encode(), (head + "." + body).encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(good, sig):
            return None
        return json.loads(_unb64(body))
    except (ValueError, TypeError, KeyError):
        return None


# ---------- signed, expiring links for the container ----------
def link_token(sid, purpose, ttl=TTL):
    exp = int(time.time()) + ttl
    sig = hmac.new(secret().encode(), ("%s|%s|%d" % (sid, purpose, exp)).encode(), hashlib.sha256).hexdigest()[:40]
    return "%d.%s" % (exp, sig)


def link_ok(sid, purpose, token):
    try:
        exp, sig = str(token).split(".")
        if int(exp) < time.time():
            return False
        good = hmac.new(secret().encode(), ("%s|%s|%s" % (sid, purpose, exp)).encode(), hashlib.sha256).hexdigest()[:40]
        return hmac.compare_digest(good, sig)
    except (ValueError, TypeError):
        return False


# ---------- working copies ----------
def work_root():
    d = files.DATA / "oo-work"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sid_ok(sid):
    return bool(re.fullmatch(r"[a-f0-9]{16}", str(sid or "")))


def _dir(sid):
    if not _sid_ok(sid):
        raise OOError("Unknown editing session.")
    d = work_root() / sid
    if not d.is_dir():
        raise OOError("That editing session has ended.")
    return d


def meta(sid):
    return json.loads((_dir(sid) / "meta.json").read_text(encoding="utf-8"))


def _save_meta(sid, m):
    p = _dir(sid) / "meta.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(m), encoding="utf-8")
    os.replace(tmp, p)


def sweep():
    """Working copies nobody has touched for two days are removed (the originals are never affected)."""
    now = time.time()
    for d in work_root().iterdir():
        try:
            if d.is_dir() and now - d.stat().st_mtime > 2 * 86400:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def open_session(path):
    rp = files.inside_roots(path)
    ext = rp.suffix.lower()
    if ext not in KINDS:
        raise OOError("The editor opens Word (.docx), Excel (.xlsx) and PowerPoint (.pptx) files.")
    if rp.stat().st_size > MAX_BYTES:
        raise OOError("That file is too large for the editor (over %d MB)." % (MAX_BYTES // 1024 // 1024))
    if word.is_open_in_word(rp):
        raise OOError("This file is open in Office. Close it there first, so the copy you edit is the saved one.")
    sweep()
    sid = secrets.token_hex(8)
    d = work_root() / sid
    d.mkdir()
    shutil.copy2(rp, d / ("work" + ext))
    m = {"sid": sid, "orig": str(rp), "name": rp.name, "ext": ext, "orig_sha": files.sha(rp), "created": time.time(),
         "revision": 0, "saved_at": "", "bytes": 0}
    _save_meta(sid, m)
    return m


def work_file(sid):
    m = meta(sid)
    return _dir(sid) / ("work" + m["ext"])


def editor_config(sid, host_for_container=None, mobile=False):
    """The editor's configuration, signed. The container reaches the bridge at host.docker.internal."""
    m = meta(sid)
    base = "http://%s:%d" % (host_for_container or CONTAINER_HOST, BRIDGE_PORT)
    key = "%s-%d-%d" % (sid, m["revision"], int(work_file(sid).stat().st_mtime))
    cfg = {
        "documentType": KINDS[m["ext"]],
        "document": {"fileType": m["ext"][1:], "key": key, "title": m["name"],
                     "url": "%s/oo/file/%s?t=%s" % (base, sid, link_token(sid, "file")),
                     "permissions": {"edit": True, "download": True, "print": True, "review": True, "comment": True}},
        "editorConfig": {"mode": "edit", "lang": "en", "callbackUrl": "%s/oo/callback/%s?t=%s" % (base, sid, link_token(sid, "callback")),
                         "user": {"id": "awa-user", "name": "You"},
                         "customization": {"autosave": True, "forcesave": True, **({"compactToolbar": True, "compactHeader": True, "hideRightMenu": True, "toolbarHideFileName": True,
                                                                     "hideRulers": True, "zoom": -2,
                                                                     # newer editor versions use "layout" instead of the older hideRightMenu: no side panel, no left strip
                                                                     "layout": {"rightMenu": {"mode": False}, "leftMenu": {"mode": False}}} if mobile else {})}},
        # (ONLYOFFICE's own "mobile" editor type is view-only in the free Community edition, so phones use the desktop editor, slimmed down)
        "type": "desktop",
    }
    cfg["token"] = jwt_sign(cfg)
    return cfg


def handle_callback(sid, body, auth_header="", download=None):
    """The editor reports its state. Status 2 (closed with changes) and 6 (saved while open) carry the edited file, which replaces the working copy.
    Returns the reply the editor expects: {"error": 0} when handled."""
    token = body.get("token") or (auth_header.split(" ", 1)[1] if auth_header.lower().startswith("bearer ") else "")
    payload = jwt_verify(token)
    if payload is None:
        return {"error": 1}
    data = payload.get("payload", payload)
    status = int(data.get("status", body.get("status", 0)))
    m = meta(sid)
    if status in (2, 6) and data.get("url"):
        url = data["url"]
        raw = (download or _download)(url)
        if not raw or len(raw) > MAX_BYTES:
            return {"error": 1}
        if not raw.startswith(b"PK"):
            return {"error": 1}                     # an Office file is a zip; anything else is not what the editor should have sent
        wf = work_file(sid)
        tmp = wf.with_suffix(wf.suffix + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, wf)
        m["revision"] += 1
        m["saved_at"] = time.strftime("%H:%M:%S")
        m["bytes"] = len(raw)
        _save_meta(sid, m)
    return {"error": 0}


def _download(url):
    """The editor's own address in the callback is rewritten to where it listens for us (127.0.0.1)."""
    u = urllib.parse.urlparse(url)
    local = "http://127.0.0.1:%d%s%s" % (EDITOR_PORT, u.path, ("?" + u.query) if u.query else "")
    with urllib.request.urlopen(local, timeout=60) as r:
        return r.read(MAX_BYTES + 1)


def _xml_text(raw, tag):
    """Text of every <tag>…</tag> in an Office XML part (a:t in slides, t in spreadsheets), with the XML escapes undone."""
    import html
    return [html.unescape(m) for m in re.findall(r"<%s(?: [^>]*)?>([^<]*)</%s>" % (tag, tag), raw)]


def doc_text(sid, limit=60000):
    """The current text of the working copy (what the editor last saved), for questions about it. Pure file reading: nothing is opened in Office."""
    import zipfile
    m = meta(sid)
    wf = work_file(sid)
    ext = m["ext"]
    if ext == ".drawio":
        import xml.etree.ElementTree as ET
        root = ET.fromstring(wf.read_text(encoding="utf-8"))
        inner = root.find("diagram/mxGraphModel") if root.tag == "mxfile" else root
        if inner is None:
            return "(This drawing is stored in a compressed form, so its text can't be read here.)"
        cells = {c.get("id"): c for c in inner.iter("mxCell")}
        import html as _html
        label = lambda c: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _html.unescape(c.get("value") or ""))).strip()
        lines = ["Shapes: " + "; ".join(label(c) for c in cells.values() if c.get("vertex") == "1" and label(c))]
        for c in cells.values():
            if c.get("edge") == "1" and c.get("source") in cells and c.get("target") in cells:
                lines.append("%s -> %s%s" % (label(cells[c.get("source")]) or "?", label(cells[c.get("target")]) or "?", (" (" + label(c) + ")") if label(c) else ""))
        return "\n".join(lines)[:limit]
    with zipfile.ZipFile(wf) as z:
        names = z.namelist()
        if ext == ".docx":
            raw = z.read("word/document.xml").decode("utf-8", "ignore")
            paras = ["".join(_xml_text(p, "w:t")) for p in re.findall(r"<w:p[ >].*?</w:p>", raw, re.S)]
            return "\n".join(p for p in paras if p.strip())[:limit]
        if ext == ".pptx":
            out = []
            for n in sorted((x for x in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)), key=lambda x: int(re.findall(r"\d+", x)[0])):
                out.append("Slide %s:" % re.findall(r"\d+", n)[0])
                out += ["  " + t for t in _xml_text(z.read(n).decode("utf-8", "ignore"), "a:t") if t.strip()]
            return "\n".join(out)[:limit]
        if ext == ".xlsx":
            shared = _xml_text(z.read("xl/sharedStrings.xml").decode("utf-8", "ignore"), "t") if "xl/sharedStrings.xml" in names else []
            out = []
            for n in sorted(x for x in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", x)):
                out.append("Sheet %s:" % re.findall(r"\d+", n)[0])
                for ref, typ, body in re.findall(r'<c r="([A-Z]+\d+)"([^>]*)>(.*?)</c>', z.read(n).decode("utf-8", "ignore"), re.S):
                    v = re.search(r"<v>([^<]*)</v>", body)
                    f = re.search(r"<f>([^<]*)</f>", body)
                    if not v and not f:
                        continue
                    val = shared[int(v.group(1))] if (v and 't="s"' in typ and v.group(1).isdigit() and int(v.group(1)) < len(shared)) else (v.group(1) if v else "")
                    out.append("  %s: %s%s" % (ref, val, ("  (formula =" + f.group(1) + ")") if f else ""))
            return "\n".join(out)[:limit]
    return ""


def ask_prompt(text, question, selection="", history=()):
    """Messages for the local model. A passage the user copied from the editor is what the question is about; the rest is context."""
    sel = re.sub(r"\s+", " ", selection or "").strip()[:2000]
    ctx = text
    if len(ctx) > 9000:
        i = ctx.find(sel[:60]) if sel else -1
        ctx = ctx[max(0, i - 3000):i + 5000] if i >= 0 else ctx[:9000] + "\n[… the rest of the document is not shown]"
    system = ("You are the user's work assistant, answering questions about a document they are editing right now. Be concise and practical. "
              "Use only what is in the document text below; if the answer is not there, say so instead of guessing. "
              "You cannot change the document yourself: when asked for a rewrite, give the suggested wording and the user will put it in.")
    msgs = [{"role": "system", "content": system + "\n\nDOCUMENT TEXT (as last saved in the editor):\n<<<\n" + ctx + "\n>>>"}]
    for m in list(history)[-6:]:
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip():
            msgs.append({"role": m["role"], "content": str(m["content"])[:2000]})
    msgs.append({"role": "user", "content": (("SELECTED PASSAGE (the question is about this): \"" + sel + "\"\n\n") if sel else "") + "QUESTION: " + str(question)[:2000]})
    return msgs


def status(sid):
    m = meta(sid)
    return {"revision": m["revision"], "saved_at": m["saved_at"], "bytes": m["bytes"], "name": m["name"]}


def finish(sid, mode):
    """Puts the edited working copy into your folder. mode 'overwrite' keeps the previous version in .awa-versions; 'copy' leaves the original alone."""
    m = meta(sid)
    if m["revision"] < 1:
        raise OOError("Nothing was saved in the editor yet. Press the save button in the editor first.")
    if mode not in ("overwrite", "copy"):
        raise OOError("Unknown save mode.")
    rp = files.inside_roots(m["orig"])
    wf = work_file(sid)
    if word.is_open_in_word(rp):
        raise OOError("This file is open in Office. Close it there first.")
    if mode == "overwrite":
        if files.sha(rp) != m["orig_sha"]:
            raise OOError("The file changed on disk while you were editing, so I won't overwrite it. Save as a copy instead.")
        vdir = rp.parent / ".awa-versions"
        vdir.mkdir(exist_ok=True)
        backup = vdir / ("%s.%s%s" % (rp.stem, time.strftime("%Y%m%d-%H%M%S"), rp.suffix))
        shutil.copy2(rp, backup)
        tmp = rp.with_name(".awa-" + secrets.token_hex(4) + ".tmp")
        shutil.copy2(wf, tmp)
        os.replace(tmp, rp)
        out = {"path": str(rp), "name": rp.name, "mode": "overwrite", "backup": str(backup)}
    else:
        target = files._unique_copy(rp)
        shutil.copy2(wf, target)
        out = {"path": str(target), "name": target.name, "mode": "copy", "backup": ""}
    shutil.rmtree(_dir(sid), ignore_errors=True)
    return out


def cancel(sid):
    shutil.rmtree(_dir(sid), ignore_errors=True)
    return True


def save_xml(sid, xml):
    """A drawing saved by the draw.io editor replaces the working copy (only if it is genuine draw.io content)."""
    from . import dio
    m = meta(sid)
    if m["ext"] != ".drawio":
        raise OOError("That session is not a drawing.")
    xml = str(xml or "")
    if len(xml) > 20 * 1024 * 1024 or not dio.valid_drawio(xml):
        raise OOError("That doesn't look like a draw.io drawing, so it wasn't kept.")
    wf = work_file(sid)
    tmp = wf.with_suffix(".tmp")
    tmp.write_text(xml, encoding="utf-8")
    os.replace(tmp, wf)
    m["revision"] += 1
    m["saved_at"] = time.strftime("%H:%M:%S")
    m["bytes"] = len(xml.encode("utf-8"))
    _save_meta(sid, m)
    return {"revision": m["revision"], "saved_at": m["saved_at"]}


def dio_healthy():
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/" % DIO_PORT, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def healthy():
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/healthcheck" % EDITOR_PORT, timeout=3) as r:
            return r.read().strip() == b"true"
    except Exception:
        return False
