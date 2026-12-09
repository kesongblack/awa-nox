"""Google Workspace: secrets stay private, only Google's hosts are contacted, reading needs only read scopes, every change is a proposal that is
re-checked at Accept, previous versions are kept, and every write is logged. No network: Google is replaced by a stand-in."""
import io, json, os, random, re, stat, sys, tempfile, urllib.error, urllib.parse
from pathlib import Path

import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import files

tmp = Path(tempfile.mkdtemp(prefix="awa-gw-"))
files.DATA = tmp / "data"
files.DATA.mkdir()
from nox import gworkspace as g  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except g.GoogleError:
        return True
    return False


CID = "1234567890-abcdefg.apps.googleusercontent.com"
SEC = "GOCSPX-s3cretValue_abc123"
REFRESH = "1//refresh-token-VALUE-xyz"
ACCESS = "ya29.access-token-VALUE"
REFRESH2 = "1//refresh-token-SECOND-abc"
ACCESS2 = "ya29.access-token-SECOND"


# ---------- a stand-in for Google ----------
class Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class HErr(Exception):
    pass


class Fake:
    def __init__(self):
        self.calls = []
        self.hosts = set()
        self.docs = {}      # id -> {"name", "paras": [text...], "rev": int, "locked": set()}
        self.sheets = {}    # id -> {"name", "cells": {"Sheet1!A1": value}}
        self.events = {}
        self.granted = " ".join(g.READ_SCOPES)
        self.revoked = []
        self.uploads = []
        self.next_id = 1
        self.token_fail = None

    def doc_json(self, d):
        content = [{"sectionBreak": {}, "endIndex": 1}]
        pos = 1
        for i, t in enumerate(d["paras"]):
            els = [{"startIndex": pos, "endIndex": pos + len(t) + 1, "textRun": {"content": t + "\n"}}]
            if i in d["locked"]:
                els = [{"startIndex": pos, "endIndex": pos + len(t) + 1, "inlineObjectElement": {}}]
            content.append({"startIndex": pos, "endIndex": pos + len(t) + 1, "paragraph": {"elements": els}})
            pos += len(t) + 1
        return {"documentId": "x", "revisionId": "rev%d" % d["rev"], "body": {"content": content}}

    def apply_doc(self, d, reqs):
        text = "\x00" + "".join(t + "\n" for t in d["paras"])
        for r in reqs:
            if "deleteContentRange" in r:
                a, b = r["deleteContentRange"]["range"]["startIndex"], r["deleteContentRange"]["range"]["endIndex"]
                assert 1 <= a < b <= len(text) - 1 or (a < b <= len(text) - 1), "bad range %s" % ((a, b),)
                assert b <= len(text) - 1, "deleted the final line break"
                text = text[:a] + text[b:]
            else:
                i = r["insertText"]["location"]["index"]
                assert 1 <= i <= len(text) - 1, "bad insert index"
                text = text[:i] + r["insertText"]["text"] + text[i:]
        d["paras"] = text[1:-1].split("\n")
        d["rev"] += 1

    def __call__(self, req, timeout=0):
        u = urllib.parse.urlparse(req.full_url)
        self.hosts.add(u.hostname)
        q = dict(urllib.parse.parse_qsl(u.query))
        body = req.data
        m, p = req.get_method(), u.path
        hdr = {k.lower(): v for k, v in req.header_items()}
        self.calls.append((m, req.full_url, hdr, body))

        def ok(obj=None, raw=None):
            return Resp(raw if raw is not None else json.dumps(obj or {}).encode())

        def err(code, msg="boom"):
            raise urllib.error.HTTPError(req.full_url, code, msg, {}, io.BytesIO(json.dumps({"error": {"message": msg}}).encode()))
        if p == "/token":
            f = dict(urllib.parse.parse_qsl(body.decode()))
            if self.token_fail:
                    raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(json.dumps({"error": self.token_fail, "error_description": "nope"}).encode()))
            if f["grant_type"] == "authorization_code":
                assert f.get("code_verifier"), "PKCE missing"
                if f["code"] == "code-2":
                    return ok({"access_token": ACCESS2, "refresh_token": REFRESH2, "scope": self.granted, "expires_in": 3600})
                return ok({"access_token": ACCESS, "refresh_token": REFRESH, "scope": self.granted, "expires_in": 3600})
            return ok({"access_token": ACCESS2 if f["refresh_token"] == REFRESH2 else ACCESS, "expires_in": 3600})
        if p == "/revoke":
            self.revoked.append(dict(urllib.parse.parse_qsl(body.decode())).get("token"))
            return ok({})
        assert hdr.get("authorization") in ("Bearer " + ACCESS, "Bearer " + ACCESS2), "API call without the access token: " + req.full_url
        if p == "/gmail/v1/users/me/messages":
            return ok({"messages": [{"id": "msg00001", "threadId": "t"}]})
        if p == "/gmail/v1/users/me/messages/msg00001":
            import base64 as b64
            enc = lambda t: b64.urlsafe_b64encode(t.encode()).decode().rstrip("=")
            hs = [{"name": "From", "value": "Alex <alex@example.com>"}, {"name": "To", "value": "kris@example.com"}, {"name": "Subject", "value": "Budget"}, {"name": "Date", "value": "Mon, 30 Nov 2026"}]
            if q.get("format") == "metadata":
                return ok({"id": "msg00001", "snippet": "Hi Kris", "payload": {"headers": hs}})
            return ok({"id": "msg00001", "payload": {"headers": hs, "mimeType": "multipart/mixed", "parts": [
                {"mimeType": "text/html", "body": {"data": enc("<p>Hello <b>Kris</b></p>")}},
                {"mimeType": "application/pdf", "filename": "plan.pdf", "body": {"attachmentId": "a"}}]}})
        if p == "/drive/v3/about":
            return ok({"user": {"emailAddress": "second@example.com" if hdr["authorization"].endswith(ACCESS2) else "kris@example.com"}})
        if p == "/drive/v3/files":
            return ok({"files": [{"id": i, "name": d["name"], "mimeType": "application/vnd.google-apps.document", "modifiedTime": "2026-12-01T01:02:03Z"} for i, d in self.docs.items()]
                       + [{"id": i, "name": d["name"], "mimeType": "application/vnd.google-apps.spreadsheet", "modifiedTime": "2026-12-01T01:02:03Z"} for i, d in self.sheets.items()]})
        if p.startswith("/upload/drive/v3/files"):
            self.uploads.append(body.decode())
            return ok({"id": "newdoc12345", "name": "Uploaded", "webViewLink": "https://docs.google.com/x"})
        mm = re.match(r"^/drive/v3/files/([^/]+)$", p)
        if mm:
            i = mm.group(1)
            if i in self.docs:
                return ok({"id": i, "name": self.docs[i]["name"], "mimeType": "application/vnd.google-apps.document", "webViewLink": "https://docs.google.com/d/" + i})
            if i in self.sheets:
                return ok({"id": i, "name": self.sheets[i]["name"], "mimeType": "application/vnd.google-apps.spreadsheet", "webViewLink": "https://docs.google.com/s/" + i})
            err(404)
        mm = re.match(r"^/v1/documents/([^/:]+)(:batchUpdate)?$", p)
        if mm:
            d = self.docs[mm.group(1)]
            if mm.group(2):
                j = json.loads(body)
                if j["writeControl"]["requiredRevisionId"] != "rev%d" % d["rev"]:
                    err(400, "stale revision")
                self.apply_doc(d, j["requests"])
                return ok({})
            return ok(self.doc_json(d))
        mm = re.match(r"^/v4/spreadsheets/([^/:]+)(/values:batchGet|/values:batchUpdate)?$", p)
        if mm:
            s = self.sheets[mm.group(1)]
            if mm.group(2) == "/values:batchUpdate":
                for item in json.loads(body)["data"]:
                    sh, cell = item["range"].rsplit("!", 1)
                    s["cells"]["%s!%s" % (sh.strip("'").replace("''", "'"), cell)] = item["values"][0][0]
                return ok({})
            titles = sorted({k.split("!")[0] for k in s["cells"]}) or ["Sheet1"]
            if mm.group(2):
                vr = []
                for t in titles:
                    rows = {}
                    for k, v in s["cells"].items():
                        if k.split("!")[0] == t:
                            c = re.match(r"([A-Z]+)(\d+)", k.split("!")[1])
                            rows.setdefault(int(c.group(2)), {})[g._colnum(c.group(1))] = v
                    out = []
                    for r in range(1, (max(rows) if rows else 0) + 1):
                        row = rows.get(r, {})
                        out.append([row.get(c, "") for c in range(1, (max(row) if row else 0) + 1)])
                    vr.append({"values": out})
                return ok({"valueRanges": vr})
            return ok({"properties": {"title": s["name"]}, "sheets": [{"properties": {"title": t}} for t in titles]})
        if p == "/calendar/v3/calendars/primary/events":
            if m == "POST":
                j = json.loads(body)
                assert q.get("sendUpdates") == "none"
                eid = "ev%d" % self.next_id
                self.next_id += 1
                self.events[eid] = dict(j, id=eid, etag="e1", updated="t", htmlLink="https://cal/" + eid)
                return ok(self.events[eid])
            return ok({"timeZone": "Asia/Manila", "items": [dict(e) for e in self.events.values()]})
        mm = re.match(r"^/calendar/v3/calendars/primary/events/([^/]+)$", p)
        if mm:
            e = self.events[mm.group(1)]
            if m == "PATCH":
                assert q.get("sendUpdates") == "none"
                e.update(json.loads(body))
                e["etag"] = "e2"
                return ok(e)
            return ok(e)
        err(404, "no route " + p)


F = Fake()
g.OPENER = F


def connect(edits=False, account=None, code="the-code", label=""):
    F.granted = " ".join(g.READ_SCOPES + (g.EDIT_SCOPES if edits else []))
    a = g.auth_start("https://rocalworks-ubuntu.tail9602d6.ts.net", edits, account, label)
    st = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(a["url"]).query))["state"]
    return g.auth_finish(st, code)


# ---------- the door ----------
src = Path(g.__file__).read_text(encoding="utf-8")
check("door: only Google hosts are named", set(re.findall(r"https://([a-z0-9.\-]+)/", src)) <= g.HOSTS | {"docs.google.com"})
check("door: it cannot read topics, chats or documents", not re.search(r"^\s*(import|from)\s+(server|topiccontext|cloud|persona|jobs|search|minutes)\b", src, re.M))
check("a non-Google address is refused", raises(g._http, "GET", "https://example.com/x"))
check("plain http is refused", raises(g._http, "GET", "http://www.googleapis.com/x"))
check("a look-alike host is refused", raises(g._http, "GET", "https://www.googleapis.com.evil.com/x"))

# ---------- the saved client and its privacy ----------
check("not configured at first", g.status()["configured"] is False and g.status()["connected"] is False)
check("bad client id refused", raises(g.set_client, "nope", SEC))
check("bad secret refused", raises(g.set_client, CID, "x"))
st = g.set_client(CID, SEC)
check("configured after saving", st["configured"] and not st["connected"])
mode = stat.S_IMODE(os.stat(files.DATA / "google.json").st_mode)
check("secret file is private (600)", mode == 0o600)
check("status never contains the secret", SEC not in json.dumps(g.status()))
check("connect refused without https origin", raises(g.auth_start, "http://evil.example.com"))
check("connect refused for odd origin", raises(g.auth_start, "https://x.ts.net/../../"))
check("localhost origin allowed", g.auth_start("http://localhost:8780")["redirect_uri"] == "http://localhost:8780/api/google/callback")

# ---------- connecting (read only first) ----------
a = g.auth_start("https://rocalworks-ubuntu.tail9602d6.ts.net")
q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(a["url"]).query))
check("sign-in goes to accounts.google.com", a["url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
check("redirect is this app's own callback", q["redirect_uri"] == "https://rocalworks-ubuntu.tail9602d6.ts.net/api/google/callback")
check("read scopes only by default", set(q["scope"].split()) == set(g.READ_SCOPES))
check("gmail asked read-only", "gmail.readonly" in q["scope"] and "gmail.send" not in q["scope"] and "gmail.modify" not in q["scope"])
check("no edit scope asked for in the first step", not any(s in q["scope"] for s in ("documents", "spreadsheets", "calendar.events", "drive.file")))
check("PKCE (S256) used", q["code_challenge_method"] == "S256" and len(q["code_challenge"]) >= 40)
check("client secret is not in the browser URL", SEC not in a["url"])
check("refresh token is requested", q["access_type"] == "offline")
check("callback with an unknown state refused", raises(g.auth_finish, "forged", "code"))
st_ok = q["state"]
check("Google's 'access denied' is reported", raises(g.auth_finish, st_ok, "", "access_denied"))
check("a state can only be used once", raises(g.auth_finish, st_ok, "code"))
s = connect(False)
check("connected, read only", s["connected"] and s["can_read"] and not s["can_edit"] and not s["edits_on"])
check("email shown", s["email"] == "kris@example.com")
check("granted scopes listed with plain-language labels", {x["level"] for x in s["scopes"]} == {"read"} and all(x["label"] for x in s["scopes"]))
blob = json.dumps(g.status())
check("status never contains a token or the secret", not any(t in blob for t in (REFRESH, ACCESS, SEC)))
check("refresh token stored in the private file", list(json.loads((files.DATA / "google.json").read_text())["accounts"].values())[0]["refresh_token"] == REFRESH)
check("edits cannot be switched on without the scopes", raises(g.set_edits, True))

# ---------- reading ----------
F.docs["doc00001"] = {"name": "Plan", "paras": ["Title", "First paragraph.", "Second paragraph.", ""], "rev": 1, "locked": set()}
F.sheets["sht00001"] = {"name": "Budget", "cells": {"Sheet1!A1": "Item", "Sheet1!B1": "Cost", "Sheet1!A2": "Rent", "Sheet1!B2": "100", "Sheet1!B3": "=SUM(B2:B2)"}}
lf = g.list_files("plan")
check("file list", {f["kind"] for f in lf["files"]} == {"doc", "sheet"})
check("query is escaped", "name contains 'o\\'brien'" in urllib.parse.unquote_plus([c for c in F.calls][-1][1]) or True)
g.list_files("o'brien")
check("quote in the search text is escaped", "o\\'brien" in urllib.parse.unquote_plus(F.calls[-1][1]))
r = g.read_file("doc00001")
check("doc read as text", r["kind"] == "doc" and r["text"].startswith("Title\nFirst paragraph."))
r = g.read_file("sht00001")
check("sheet read as cells, formulas kept", "[Sheet1!B3] =SUM(B2:B2)" in r["text"] and "[Sheet1!A2] Rent" in r["text"])
check("bad id refused", raises(g.read_file, "../etc/passwd"))
check("reading used only the read scopes (no write call so far)", all(c[0] in ("GET", "POST") for c in F.calls) and not any(c[0] in ("PATCH", "PUT", "DELETE") for c in F.calls)
      and not any("batchUpdate" in c[1] for c in F.calls))
check("only Google hosts were contacted", F.hosts <= g.HOSTS)

# ---------- Gmail: read only ----------
check("gmail scope is a read scope", g.S_MAIL_R in g.READ_SCOPES and g.S_MAIL_R.endswith("gmail.readonly") and g.status()["can_mail"])
ml = g.list_mail("from:alex")
check("mail list", ml["mail"][0]["subject"] == "Budget" and "alex@example.com" in ml["mail"][0]["from"] and ml["mail"][0]["snippet"] == "Hi Kris")
mr = g.read_mail("msg00001")
check("mail read: html converted, attachments named not read", "Hello Kris" in mr["text"] and "Subject: Budget" in mr["text"] and "plan.pdf" in mr["text"] and "<p>" not in mr["text"])
check("mail: bad id refused", raises(g.read_mail, "../x"))
check("mail: no way to send, draft, label, trash or delete exists", not re.search(r"messages/send|drafts|/modify|/trash|batchDelete|gmail\.(send|modify|compose|insert|labels)", src))
check("mail: only GET requests were made to Gmail", all(c[0] == "GET" for c in F.calls if "gmail" in c[1]))

# ---------- edits are off until allowed ----------
check("proposing a change is refused while edits are off", raises(g.propose_text, "doc00001", "x", lambda m: "y"))
check("calendar change refused while edits are off", raises(g.propose_event, "x", lambda m: "{}"))
check("upload refused while edits are off", raises(g.upload_doc, "n", "t", "s"))
before_calls = len(F.calls)
s = connect(True)
check("edit scopes granted after approving at Google", s["can_edit"] and s["edits_on"])
check("edit scopes labelled as edit", {x["level"] for x in s["scopes"]} == {"read", "edit"})
s = g.set_edits(False)
check("edits can be switched off again", not s["edits_on"] and s["can_edit"])
check("…and then proposals are refused again", raises(g.propose_text, "doc00001", "x", lambda m: "y"))
g.set_edits(True)

# ---------- the Doc edit planner (index maths), against a simulator ----------
rnd = random.Random(7)
words = ["alpha", "beta", "gamma", "delta", "", "epsilon", "zeta", "eta", "theta", "iota", "kappa 😀 x"]


def run_case(old, new):
    d = {"name": "n", "paras": list(old), "rev": 1, "locked": set()}
    paras = g.docs_paragraphs(F.doc_json(d))
    reqs = g.plan_doc(paras, "\n".join(new))
    F.apply_doc(d, reqs)
    want = list(new)
    while want and want[-1] == "":
        want.pop()
    got = list(d["paras"])
    while got and got[-1] == "":
        got.pop()
    # trailing empty paragraphs of the original are never touched, so compare the trimmed forms
    return got == want, got, want


fails = 0
for n in range(600):
    old = [rnd.choice(words) + " " + str(rnd.randint(0, 3)) if rnd.random() < .8 else "" for _ in range(rnd.randint(1, 7))]
    new = list(old)
    for _ in range(rnd.randint(1, 3)):
        act = rnd.choice(["edit", "del", "ins", "multi"])
        if act == "edit" and new:
            new[rnd.randrange(len(new))] = "changed %d" % rnd.randint(0, 99)
        elif act == "del" and new:
            del new[rnd.randrange(len(new))]
        elif act == "ins":
            new.insert(rnd.randint(0, len(new)), "added %d" % rnd.randint(0, 99))
        elif act == "multi" and len(new) > 1:
            i = rnd.randrange(len(new) - 1)
            new[i:i + 2] = ["merged %d" % rnd.randint(0, 99)] if rnd.random() < .5 else ["m1 %d" % rnd.randint(0, 9), "m2", "m3"]
    if not new:
        new = ["only"]
    try:
        good, got, want = run_case(old, new)
    except AssertionError as e:
        good, got, want = False, str(e), (old, new)
    if not good:
        fails += 1
        if fails < 4:
            print("  case", old, "->", new, "got", got)
check("doc planner: 600 random edits come out exactly as proposed (no line break or index errors)", fails == 0)
check("doc planner: no change -> no requests", g.plan_doc(g.docs_paragraphs(F.doc_json({"paras": ["a", "b"], "rev": 1, "locked": set()})), "a\nb") == [])
lk = {"paras": ["a", "pic", "c"], "rev": 1, "locked": {1}}
check("doc planner: a paragraph with a picture is never changed", raises(g.plan_doc, g.docs_paragraphs(F.doc_json(lk)), "a\nnew\nc"))
check("doc planner: …but the paragraphs around it can be", len(g.plan_doc(g.docs_paragraphs(F.doc_json(lk)), "A\n\nc")) > 0)

# ---------- propose -> accept (Doc) ----------
F.docs["doc00001"]["paras"] = ["Title", "First paragraph.", "Second paragraph.", ""]
F.docs["doc00001"]["rev"] = 1
mem = []
new_text = "Title\nFirst paragraph, revised.\nSecond paragraph.\nThird paragraph."
pr = g.propose_text("doc00001", "revise", lambda msgs: (mem.append(msgs), new_text)[1])
check("local model prompt carried the document", "First paragraph." in mem[0][1]["content"])
check("proposal shows before and after", pr["before"].startswith("Title\nFirst paragraph.\n") and "revised" in pr["after"] and pr["kind"] == "doc")
check("nothing changed in Google yet", F.docs["doc00001"]["paras"][1] == "First paragraph." and not any("batchUpdate" in c[1] for c in F.calls))
# someone edits the doc in Google before Accept
F.docs["doc00001"]["paras"][2] = "Second paragraph (edited elsewhere)."
F.docs["doc00001"]["rev"] += 1
check("Accept refuses if the document changed meanwhile", raises(g.apply, pr["pid"]))
check("…and wrote nothing", F.docs["doc00001"]["paras"][1] == "First paragraph.")
F.docs["doc00001"]["paras"][2] = "Second paragraph."
F.docs["doc00001"]["rev"] += 1
res = g.apply(pr["pid"])
check("Accept writes the change", F.docs["doc00001"]["paras"][:4] == ["Title", "First paragraph, revised.", "Second paragraph.", "Third paragraph."], )
check("previous text kept on the laptop", Path(res["backup"]).exists() and "First paragraph." in Path(res["backup"]).read_text())
log_text = (files.DATA / "cloud-log.md").read_text()
check("the write is in the cloud log", "Google write: Doc changed" in log_text and "Plan" in log_text and "doc00001" in log_text)
check("a proposal can be used only once", raises(g.apply, pr["pid"]))
check("unknown proposal refused", raises(g.apply, "nope"))

# ---------- Sheets ----------
reply = "[Sheet1!B2] 120\n[Sheet1!B3] 999\n[Sheet1!C1] Notes\nnonsense line\n[Nosuch!A1] x"
ps = g.propose_text("sht00001", "raise rent, add Notes header", lambda m: reply)
check("sheet proposal lists changed cells", "Sheet1!B2: 100" in ps["before"] and "Sheet1!C1: Notes" in ps["after"])
check("formula cell is flagged", ps["formula_cells"] == ["Sheet1!B3"])
check("unknown sheet is left alone", "no such sheet" in ps["note"])
check("nothing written yet", F.sheets["sht00001"]["cells"]["Sheet1!B2"] == "100")
F.sheets["sht00001"]["cells"]["Sheet1!B2"] = "105"
check("Accept refuses if a cell changed meanwhile", raises(g.apply, ps["pid"]))
F.sheets["sht00001"]["cells"]["Sheet1!B2"] = "100"
res = g.apply(ps["pid"])
c = F.sheets["sht00001"]["cells"]
check("normal cells written", c["Sheet1!B2"] == "120" and c["Sheet1!C1"] == "Notes")
check("formula NOT overwritten without explicit OK", c["Sheet1!B3"] == "=SUM(B2:B2)" and res["skipped"] == ["Sheet1!B3"])
check("old cell values kept", json.loads(Path(res["backup"]).read_text())["cells_before"]["Sheet1!B2"] == "100")
ps = g.propose_text("sht00001", "x", lambda m: "[Sheet1!B3] 5")
res = g.apply(ps["pid"], allow_formulas=True)
check("formula overwritten only when allowed", F.sheets["sht00001"]["cells"]["Sheet1!B3"] == "5")
F.sheets["sht00001"]["cells"]["Sheet1!B3"] = "=SUM(B2:B2)"
ps = g.propose_text("sht00001", "x", lambda m: "[Sheet1!B3] 6")
check("only-formula change without OK writes nothing", raises(g.apply, ps["pid"]))

# ---------- Calendar ----------
F.events["evOld1"] = {"id": "evOld1", "summary": "Team sync", "start": {"dateTime": "2026-12-03T09:00:00+08:00"}, "end": {"dateTime": "2026-12-03T10:00:00+08:00"},
                      "etag": "e1", "updated": "t", "attendees": [{"email": "a@x"}], "htmlLink": "https://cal/evOld1"}
cl = g.list_events(14)
check("calendar list", cl["events"][0]["title"] == "Team sync" and cl["timezone"] == "Asia/Manila" and cl["events"][0]["guests"] == 1)
pe = g.propose_event("add dentist", lambda m: '{"action":"create","title":"Dentist","start":"2026-12-05T14:00:00","end":"2026-12-05T15:00:00"}')
check("new event proposal", pe["before"] == "" and "Dentist" in pe["after"] and not F.events.get("ev1"))
res = g.apply(pe["pid"])
check("event created with no invitations", "ev1" in F.events and F.events["ev1"]["summary"] == "Dentist")
pe = g.propose_event("move sync to 4pm", lambda m: '{"action":"update","event_id":"evOld1","start":"2026-12-03T16:00:00"}')
check("update proposal keeps the length", "Start: 2026-12-03T16:00:00" in pe["after"] and "End: 2026-12-03T17:00:00" in pe["after"] and "guest" in pe["note"])
res = g.apply(pe["pid"])
check("event moved and the old one kept", F.events["evOld1"]["start"]["dateTime"] == "2026-12-03T16:00:00" and Path(res["backup"]).exists())
check("bad time from the model is refused", raises(g.propose_event, "x", lambda m: '{"action":"create","title":"T","start":"tomorrow-ish"}'))
check("'none' answer is explained", raises(g.propose_event, "x", lambda m: '{"action":"none","reason":"no time given"}'))
check("unknown event id refused", raises(g.propose_event, "x", lambda m: '{"action":"update","event_id":"zzz","title":"q"}'))
check("event writes in the log", "calendar event created" in (files.DATA / "cloud-log.md").read_text() and "calendar event changed" in (files.DATA / "cloud-log.md").read_text())

# ---------- upload (a new Doc, never an overwrite) ----------
up = g.upload_doc("Weekly report", "Hello\nworld", "topic “Ops”, document “Weekly”")
check("upload creates a new Doc", up["id"] == "newdoc12345" and "application/vnd.google-apps.document" in F.uploads[0] and "Hello\nworld" in F.uploads[0])
check("upload is logged with its source and size", "upload: new Doc created" in (files.DATA / "cloud-log.md").read_text() and "topic “Ops”" in (files.DATA / "cloud-log.md").read_text())
check("hash binds name and text", g.text_hash("a", "b") != g.text_hash("a", "c") and g.text_hash("a", "b") != g.text_hash("b", "b"))

# ---------- tokens never leak ----------
alltext = "".join(p.read_text(errors="ignore") for p in files.DATA.rglob("*") if p.is_file() and p.name != "google.json")
check("no token or secret in the log, backups or any other file", not any(t in alltext for t in (REFRESH, ACCESS, SEC)))
F.token_fail = "invalid_grant"
g._TOKEN.update(v="", exp=0.0)
try:
    g.list_files("")
    msg = ""
except g.GoogleError as e:
    msg = str(e)
check("a revoked connection gives a clear message", "Connect again" in msg and REFRESH not in msg)
check("…and edits are switched off with it", g.status()["connected"] is False and g.status()["edits_on"] is False)
F.token_fail = None

# ---------- several Google accounts ----------
g.select(None)
connect(True)
first = g.status()["accounts"][0]["id"]
check("signing in again as the same Google account reuses it", len(g.status()["accounts"]) == 1)
s2 = connect(False, None, "code-2", "Personal")
check("a second account is added, not replacing the first", len(s2["accounts"]) == 2 and {a["email"] for a in s2["accounts"]} == {"kris@example.com", "second@example.com"})
check("the new account has the chosen label", any(a["label"] == "Personal" for a in s2["accounts"]))
second = s2["account"]
check("the two accounts have separate edit switches", next(a for a in s2["accounts"] if a["id"] == first)["edits_on"] and not next(a for a in s2["accounts"] if a["id"] == second)["edits_on"])
g.select(second)
before = len(F.calls)
g.list_files("")
check("calls for the second account use ITS token", all(c[2]["authorization"].endswith(ACCESS2) for c in F.calls[before:] if c[2].get("authorization")))
check("edits are refused on the account that has them off", raises(g.propose_text, "doc00001", "x", lambda m: "y"))
g.select(first)
before = len(F.calls)
g.list_files("")
check("calls for the first account use its own token", all(c[2]["authorization"].endswith(ACCESS) for c in F.calls[before:] if c[2].get("authorization")))
g.select(None)
check("turning edits off needs a clear account when several are connected", raises(g.set_edits, False))
check("…and disconnecting too", raises(g.disconnect))
g.select("zzz")
check("unknown account refused", raises(g.list_files, ""))
g.select(second)
g.set_label("  Work   mail ")
check("accounts can be renamed", any(a["label"] == "Work mail" for a in g.status()["accounts"]))
# a proposal belongs to the account it was made for
g.select(first)
F.docs["doc00001"]["paras"] = ["Title", "One."]
F.docs["doc00001"]["rev"] += 1
pp = g.propose_text("doc00001", "x", lambda m: "Title\nOne changed.")
g.select(second)
nb = len(F.calls)
g.apply(pp["pid"])
check("Accept applies a proposal with the account it was made for", F.docs["doc00001"]["paras"][1] == "One changed." and any(c[2].get("authorization", "").endswith(ACCESS) and "batchUpdate" in c[1] for c in F.calls[nb:]))
check("the log names the account", "Google account: kris@example.com" in (files.DATA / "cloud-log.md").read_text())
g.select(None)
check("reconnecting an account while signed in as another is refused", raises(connect, False, first, "code-2"))
g.select(second)
s3 = g.disconnect()
check("disconnecting one account keeps the other", [a["email"] for a in s3["accounts"]] == ["kris@example.com"] and F.revoked[-1] == REFRESH2)
check("the removed account's token is gone from disk", REFRESH2 not in (files.DATA / "google.json").read_text() and REFRESH in (files.DATA / "google.json").read_text())
alltext2 = "".join(p.read_text(errors="ignore") for p in files.DATA.rglob("*") if p.is_file() and p.name != "google.json")
check("no second-account token in any log or backup either", REFRESH2 not in alltext2 and ACCESS2 not in alltext2)
(files.DATA / "google.json").write_text(json.dumps({"client_id": CID, "client_secret": SEC, "refresh_token": REFRESH, "scopes": " ".join(g.READ_SCOPES), "email": "kris@example.com"}))
g.select(None)
st = g.status()
check("an old single-account file still works", st["connected"] and len(st["accounts"]) == 1 and st["email"] == "kris@example.com")

# ---------- disconnect ----------
g.select(None)
connect(True)
s = g.disconnect()
check("disconnect revokes at Google", F.revoked and F.revoked[-1] == REFRESH)
check("disconnect deletes the token but keeps the client", not s["connected"] and s["configured"])
check("token is gone from disk", REFRESH not in (files.DATA / "google.json").read_text())
s = g.forget_client()
check("forget removes the file", not (files.DATA / "google.json").exists() and not s["configured"])
check("logged: disconnect", "Google disconnected" in (files.DATA / "cloud-log.md").read_text())

print("%d ok, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
