"""AWA: Google Workspace (Drive, Docs, Sheets, Calendar). A network door, like github.py: it talks only to Google's own hosts, with the user's own OAuth
client, and it can see none of AWA's topics, chats or documents (server.py passes in what may be uploaded, after the label checks).

* Sign-in is the browser "authorization code + PKCE" flow with a redirect back to this app's own address (https://<laptop>.ts.net/api/google/callback),
  so it works over Tailscale with no public URL. The refresh token is stored like the other AWA secrets: a mode-600 file in the data folder
  (google.json). It is never shown, never logged, never put in a URL.
* Read first: Drive/Docs/Sheets reading needs only drive.readonly, the calendar only calendar.readonly. Edits are a separate, opt-in step that asks
  Google for more access (documents, spreadsheets, calendar.events, drive.file) and can be switched off again here at any moment.
* Every change to Google is a PROPOSAL (before / after) that does nothing until the user taps Accept. At Accept the target is read again; if it
  changed since the proposal, nothing is written. The previous version is saved first (google-versions/) and Google keeps its own history too.
* Every write or upload is appended to cloud-log.md.
"""
import base64, difflib, hashlib, json, os, re, secrets, stat, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from . import files

HOSTS = {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com", "docs.googleapis.com", "sheets.googleapis.com", "gmail.googleapis.com"}
OPENER = urllib.request.urlopen          # tests replace this
LOG_NAME = "cloud-log.md"
MAX_BODY = 8 * 1024 * 1024
MAX_TEXT = 60000
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,200}$")

S_DRIVE_R = "https://www.googleapis.com/auth/drive.readonly"
S_CAL_R = "https://www.googleapis.com/auth/calendar.readonly"
S_MAIL_R = "https://www.googleapis.com/auth/gmail.readonly"
S_DOCS_W = "https://www.googleapis.com/auth/documents"
S_SHEETS_W = "https://www.googleapis.com/auth/spreadsheets"
S_CAL_W = "https://www.googleapis.com/auth/calendar.events"
S_FILE_W = "https://www.googleapis.com/auth/drive.file"
READ_SCOPES = [S_DRIVE_R, S_CAL_R, S_MAIL_R]
EDIT_SCOPES = [S_DOCS_W, S_SHEETS_W, S_CAL_W, S_FILE_W]
SCOPE_INFO = {
    S_DRIVE_R: ("Read your Drive files, Docs and Sheets", "read"),
    S_CAL_R: ("Read your calendar", "read"),
    S_MAIL_R: ("Read your Gmail (never send, delete or change mail)", "read"),
    S_DOCS_W: ("Edit Google Docs (only after you tap Accept)", "edit"),
    S_SHEETS_W: ("Edit Google Sheets (only after you tap Accept)", "edit"),
    S_CAL_W: ("Create and change calendar events (only after you tap Accept)", "edit"),
    S_FILE_W: ("Create new files in Drive (uploads you approve)", "edit"),
}


class GoogleError(ValueError):
    pass


_LOCK = threading.Lock()
_PENDING = {}          # OAuth state -> {verifier, redirect, edits, account, label, t}
_CTX = threading.local()   # which connected Google account this request is about (server.py sets it from the request)
PROPOSALS = {}         # proposal id -> what Accept will do (kept in memory, two hours)


class _Tokens:
    """Short-lived access tokens, one per connected account (memory only)."""
    def __init__(self):
        self.by = {}

    def _k(self):
        return _cur_id() or ""

    def __getitem__(self, k):
        return self.by.get(self._k(), {"v": "", "exp": 0.0})[k]

    def update(self, v, exp):
        self.by[self._k()] = {"v": v, "exp": exp}

    def all(self):
        return [x["v"] for x in self.by.values() if x.get("v")]


_TOKEN = _Tokens()


def select(acct):
    """Choose the connected account later calls act on (None = the first one)."""
    _CTX.acct = acct or None


# ---------- the saved connections (one private file: the client, and one entry per Google account) ----------
def _path():
    return files.DATA / "google.json"


def _raw():
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}
    if "accounts" not in d and d.get("refresh_token"):         # a connection saved before several accounts were supported
        legacy = {k: d.pop(k) for k in ("refresh_token", "scopes", "email", "edits_on") if k in d}
        legacy["label"] = legacy.get("email") or "Google"
        d["accounts"] = {"a1": legacy}
    d.setdefault("accounts", {}) if d.get("client_id") else None
    return d


def _write(d):
    files.DATA.mkdir(parents=True, exist_ok=True)
    p = _path()
    fd = os.open(str(p) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(str(p) + ".tmp", p)
    os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)


def _cur_id(raw=None, strict=False):
    accs = (raw if raw is not None else _raw()).get("accounts") or {}
    a = getattr(_CTX, "acct", None)
    if a:
        if a not in accs:
            raise GoogleError("That Google account isn't connected (any more).")
        return a
    if strict and len(accs) > 1:
        raise GoogleError("Say which Google account.")
    return next(iter(accs), None)


def _load(strict=False):
    """The client plus the current account, as one flat dictionary."""
    raw = _raw()
    cid = _cur_id(raw, strict)
    view = {k: raw[k] for k in ("client_id", "client_secret") if raw.get(k)}
    if cid:
        view.update(raw["accounts"][cid])
        view["_acct"] = cid
    return view


def _save(d):
    raw = _raw()
    for k in ("client_id", "client_secret"):
        if d.get(k):
            raw[k] = d[k]
    cid = d.get("_acct")
    if cid and cid in raw.get("accounts", {}):
        raw["accounts"][cid] = {k: v for k, v in d.items() if k not in ("client_id", "client_secret", "_acct")}
    _write(raw)


def _secrets_of(d=None):
    raw = _raw()
    return [x for x in [raw.get("client_secret")] + [a.get("refresh_token") for a in (raw.get("accounts") or {}).values()] + _TOKEN.all() if x]


def _clean(s, d=None):
    """Text that is safe to show or log: no token or secret, ever."""
    s = str(s)
    for x in _secrets_of(d):
        s = s.replace(x, "***")
    return s


def log(kind, text):
    """One entry in the shared cloud log (what left this laptop, or what was changed in Google)."""
    p = files.DATA / LOG_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("# Cloud log\n\nEverything that was sent off this laptop, newest last.\n\n", encoding="utf-8")
    who = ""
    try:
        who = _load().get("email") or ""
    except GoogleError:
        pass
    if who and "Google account" not in text:
        text = "- Google account: %s\n%s" % (who, text)
    with p.open("a", encoding="utf-8") as f:
        f.write("## %s: Google %s\n%s\n\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), kind, _clean(text).strip()))


def _view(d, aid):
    scopes = [s for s in str(d.get("scopes") or "").split() if s]
    granted = [{"scope": s, "label": SCOPE_INFO.get(s, (s, "other"))[0], "level": SCOPE_INFO.get(s, (s, "other"))[1]} for s in scopes
               if s.startswith("https://www.googleapis.com/auth/")]
    can_edit = all(s in scopes for s in EDIT_SCOPES)
    return {"id": aid, "label": d.get("label") or d.get("email") or "Google", "connected": bool(d.get("refresh_token")), "email": d.get("email") or "", "scopes": granted,
            "can_read": all(s in scopes for s in READ_SCOPES), "can_mail": S_MAIL_R in scopes, "can_edit": can_edit, "edits_on": bool(d.get("edits_on")) and can_edit}


def status():
    """What the app may know. NEVER the secret or the tokens. The top-level account fields describe the first (or selected) account."""
    raw = _raw()
    accs = [_view(a, i) for i, a in (raw.get("accounts") or {}).items()]
    cur = next((a for a in accs if a["id"] == _cur_id(raw)), None) or {"connected": False, "email": "", "scopes": [], "can_read": False, "can_mail": False, "can_edit": False, "edits_on": False}
    return {"configured": bool(raw.get("client_id") and raw.get("client_secret")), "client_id": raw.get("client_id") or "", "accounts": accs,
            **{k: cur[k] for k in ("connected", "email", "scopes", "can_read", "can_mail", "can_edit", "edits_on")}}


def set_client(client_id, client_secret):
    cid, sec = (client_id or "").strip(), (client_secret or "").strip()
    if not re.fullmatch(r"[0-9A-Za-z._-]{10,200}\.apps\.googleusercontent\.com", cid):
        raise GoogleError("That doesn't look like a Google client ID. It ends in .apps.googleusercontent.com.")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{10,200}", sec):
        raise GoogleError("That doesn't look like a Google client secret (copy it again from the Google Cloud console).")
    raw = _raw()
    if raw.get("client_id") != cid:
        for a in (raw.get("accounts") or {}).values():          # the sign-ins belong to the old client
            _revoke(a)
        raw = {"accounts": {}}
        _TOKEN.by.clear()
    raw.update(client_id=cid, client_secret=sec)
    raw.setdefault("accounts", {})
    _write(raw)
    return status()


def forget_client():
    for a in list((_raw().get("accounts") or {})):
        select(a)
        disconnect()
    select(None)
    try:
        _path().unlink()
    except FileNotFoundError:
        pass
    return status()


def _revoke(d):
    tok = d.get("refresh_token")
    if tok:
        try:
            _http("POST", "https://oauth2.googleapis.com/revoke", {"Content-Type": "application/x-www-form-urlencoded"},
                  urllib.parse.urlencode({"token": tok}).encode(), 15)
        except GoogleError:
            pass        # best effort: the local copy is deleted either way


def disconnect():
    """Revokes the grant at Google (best effort) and deletes that account's token. The client ID and secret stay so it can be connected again."""
    raw = _raw()
    aid = _cur_id(raw, strict=True)
    if not aid:
        return status()
    a = raw["accounts"].pop(aid)
    _revoke(a)
    _TOKEN.by.pop(aid, None)
    _write(raw)
    log("disconnected", "- Google account: %s\n- The saved Google connection was removed from this laptop and revoked at Google." % (a.get("email") or a.get("label") or aid))
    _CTX.acct = None
    return status()


def set_label(label):
    d = _load(strict=True)
    if not d.get("_acct"):
        raise GoogleError("Connect a Google account first.")
    d["label"] = re.sub(r"\s+", " ", str(label or "")).strip()[:40] or d.get("email") or "Google"
    _save(d)
    return status()


def set_edits(on):
    d = _load(strict=True)
    if not d.get("refresh_token"):
        raise GoogleError("Connect Google first.")
    if on and not all(s in str(d.get("scopes") or "").split() for s in EDIT_SCOPES):
        raise GoogleError("Google hasn't been given permission to edit yet. Use “Allow edits” to approve that at Google first.")
    d["edits_on"] = bool(on)
    _save(d)
    log("edits " + ("turned on" if on else "turned off"), "- Changes to Google files and calendar %s. Every change still needs your Accept." % ("are now possible" if on else "are blocked"))
    return status()


# ---------- talking to Google ----------
def _http(method, url, headers=None, data=None, timeout=30):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or u.hostname not in HOSTS:
        raise GoogleError("Blocked: only Google's own addresses can be contacted.")
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with OPENER(req, timeout=timeout) as r:
            body = r.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                raise GoogleError("Google's answer was too large to handle.")
            return getattr(r, "status", 200), body
    except urllib.error.HTTPError as e:
        return e.code, e.read(65536)
    except (urllib.error.URLError, OSError):
        raise GoogleError("Couldn't reach Google from the laptop. Check the internet connection.")


def _form(url, fields):
    st, body = _http("POST", url, {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(fields).encode(), 20)
    try:
        j = json.loads(body.decode("utf-8") or "{}")
    except ValueError:
        j = {}
    return st, j


ORIGIN_RE = re.compile(r"^(https://[A-Za-z0-9.-]+(:\d{1,5})?|http://(localhost|127\.0\.0\.1)(:\d{1,5})?)$")


def redirect_uri(origin):
    origin = (origin or "").strip().rstrip("/")
    if not ORIGIN_RE.match(origin):
        raise GoogleError("Open Nox from its https address (or localhost on the laptop) to connect Google.")
    return origin + "/api/google/callback"


def auth_start(origin, edits=False, account=None, label=""):
    d = _raw()
    if account and account not in (d.get("accounts") or {}):
        raise GoogleError("That Google account isn't connected (any more).")
    if not (d.get("client_id") and d.get("client_secret")):
        raise GoogleError("Save the Google client ID and secret first (see the setup guide).")
    redirect = redirect_uri(origin)
    scopes = READ_SCOPES + (EDIT_SCOPES if edits else [])
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(24)
    with _LOCK:
        now = time.time()
        for k in [k for k, v in _PENDING.items() if now - v["t"] > 600]:
            _PENDING.pop(k, None)
        if len(_PENDING) >= 8:
            _PENDING.pop(min(_PENDING, key=lambda k: _PENDING[k]["t"]), None)
        _PENDING[state] = {"verifier": verifier, "redirect": redirect, "edits": bool(edits), "account": account or "", "label": re.sub(r"\s+", " ", str(label or "")).strip()[:40], "t": now}
    q = {"client_id": d["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": " ".join(scopes), "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
         "include_granted_scopes": "true"}
    return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(q), "redirect_uri": redirect}


def auth_finish(state, code, error=""):
    """The browser came back from Google. Only a state this laptop issued (once, within ten minutes) is accepted."""
    with _LOCK:
        p = _PENDING.pop(state or "", None)
    if not p or time.time() - p["t"] > 600:
        raise GoogleError("That sign-in link is no longer valid. Start again from Settings.")
    if error:
        raise GoogleError("Google did not give access (%s)." % re.sub(r"[^A-Za-z0-9_ .-]", "", error)[:60])
    raw = _raw()
    st, j = _form("https://oauth2.googleapis.com/token", {"client_id": raw.get("client_id", ""), "client_secret": raw.get("client_secret", ""),
                                                          "code": code or "", "code_verifier": p["verifier"], "redirect_uri": p["redirect"],
                                                          "grant_type": "authorization_code"})
    if st != 200 or not j.get("access_token"):
        raise GoogleError("Google didn't accept the sign-in (%s). Check the client ID, secret and redirect address." % _clean(j.get("error_description") or j.get("error") or st)[:120])
    # which Google account did the user just sign in with?
    st2, body = _http("GET", "https://www.googleapis.com/drive/v3/about?fields=user(emailAddress)", {"Authorization": "Bearer " + j["access_token"], "Accept": "application/json"})
    try:
        email = ((json.loads(body.decode("utf-8")).get("user") or {}).get("emailAddress") or "") if st2 == 200 else ""
    except ValueError:
        email = ""
    accs = raw.setdefault("accounts", {})
    aid = p["account"]
    if aid:
        if accs[aid].get("email") and email and accs[aid]["email"].lower() != email.lower():
            raise GoogleError("You signed in as %s, but this connection is for %s. Nothing was changed; choose the right account at Google, or add %s as another account." % (email, accs[aid]["email"], email))
    else:
        aid = next((i for i, a in accs.items() if email and a.get("email", "").lower() == email.lower()), "") or "a" + secrets.token_hex(3)
    cur = accs.get(aid, {})
    refresh = j.get("refresh_token") or cur.get("refresh_token")
    if not refresh:
        raise GoogleError("Google didn't return a long-lived sign-in. Try again.")
    got = set(str(j.get("scope") or "").split())
    scopes = sorted(set(str(cur.get("scopes") or "").split()) | got) if (p["edits"] or cur) else sorted(got)
    acc = dict(cur, refresh_token=refresh, scopes=" ".join(scopes), email=email or cur.get("email", ""), label=p["label"] or cur.get("label") or email or "Google")
    if not all(s in scopes for s in EDIT_SCOPES):
        acc["edits_on"] = False
    elif p["edits"]:
        acc["edits_on"] = True
    accs[aid] = acc
    _write(raw)
    select(aid)
    _TOKEN.update(j["access_token"], time.time() + int(j.get("expires_in") or 3600) - 60)
    log("connected", "- Google account %s connected (%s). Access granted: %s.\n- Edits: %s." % (acc["email"] or "(unknown)", acc["label"], ", ".join(SCOPE_INFO.get(s, (s,))[0] for s in scopes if s in SCOPE_INFO),
                                                                                         "allowed (each change still needs Accept)" if acc.get("edits_on") else "not allowed (read only)"))
    st = status()
    st["account"] = aid
    return st


def access_token():
    d = _load()
    if not d.get("refresh_token"):
        raise GoogleError("Google isn't connected. Connect it in Settings.")
    if _TOKEN["v"] and time.time() < _TOKEN["exp"]:
        return _TOKEN["v"]
    st, j = _form("https://oauth2.googleapis.com/token", {"client_id": d.get("client_id", ""), "client_secret": d.get("client_secret", ""),
                                                          "refresh_token": d["refresh_token"], "grant_type": "refresh_token"})
    if st != 200 or not j.get("access_token"):
        if j.get("error") == "invalid_grant":
            d.pop("refresh_token", None)
            d["edits_on"] = False
            _save(d)
            raise GoogleError("Google no longer accepts the saved connection (it was revoked or expired). Connect again in Settings.")
        raise GoogleError("Couldn't refresh the Google connection (%s)." % _clean(j.get("error") or st)[:80])
    _TOKEN.update(j["access_token"], time.time() + int(j.get("expires_in") or 3600) - 60)
    return _TOKEN["v"]


def _api(method, url, body=None, params=None, raw=False, headers=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"Authorization": "Bearer " + access_token(), "Accept": "application/json", "User-Agent": "awa-local"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    st, out = _http(method, url, h, data)
    if st >= 400:
        try:
            msg = (json.loads(out.decode("utf-8")).get("error") or {})
            msg = msg.get("message") if isinstance(msg, dict) else str(msg)
        except ValueError:
            msg = ""
        msg = _clean(msg or "")[:200]
        if st == 401:
            _TOKEN.update("", 0.0)
            raise GoogleError("Google didn't accept the sign-in. Try again, or reconnect in Settings.")
        if st == 403:
            raise GoogleError("Google refused: this account or file doesn't allow that, or the needed API/permission isn't enabled. " + msg)
        if st == 404:
            raise GoogleError("Google couldn't find that file or event (it may have been deleted or isn't shared with you).")
        if st == 429:
            raise GoogleError("Google says slow down (too many requests). Wait a minute and try again.")
        raise GoogleError("Google answered with an error (%s). %s" % (st, msg))
    if raw:
        return out
    try:
        return json.loads(out.decode("utf-8") or "{}")
    except ValueError:
        raise GoogleError("Google's answer couldn't be understood.")


def _need_edits(what):
    s = status()
    if not s["edits_on"]:
        raise GoogleError("Changing %s in Google is switched off. Turn on “Allow edits” in Settings > Google first." % what)


def _id(file_id):
    if not ID_RE.match(file_id or ""):
        raise GoogleError("That isn't a Google file ID.")
    return file_id


# ---------- Drive: find and read ----------
KINDS = {"application/vnd.google-apps.document": "doc", "application/vnd.google-apps.spreadsheet": "sheet",
         "application/vnd.google-apps.presentation": "slides", "application/vnd.google-apps.folder": "folder", "application/pdf": "pdf"}


def kind_of(mime):
    return KINDS.get(mime, "text" if (mime or "").startswith("text/") else "other")


def list_files(query="", page_token="", folder=""):
    q = ["trashed = false"]
    query = (query or "").strip()[:100]
    if query:
        e = query.replace("\\", "\\\\").replace("'", "\\'")
        q.append("(name contains '%s' or fullText contains '%s')" % (e, e))
    if folder:
        q.append("'%s' in parents" % _id(folder))
    r = _api("GET", "https://www.googleapis.com/drive/v3/files",
             params={"q": " and ".join(q), "pageSize": 25, "orderBy": "modifiedTime desc", "pageToken": page_token or "",
                     "fields": "nextPageToken,files(id,name,mimeType,modifiedTime,webViewLink,owners(displayName))"})
    out = [{"id": f["id"], "name": f.get("name", ""), "kind": kind_of(f.get("mimeType")), "modified": (f.get("modifiedTime") or "")[:16].replace("T", " "),
            "link": f.get("webViewLink", ""), "owner": ((f.get("owners") or [{}])[0]).get("displayName", "")} for f in r.get("files", []) if f.get("id")]
    return {"files": out, "next": r.get("nextPageToken", "")}


def _meta(file_id):
    return _api("GET", "https://www.googleapis.com/drive/v3/files/" + _id(file_id),
                params={"fields": "id,name,mimeType,modifiedTime,webViewLink,size,trashed"})


def docs_paragraphs(doc):
    """The editable paragraphs of a Google Doc, with their positions. A paragraph holding anything but plain text runs (a picture, a footnote
    reference, a page break...) is `locked`: it is shown but never changed."""
    out = []

    def walk(content, cell):
        for el in content or []:
            if "paragraph" in el:
                els = el["paragraph"].get("elements") or []
                runs = [e.get("textRun") for e in els]
                locked = any(r is None for r in runs)
                text = "".join((r or {}).get("content", "") for r in runs)
                if text.endswith("\n"):
                    text = text[:-1]
                out.append({"start": el.get("startIndex", 0), "end": el.get("endIndex", 0), "text": text, "locked": locked, "cell": cell})
            elif "table" in el:
                for ri, row in enumerate(el["table"].get("tableRows") or []):
                    for ci, c in enumerate(row.get("tableCells") or []):
                        walk(c.get("content"), "t%s.%d.%d" % (el.get("startIndex", 0), ri, ci))
    walk((doc.get("body") or {}).get("content"), "body")
    return out


def _sha(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def sheet_ref(title):
    return "'" + title.replace("'", "''") + "'"


MAX_SHEETS, MAX_ROWS, MAX_COLS = 12, 400, 26


def sheet_cells(sid):
    """{ 'Sheet!A1': content } for the filled cells (formulas as typed), and the sheet names."""
    meta = _api("GET", "https://sheets.googleapis.com/v4/spreadsheets/" + _id(sid), params={"fields": "properties.title,sheets.properties(title,gridProperties)"})
    titles = [s["properties"]["title"] for s in (meta.get("sheets") or [])][:MAX_SHEETS]
    if not titles:
        raise GoogleError("That spreadsheet has no sheets.")
    params = [("ranges", "%s!A1:%s%d" % (sheet_ref(t), _col(MAX_COLS), MAX_ROWS)) for t in titles] + [("valueRenderOption", "FORMULA"), ("majorDimension", "ROWS")]
    r = _api("GET", "https://sheets.googleapis.com/v4/spreadsheets/%s/values:batchGet?%s" % (sid, urllib.parse.urlencode(params)))
    cells = {}
    for t, vr in zip(titles, r.get("valueRanges") or []):
        for ri, row in enumerate(vr.get("values") or []):
            for ci, v in enumerate(row):
                if v not in ("", None):
                    cells["%s!%s%d" % (t, _col(ci + 1), ri + 1)] = str(v)
    return titles, cells, (meta.get("properties") or {}).get("title", "")


def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _colnum(s):
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    return n


def read_file(file_id):
    """The text of a file, read locally into the app. Docs, Sheets and Slides are converted; plain text is read as is; PDFs and the rest are not."""
    m = _meta(file_id)
    kind = kind_of(m.get("mimeType"))
    res = {"id": m["id"], "name": m.get("name", ""), "kind": kind, "link": m.get("webViewLink", ""), "modified": m.get("modifiedTime", "")}
    if kind == "doc":
        doc = _api("GET", "https://docs.googleapis.com/v1/documents/" + file_id)
        res["text"] = "\n".join(p["text"] for p in docs_paragraphs(doc))
    elif kind == "sheet":
        _, cells, _t = sheet_cells(file_id)
        res["text"] = "\n".join("[%s] %s" % (k, v) for k, v in cells.items())
    elif kind == "slides":
        res["text"] = _api("GET", "https://www.googleapis.com/drive/v3/files/%s/export" % file_id, params={"mimeType": "text/plain"}, raw=True).decode("utf-8", "replace")
    elif kind == "text":
        res["text"] = _api("GET", "https://www.googleapis.com/drive/v3/files/" + file_id, params={"alt": "media"}, raw=True).decode("utf-8", "replace")
    else:
        raise GoogleError("This kind of file (%s) can't be read here. Docs, Sheets, Slides and plain text can." % (m.get("mimeType") or "unknown"))
    res["text"] = res["text"].replace("\r\n", "\n")
    if len(res["text"]) > MAX_TEXT:
        res["text"] = res["text"][:MAX_TEXT]
        res["truncated"] = True
    return res


# ---------- proposals: nothing changes until Accept ----------
SYSTEM = ("You edit work documents for the user. Never add a sentence, commitment, deadline, step or detail the user did not "
          "provide; change only what was asked and keep everything else exactly as it is. Do not invent names, dates or "
          "numbers; if something needed is missing, write [TO CONFIRM: what is missing].")


def _remember(rec):
    now = time.time()
    with _LOCK:
        for k in [k for k, v in PROPOSALS.items() if now - v["t"] > 7200]:
            PROPOSALS.pop(k, None)
        if len(PROPOSALS) >= 30:
            PROPOSALS.pop(min(PROPOSALS, key=lambda k: PROPOSALS[k]["t"]), None)
        pid = secrets.token_hex(8)
        PROPOSALS[pid] = dict(rec, t=now, acct=_cur_id())
    return pid


def propose_text(file_id, instruction, llm):
    """A proposed change to a Google Doc or Sheet, written by the local model. llm(messages) -> text. Nothing is written."""
    _need_edits("files")
    m = _meta(file_id)
    kind = kind_of(m.get("mimeType"))
    if kind == "doc":
        doc = _api("GET", "https://docs.googleapis.com/v1/documents/" + file_id)
        paras = docs_paragraphs(doc)
        before = "\n".join(p["text"] for p in paras)
        if len(before) > MAX_TEXT:
            raise GoogleError("This document is large (%d characters). Ask about a shorter one for now." % len(before))
        user = ("CURRENT DOCUMENT:\n<<<\n%s\n>>>\n\nINSTRUCTION: %s\n\nReply with ONLY the complete new document text, one paragraph per line, "
                "with no preface, no explanation and no code fences." % (before, instruction))
        after = llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]).strip()
        after = re.sub(r"^```[a-z]*\n|\n```$", "", after).strip("\n")
        after = "\n".join(l.rstrip() for l in after.replace("\r", "").split("\n"))
        plan_doc(paras, after)          # validates now (locked paragraphs, tables...), so the user is never shown an impossible change
        note = "Google Docs keeps its own version history too (File > Version history)."
        pid = _remember({"kind": "doc", "file_id": file_id, "name": m.get("name", ""), "sha": _sha(before), "before": before, "after": after, "link": m.get("webViewLink", "")})
        return {"pid": pid, "kind": "doc", "name": m.get("name", ""), "before": before, "after": after, "note": note, "link": m.get("webViewLink", "")}
    if kind == "sheet":
        titles, cells, _t = sheet_cells(file_id)
        listing = "\n".join("[%s] %s" % (k, v) for k, v in cells.items())
        if len(listing) > MAX_TEXT:
            raise GoogleError("This spreadsheet is large (%d characters of cells). Ask about a smaller one for now." % len(listing))
        user = ("Below are the filled cells of a spreadsheet, one per line, as [Sheet!Cell] content (formulas start with =).\n"
                "Return ONLY the cells that must change or be added, one per line in the same format, with the complete new content of that "
                "cell. Do not repeat unchanged cells. Do not change a cell that holds a formula unless the instruction asks for it. "
                "Do not invent numbers or text the user did not give. Output nothing else.\n\nSPREADSHEET:\n%s\n\nINSTRUCTION: %s" % (listing or "(empty)", instruction))
        reply = llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
        ops, skipped = sheet_plan(titles, cells, reply)
        fcells = [o["addr"] for o in ops if o["formula_overwrite"]]
        before = "\n".join("%s: %s" % (o["addr"], o["old"] or "(empty)") for o in ops)
        after = "\n".join("%s: %s" % (o["addr"], o["new"]) for o in ops)
        notes = []
        if fcells:
            notes.append("%d cell(s) already hold a formula and are only changed if you allow it when accepting: %s." % (len(fcells), ", ".join(fcells[:6])))
        if skipped:
            notes.append("Left alone: " + "; ".join(skipped[:4]) + ".")
        if not ops:
            notes.append("The assistant proposed no changes.")
        notes.append("Google Sheets keeps its own version history too (File > Version history).")
        pid = _remember({"kind": "sheet", "file_id": file_id, "name": m.get("name", ""), "ops": ops, "link": m.get("webViewLink", "")})
        return {"pid": pid, "kind": "sheet", "name": m.get("name", ""), "before": before, "after": after, "note": " ".join(notes),
                "formula_cells": fcells, "link": m.get("webViewLink", "")}
    raise GoogleError("Only Google Docs and Google Sheets can be changed here.")


def sheet_plan(titles, cells, reply):
    ops, skipped, seen = [], [], set()
    for line in (reply or "").replace("\r", "").split("\n"):
        line = line.strip()
        if not line.startswith("["):
            continue
        m = re.match(r"^\[\s*(?:'((?:[^']|'')+)'|([^\]!]+))!([A-Za-z]{1,3})([0-9]{1,6})\s*\]\s*:?\s*(.*)$", line) or \
            re.match(r"^\[\s*()()([A-Za-z]{1,3})([0-9]{1,6})\s*\]\s*:?\s*(.*)$", line)
        if not m:
            continue
        sheet = ((m.group(1) or "").replace("''", "'") or (m.group(2) or "").strip()) or titles[0]
        col, row, new = m.group(3).upper(), int(m.group(4)), m.group(5).strip()
        if sheet not in titles:
            skipped.append("%s (no such sheet)" % line[:40])
            continue
        if _colnum(col) > 52 or row > 5000:
            skipped.append("%s (outside the area that can be changed)" % line[:40])
            continue
        addr = "%s!%s%d" % (sheet, col, row)
        if addr in seen:
            continue
        seen.add(addr)
        old = cells.get(addr, "")
        if old == new:
            continue
        ops.append({"addr": addr, "sheet": sheet, "cell": "%s%d" % (col, row), "old": old, "new": new, "formula_overwrite": old.startswith("="),
                    "new_formula": new.startswith("=")})
    if len(ops) > 200:
        skipped.append("%d further changes (at most 200 at a time)" % (len(ops) - 200))
        ops = ops[:200]
    return ops, skipped


def plan_doc(paras, after_text):
    """Turns before -> after into Docs batchUpdate requests that touch only the paragraphs that changed (so the formatting elsewhere is kept).
    Requests are ordered from the end of the document backwards, so earlier positions stay valid."""
    def trim(lst):
        lst = list(lst)
        while lst and lst[-1] == "":
            lst.pop()
        return lst
    old = trim([p["text"] for p in paras])
    new = trim(after_text.split("\n"))
    n_all = len(paras)
    atoms = []
    problems = []

    def squash(t):
        return re.sub(r"[ \t ]+", " ", t).strip()

    def check_range(i1, i2):
        for k in range(i1, i2):
            if paras[k]["locked"]:
                problems.append("paragraph %d holds a picture, link target or other special content" % (k + 1))
        if len({paras[k]["cell"] for k in range(i1, i2)}) > 1:
            problems.append("paragraphs %d–%d are in different parts of the document (a table is involved)" % (i1 + 1, i2))

    def delete_paras(i1, i2):
        # full paragraphs i1..i2-1, including their line break. The very last paragraph's break can't be deleted: take the one before instead.
        start, end = paras[i1]["start"], paras[i2 - 1]["end"]
        if i2 == n_all:
            if i1 > 0 and paras[i1 - 1]["cell"] == paras[i1]["cell"]:
                start = paras[i1 - 1]["end"] - 1
            end -= 1
        return [{"deleteContentRange": {"range": {"startIndex": start, "endIndex": end}}}] if end > start else []

    def set_text(k, text):
        p = paras[k]
        reqs = []
        if p["end"] - 1 > p["start"]:
            reqs.append({"deleteContentRange": {"range": {"startIndex": p["start"], "endIndex": p["end"] - 1}}})
        if text:
            reqs.append({"insertText": {"location": {"index": p["start"]}, "text": text}})
        return reqs

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            pairs = min(i2 - i1, j2 - j1)
            real = [k for k in range(pairs) if squash(old[i1 + k]) != squash(new[j1 + k])]
            if real:
                check_range(i1, i1 + pairs)
            for k in sorted(real, reverse=True):
                atoms.append((paras[i1 + k]["start"], 1, set_text(i1 + k, new[j1 + k])))
            if i2 - i1 > pairs:
                check_range(i1 + pairs, i2)
                atoms.append((paras[i1 + pairs]["start"], 0, delete_paras(i1 + pairs, i2)))
            elif j2 - j1 > pairs:
                last = i1 + pairs - 1
                check_range(last, last + 1)
                atoms.append((paras[last]["end"] - 1, 0, [{"insertText": {"location": {"index": paras[last]["end"] - 1}, "text": "\n" + "\n".join(new[j1 + pairs:j2])}}]))
        elif tag == "delete":
            check_range(i1, i2)
            atoms.append((paras[i1]["start"], 0, delete_paras(i1, i2)))
        elif tag == "insert":
            if i1 < n_all:
                atoms.append((paras[i1]["start"], 0, [{"insertText": {"location": {"index": paras[i1]["start"]}, "text": "\n".join(new[j1:j2]) + "\n"}}]))
            elif n_all:
                atoms.append((paras[-1]["end"] - 1, 0, [{"insertText": {"location": {"index": paras[-1]["end"] - 1}, "text": "\n" + "\n".join(new[j1:j2])}}]))
    if problems:
        raise GoogleError("This change would touch parts of the document that can't be changed safely here: " + "; ".join(sorted(set(problems))[:3]) + ".")
    atoms.sort(key=lambda a: (-a[0], a[1]))
    return [r for _, _, rs in atoms for r in rs]


# ---------- Gmail: read only (no sending, drafting, labelling or deleting exists in this program) ----------
def _hdr(msg, name):
    for h in (msg.get("payload") or {}).get("headers") or []:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def list_mail(query="", page_token=""):
    r = _api("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages", params={"q": (query or "")[:200], "maxResults": 20, "pageToken": page_token or ""})
    out = []
    for m in (r.get("messages") or [])[:20]:
        j = _api("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/" + _id(m["id"]),
                 params=[("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject"), ("metadataHeaders", "Date")])
        out.append({"id": j["id"], "from": _hdr(j, "From")[:120], "subject": _hdr(j, "Subject")[:200] or "(no subject)", "date": _hdr(j, "Date")[:40], "snippet": (j.get("snippet") or "")[:160]})
    return {"mail": out, "next": r.get("nextPageToken", "")}


def _mail_text(payload):
    plain, html = [], []

    def walk(p):
        mt = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data and not p.get("filename"):
            raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            if mt == "text/plain":
                plain.append(raw)
            elif mt == "text/html":
                html.append(raw)
        for c in p.get("parts") or []:
            walk(c)
    walk(payload or {})
    if plain:
        return "\n".join(plain)
    t = re.sub(r"(?is)<(script|style).*?</\1>", "", "\n".join(html))
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", t)
    import html as _h
    return re.sub(r"\n{3,}", "\n\n", _h.unescape(re.sub(r"<[^>]+>", "", t))).strip()


def read_mail(msg_id):
    j = _api("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/" + _id(msg_id), params={"format": "full"})
    names = [p.get("filename") for p in _walk_parts(j.get("payload") or {}) if p.get("filename")]
    body = _mail_text(j.get("payload")).replace("\r\n", "\n")
    head = "From: %s\nTo: %s\nDate: %s\nSubject: %s\n" % (_hdr(j, "From"), _hdr(j, "To"), _hdr(j, "Date"), _hdr(j, "Subject"))
    if names:
        head += "Attachments (not read): %s\n" % ", ".join(names[:10])
    text = head + "\n" + body
    res = {"id": j["id"], "name": _hdr(j, "Subject") or "(no subject)", "kind": "mail", "text": text[:MAX_TEXT], "link": ""}
    if len(text) > MAX_TEXT:
        res["truncated"] = True
    return res


def _walk_parts(p):
    yield p
    for c in p.get("parts") or []:
        yield from _walk_parts(c)


# ---------- calendar ----------
def list_events(days=14):
    days = max(1, min(int(days or 14), 90))
    now = datetime.utcnow()
    r = _api("GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events",
             params={"timeMin": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "timeMax": (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "singleEvents": "true", "orderBy": "startTime", "maxResults": 50,
                     "fields": "timeZone,items(id,summary,start,end,location,description,htmlLink,etag,updated,attendees(email),status,recurringEventId)"})
    out = []
    for e in r.get("items") or []:
        if e.get("status") == "cancelled":
            continue
        s, en = e.get("start") or {}, e.get("end") or {}
        out.append({"id": e["id"], "title": e.get("summary") or "(no title)", "start": s.get("dateTime") or s.get("date") or "", "end": en.get("dateTime") or en.get("date") or "",
                    "all_day": "date" in s, "location": e.get("location") or "", "description": (e.get("description") or "")[:500], "link": e.get("htmlLink", ""),
                    "guests": len(e.get("attendees") or []), "repeating": bool(e.get("recurringEventId")), "etag": e.get("etag", "")})
    return {"events": out, "timezone": r.get("timeZone") or ""}


def _event_text(e):
    return "\n".join(x for x in ["Title: %s" % e.get("title", ""), "Start: %s" % e.get("start", ""), "End: %s" % e.get("end", ""),
                                  "Where: %s" % e["location"] if e.get("location") else "", "Notes: %s" % e["description"] if e.get("description") else ""] if x)


def _iso(s):
    s = (s or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return datetime.strptime(s, "%Y-%m-%d"), True
        return datetime.fromisoformat(s.replace("Z", "+00:00")), False
    except ValueError:
        raise GoogleError("The assistant gave a date or time that can't be understood (%s). Say the date and time again." % s[:30])


def propose_event(instruction, llm, today=None):
    _need_edits("calendar events")
    cal = list_events(30)
    tz = cal["timezone"] or "UTC"
    today = today or time.strftime("%Y-%m-%d %A")
    listing = "\n".join("- id=%s | %s | %s → %s%s" % (e["id"], e["title"], e["start"], e["end"], " | " + e["location"] if e["location"] else "") for e in cal["events"]) or "(no events)"
    user = ("Today is %s. The calendar time zone is %s. Upcoming events:\n%s\n\nINSTRUCTION: %s\n\n"
            "Reply with ONLY one JSON object, no other text. To add an event: {\"action\":\"create\",\"title\":...,\"start\":\"YYYY-MM-DDTHH:MM:SS\",\"end\":\"YYYY-MM-DDTHH:MM:SS\","
            "\"location\":...(optional),\"description\":...(optional)}. For an all-day event use dates YYYY-MM-DD for start and end (end = the next day). "
            "To change one of the listed events: {\"action\":\"update\",\"event_id\":<its id>, and only the fields that change}. "
            "Never invent a time, place or attendee the user did not give; if the time is missing reply {\"action\":\"none\",\"reason\":...}." % (today, tz, listing, instruction))
    reply = llm([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        j = json.loads(m.group(0)) if m else {}
    except ValueError:
        j = {}
    act = j.get("action")
    if act == "none" or act not in ("create", "update"):
        raise GoogleError("The assistant didn't propose a calendar change. %s" % (str(j.get("reason") or "Say what to add or move, with the date and time.")[:200]))
    if act == "create":
        title = str(j.get("title") or "").strip()[:200]
        if not title or not j.get("start"):
            raise GoogleError("An event needs a title and a start time. Say them in your request.")
        s, s_day = _iso(j["start"])
        if j.get("end"):
            e, e_day = _iso(j["end"])
        else:
            e, e_day = (s + (timedelta(days=1) if s_day else timedelta(hours=1))), s_day
        if e_day != s_day:
            raise GoogleError("The start and end must both be dates, or both be times.")
        if e <= s:
            raise GoogleError("The event would end before it starts. Say the date and time again.")
        new = {"title": title, "start": s.strftime("%Y-%m-%d") if s_day else s.strftime("%Y-%m-%dT%H:%M:%S"), "end": e.strftime("%Y-%m-%d") if e_day else e.strftime("%Y-%m-%dT%H:%M:%S"),
               "location": str(j.get("location") or "")[:200], "description": str(j.get("description") or "")[:2000], "all_day": s_day}
        before, after = "", _event_text(new)
        pid = _remember({"kind": "event", "action": "create", "new": new, "tz": tz, "name": title})
        return {"pid": pid, "kind": "event", "name": title, "before": before, "after": after, "note": "A new event on your main calendar. No invitations are sent.", "link": ""}
    ev = next((x for x in cal["events"] if x["id"] == str(j.get("event_id") or "")), None)
    if not ev:
        raise GoogleError("I couldn't tell which event you mean (only events in the next 30 days can be changed). Name it, with its date.")
    new = dict(ev)
    for k_in, k_out in (("title", "title"), ("location", "location"), ("description", "description")):
        if j.get(k_in) is not None:
            new[k_out] = str(j[k_in])[:2000]
    if j.get("start") or j.get("end"):
        s, s_day = _iso(j.get("start") or ev["start"])
        if j.get("end"):
            e, e_day = _iso(j["end"])
        else:
            old_s, _ = _iso(ev["start"])
            old_e, _ = _iso(ev["end"])
            e, e_day = s + (old_e - old_s), s_day
        if e_day != s_day or e <= s:
            raise GoogleError("The new start and end don't make sense together. Say the date and time again.")
        new.update(start=s.strftime("%Y-%m-%d") if s_day else s.strftime("%Y-%m-%dT%H:%M:%S"), end=e.strftime("%Y-%m-%d") if e_day else e.strftime("%Y-%m-%dT%H:%M:%S"), all_day=s_day)
    if _event_text(new) == _event_text(ev):
        raise GoogleError("The assistant proposed no changes to that event.")
    notes = ["Only this event is changed. No notifications are sent to guests by this app."]
    if ev["guests"]:
        notes.append("It has %d guest(s); they won't be told." % ev["guests"])
    if ev["repeating"]:
        notes.append("It is part of a repeating series; only this one occurrence changes.")
    pid = _remember({"kind": "event", "action": "update", "event_id": ev["id"], "old": ev, "new": new, "tz": tz, "name": ev["title"]})
    return {"pid": pid, "kind": "event", "name": ev["title"], "before": _event_text(ev), "after": _event_text(new), "note": " ".join(notes), "link": ev["link"]}


# ---------- Accept: re-check, keep the old version, write, log ----------
def _keep(kind, key, payload):
    d = files.DATA / "google-versions" / ("%s-%s" % (kind, re.sub(r"[^A-Za-z0-9_-]", "", key)[:60]))
    d.mkdir(parents=True, exist_ok=True)
    p = d / (time.strftime("%Y%m%d-%H%M%S") + ".json")
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return str(p)


def apply(pid, allow_formulas=False):
    with _LOCK:
        rec = PROPOSALS.pop(pid, None)
    if not rec:
        raise GoogleError("That proposal has expired. Ask for the change again.")
    select(rec.get("acct"))          # a proposal is applied to the account it was made for
    _need_edits("files and events")
    try:
        return _apply(rec, allow_formulas)
    except GoogleError:
        with _LOCK:
            PROPOSALS[pid] = rec          # nothing was written: the proposal can be tried again
        raise


def _apply(rec, allow_formulas):
    kind = rec["kind"]
    if kind == "doc":
        fid = rec["file_id"]
        doc = _api("GET", "https://docs.googleapis.com/v1/documents/" + fid)
        paras = docs_paragraphs(doc)
        now = "\n".join(p["text"] for p in paras)
        if _sha(now) != rec["sha"]:
            raise GoogleError("This document was changed in Google after the proposal was made, so nothing was written. Ask for the change again.")
        reqs = plan_doc(paras, rec["after"])
        if not reqs:
            raise GoogleError("There was nothing to change.")
        backup = _keep("doc", fid, {"name": rec["name"], "file_id": fid, "revision": doc.get("revisionId", ""), "text": now, "saved": time.strftime("%Y-%m-%d %H:%M:%S")})
        _api("POST", "https://docs.googleapis.com/v1/documents/%s:batchUpdate" % fid, {"requests": reqs, "writeControl": {"requiredRevisionId": doc.get("revisionId", "")}})
        log("write: Doc changed", "- Document: “%s” (`%s`)\n- %d edit step(s), only the changed paragraphs\n- Previous text saved at `%s` (Google also keeps its version history)\n- Accepted by you in the app." % (rec["name"], fid, len(reqs), backup))
        return {"ok": True, "name": rec["name"], "link": rec.get("link", ""), "backup": backup, "note": "Done. The previous text is kept on this laptop and in Google's version history."}
    if kind == "sheet":
        fid = rec["file_id"]
        ops = rec["ops"]
        _, cells, _t = sheet_cells(fid)
        for o in ops:
            if cells.get(o["addr"], "") != o["old"]:
                raise GoogleError("Cell %s was changed in Google after the proposal was made, so nothing was written. Ask again." % o["addr"])
        todo = [o for o in ops if allow_formulas or not o["formula_overwrite"]]
        skipped = [o["addr"] for o in ops if o not in todo]
        if not todo:
            raise GoogleError("Every proposed change would overwrite a formula, and formulas are only changed with your explicit OK.")
        backup = _keep("sheet", fid, {"name": rec["name"], "file_id": fid, "cells_before": {o["addr"]: o["old"] for o in todo}, "saved": time.strftime("%Y-%m-%d %H:%M:%S")})
        data = [{"range": "%s!%s" % (sheet_ref(o["sheet"]), o["cell"]), "values": [[o["new"]]]} for o in todo]
        _api("POST", "https://sheets.googleapis.com/v4/spreadsheets/%s/values:batchUpdate" % fid, {"valueInputOption": "USER_ENTERED", "data": data})
        log("write: Sheet changed", "- Spreadsheet: “%s” (`%s`)\n- Cells changed: %s\n- Previous values saved at `%s` (Google also keeps its version history)\n- Accepted by you in the app." % (
            rec["name"], fid, ", ".join(o["addr"] for o in todo[:30]) + (" …" if len(todo) > 30 else ""), backup))
        return {"ok": True, "name": rec["name"], "link": rec.get("link", ""), "backup": backup, "skipped": skipped,
                "note": "Changed %d cell(s)." % len(todo) + (" Left alone (formulas): %s." % ", ".join(skipped[:6]) if skipped else "")}
    if kind == "event":
        new, tz = rec["new"], rec["tz"]
        body = {"summary": new["title"], "location": new.get("location", ""), "description": new.get("description", "")}
        if new.get("all_day"):
            body["start"], body["end"] = {"date": new["start"]}, {"date": new["end"]}
        else:
            body["start"], body["end"] = {"dateTime": new["start"], "timeZone": tz}, {"dateTime": new["end"], "timeZone": tz}
        if rec["action"] == "create":
            r = _api("POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events", body, params={"sendUpdates": "none"})
            log("write: calendar event created", "- Event: “%s”, %s → %s\n- Created on your main calendar (id `%s`); no invitations sent.\n- Accepted by you in the app." % (new["title"], new["start"], new["end"], r.get("id", "")))
            return {"ok": True, "name": new["title"], "link": r.get("htmlLink", ""), "backup": "", "note": "The event was added to your calendar."}
        cur = _api("GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events/" + urllib.parse.quote(rec["event_id"], safe=""))
        if cur.get("etag") != rec["old"].get("etag") and cur.get("updated") and rec["old"].get("etag"):
            raise GoogleError("That event was changed in Google after the proposal was made, so nothing was written. Ask again.")
        backup = _keep("event", rec["event_id"], {"event": cur, "saved": time.strftime("%Y-%m-%d %H:%M:%S")})
        r = _api("PATCH", "https://www.googleapis.com/calendar/v3/calendars/primary/events/" + urllib.parse.quote(rec["event_id"], safe=""), body, params={"sendUpdates": "none"})
        log("write: calendar event changed", "- Event: “%s” (`%s`), now %s → %s\n- Previous version saved at `%s`; no guests notified.\n- Accepted by you in the app." % (new["title"], rec["event_id"], new["start"], new["end"], backup))
        return {"ok": True, "name": new["title"], "link": r.get("htmlLink", ""), "backup": backup, "note": "The event was changed. The previous version is kept on this laptop."}
    raise GoogleError("Unknown proposal.")


def discard(pid):
    with _LOCK:
        PROPOSALS.pop(pid, None)


# ---------- uploads: a NEW Google Doc made from an AWA document (server.py has already checked the labels) ----------
def text_hash(name, text):
    return _sha(name + "\n" + text)


def upload_doc(name, text, source):
    """Creates a new Google Doc. Never overwrites anything. `source` describes where the text came from (for the log)."""
    _need_edits("files")
    name = (name or "").strip()[:150] or "Untitled"
    boundary = "awa" + secrets.token_hex(12)
    meta = json.dumps({"name": name, "mimeType": "application/vnd.google-apps.document"})
    body = ("--%s\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n%s\r\n--%s\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n%s\r\n--%s--" % (boundary, meta, boundary, text, boundary)).encode("utf-8")
    h = {"Authorization": "Bearer " + access_token(), "Content-Type": "multipart/related; boundary=" + boundary, "Accept": "application/json", "User-Agent": "awa-local"}
    st, out = _http("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,webViewLink", h, body, 60)
    if st >= 400:
        raise GoogleError("Google refused the upload (%s)." % st)
    r = json.loads(out.decode("utf-8") or "{}")
    log("upload: new Doc created", "- Name: “%s” (`%s`)\n- From: %s\n- Size: %d characters · sha256 %s\n- A new file; nothing was overwritten.\n- Approved by you in the app after previewing the exact text." % (
        r.get("name", name), r.get("id", ""), source, len(text), _sha(text)[:16]))
    return {"id": r.get("id", ""), "name": r.get("name", name), "link": r.get("webViewLink", "")}
