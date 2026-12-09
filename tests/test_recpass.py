"""Tests for recording passes: a recording keeps going while the app is locked, and the pass can do nothing else.
Uses a temporary data folder and a throwaway server. Run: python3 test_recpass.py"""
import http.client, json, os, shutil, sys, tempfile, threading
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-rectest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import auth, recpass, server   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

# ---- the pass itself
p = recpass.issue("abc123", "Topic", now=1000)
check("a pass works for its own recording", recpass.check(p, "/api/meeting/chunk", "abc123", "Topic", now=1001))
check("not for another recording", not recpass.check(p, "/api/meeting/chunk", "zzz999", "Topic", now=1002))
check("not for another topic", not recpass.check(p, "/api/meeting/chunk", "abc123", "Other", now=1003))
check("not for reading (status, live text, audio)", not any(recpass.check(p, x, "abc123", "Topic", now=1004) for x in ("/api/meeting/status", "/api/meeting/audio", "/api/topics", "/api/meeting/summarize")))
check("a made-up pass does nothing", not recpass.check("made-up", "/api/meeting/chunk", "abc123", "Topic", now=1005))
check("each piece of audio keeps it alive", recpass.check(p, "/api/meeting/chunk", "abc123", "Topic", now=1005 + recpass.IDLE - 10))
check("it ends after 30 minutes with no audio", not recpass.check(p, "/api/meeting/chunk", "abc123", "Topic", now=1005 + 2 * recpass.IDLE + 10))
p2 = recpass.issue("long1", "T", now=0)
t = 0
while t < recpass.MAX_AGE - 600:
    t += 600; recpass.check(p2, "/api/meeting/chunk", "long1", "T", now=t)
check("a long meeting is fine for hours", recpass.check(p2, "/api/meeting/chunk", "long1", "T", now=t))
check("but no pass lasts beyond 8 hours", not recpass.check(p2, "/api/meeting/chunk", "long1", "T", now=recpass.MAX_AGE + 1))
p3 = recpass.issue("end1", "T"); recpass.end(mid="end1")
check("finishing or cancelling ends it", not recpass.check(p3, "/api/meeting/chunk", "end1", "T"))
check("only a hash is kept in memory", p not in json.dumps(recpass.PASSES))

# ---- the real server
from http.server import ThreadingHTTPServer
server.AUTH = auth.Auth(server.DATA)
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
server.save_topics([{"name": "Secret", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "CONFIDENTIAL-TASK", "status": "todo"})]}])
live_started = []
server.live.start = lambda *a, **k: live_started.append(a)     # no speech model in this test
server.live.get = lambda mid: None
def req(method, path, body=None, cookie=None, raw=None, ctype=None, rec=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {}
    if cookie: h["Cookie"] = cookie
    if rec: h["X-AWA-Rec"] = rec
    data = raw if raw is not None else (json.dumps(body) if body is not None else None)
    h["Content-Type"] = ctype or "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse(); txt = r.read()
    try: j = json.loads(txt)
    except ValueError: j = None
    return r.status, j, r, txt

server.AUTH.set_pin("314159")
code, j, r, _ = req("POST", "/api/auth/login", {"pin": "314159"})
ck = r.getheader("Set-Cookie").split(";")[0]
code, j, _, _ = req("POST", "/api/meeting/warm", {"topic": "Secret", "id": "rec1"}, cookie=ck)
rp = j.get("pass", "")
check("starting a recording (signed in) gives a pass", code == 200 and len(rp) > 20)
check("a stranger cannot get a pass", req("POST", "/api/meeting/warm", {"topic": "Secret", "id": "rec2"})[0] == 401)
code, j, _, _ = req("POST", "/api/meeting/chunk?topic=Secret&id=rec1&seq=0", raw=b"a" * 3000, ctype="audio/webm", cookie=ck)
check("signed in, the first piece arrives as always", code == 200 and j["next"] == 1)

req("POST", "/api/auth/logout", {}, cookie=ck)                 # the 🔒 button (or the auto-lock) happens now
check("after locking, the app's data is refused", req("GET", "/api/topics", cookie=ck)[0] == 401)
code, j, _, _ = req("POST", "/api/meeting/chunk?topic=Secret&id=rec1&seq=1", raw=b"b" * 3000, ctype="audio/webm", rec=rp)
check("LOCKED: the recording keeps arriving with its pass", code == 200 and j["next"] == 2 and set(j) <= {"ok", "next", "id"})
audio = next((server.DATA / "topics" / "secret" / "meetings" / "rec1").glob("audio.*"))
check("and both pieces are in the file, in order", audio.read_bytes() == b"a" * 3000 + b"b" * 3000)
check("LOCKED: the pass does not open the live transcript", req("GET", "/api/meeting/status?id=rec1", rec=rp)[0] == 401)
check("LOCKED: the pass does not open the topics", req("GET", "/api/topics", rec=rp)[0] == 401)
check("LOCKED: the pass does not open other posts", req("POST", "/api/meeting/summarize?topic=Secret&id=rec1", {"topic": "Secret", "id": "rec1"}, rec=rp)[0] == 401)
check("LOCKED: the pass is not good for another recording", req("POST", "/api/meeting/chunk?topic=Secret&id=other&seq=0", raw=b"c" * 3000, ctype="audio/webm", rec=rp)[0] == 401
      and not (server.DATA / "topics" / "secret" / "meetings" / "other").exists())
check("LOCKED: the pass is not good for another topic", req("POST", "/api/meeting/chunk?topic=Public&id=rec1&seq=2", raw=b"c" * 3000, ctype="audio/webm", rec=rp)[0] == 401)
check("LOCKED: finishing with a different recording in the body is refused",
      req("POST", "/api/meeting/finish?topic=Secret&id=rec1", {"topic": "Secret", "id": "someoneelse"}, rec=rp)[0] == 401)
check("LOCKED: a forged pass is refused", req("POST", "/api/meeting/chunk?topic=Secret&id=rec1&seq=2", raw=b"c" * 3000, ctype="audio/webm", rec="forged")[0] == 401)

started = []
server.meeting_start = lambda mid, topic, title, *a: started.append((mid, topic, title)) or {"id": mid, "topic": topic, "title": title, "state": "queued", "started": 0}
code, j, _, _ = req("POST", "/api/meeting/finish?topic=Secret&id=rec1", {"topic": "Secret", "id": "rec1", "title": "Board"}, rec=rp)
check("LOCKED: finishing starts the transcription", code == 200 and started == [("rec1", "Secret", "Board")] and j == {"id": "rec1", "state": "queued"})
check("and the pass ends with it", req("POST", "/api/meeting/chunk?topic=Secret&id=rec1&seq=2", raw=b"c" * 3000, ctype="audio/webm", rec=rp)[0] == 401)

# cancelling while locked
code, j, r, _ = req("POST", "/api/auth/login", {"pin": "314159"}); ck = r.getheader("Set-Cookie").split(";")[0]
rp2 = req("POST", "/api/meeting/warm", {"topic": "Secret", "id": "rec3"}, cookie=ck)[1]["pass"]
req("POST", "/api/meeting/chunk?topic=Secret&id=rec3&seq=0", raw=b"x" * 3000, ctype="audio/webm", rec=rp2, cookie=ck)
req("POST", "/api/auth/logout", {}, cookie=ck)
code, j, _, _ = req("POST", "/api/meeting/cancel?topic=Secret&id=rec3", {"topic": "Secret", "id": "rec3"}, rec=rp2)
check("LOCKED: a recording can still be thrown away", code == 200 and not (server.DATA / "topics" / "secret" / "meetings" / "rec3").exists())
check("and its pass ends", req("POST", "/api/meeting/chunk?topic=Secret&id=rec3&seq=0", raw=b"x" * 3000, ctype="audio/webm", rec=rp2)[0] == 401)

# signed in, the header changes nothing
code, j, r, _ = req("POST", "/api/auth/login", {"pin": "314159"}); ck = r.getheader("Set-Cookie").split(";")[0]
check("signed in, a stray pass header is harmless", req("GET", "/api/topics", cookie=ck, rec="forged")[0] == 200)

# light/dark is shared by every device: kept on the laptop
check("no theme saved yet: the status says nothing (each device keeps its own until one is chosen)", "theme" not in req("GET", "/api/auth/status")[1])
check("a stranger cannot change it", req("POST", "/api/settings/set", {"theme": "dark"})[0] == 401)
req("POST", "/api/settings/set", {"theme": "light"}, cookie=ck)
check("chosen on one device, every device (even at the lock screen) sees it", req("GET", "/api/auth/status")[1].get("theme") == "light")
req("POST", "/api/settings/set", {"theme": "purple"}, cookie=ck)
check("a made-up theme is ignored", req("GET", "/api/auth/status")[1].get("theme") == "light")

srv.shutdown()
shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
