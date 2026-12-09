"""Tests for the app PIN: hashing, sessions, the guessing slow-down, and that the server really refuses data without a sign-in.
Uses a temporary data folder. Run: python3 test_auth.py"""
import http.client, json, os, shutil, stat, sys, tempfile, threading
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-authtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import auth, server   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

# ---- the Auth class, with a clock we control
now = {"t": 1_000_000.0}
a = auth.Auth(work, clock=lambda: now["t"])
check("no PIN at first, and then every device counts as signed in", not a.pin_set() and a.valid("") and a.valid("anything"))
check("login with no PIN set gives nothing", a.login("1234") is None)
check("a too-short PIN is refused", raises(lambda: a.set_pin("12"), auth.AuthError))
check("a too-long PIN is refused", raises(lambda: a.set_pin("x" * 65), auth.AuthError))
a.set_pin("482913")
raw = (work / "auth.json").read_text()
check("a PIN can be set", a.pin_set())
check("the PIN itself is never stored", "482913" not in raw and "hash" in raw and "salt" in raw)
check("the file is readable only by its owner", stat.S_IMODE((work / "auth.json").stat().st_mode) == 0o600)
check("once a PIN is set, a device without a session is locked out", not a.valid("") and not a.valid("guess"))
tok = a.login("482913")
check("the right PIN gives a session code", tok and a.valid(tok))
check("session codes are stored only as hashes", tok not in (work / "auth.json").read_text())
check("a wrong PIN gives nothing", a.login("000000") is None)
check("a session is rejected after it expires (30 days)", (lambda: (now.__setitem__("t", now["t"] + 31 * 86400), not a.valid(tok))[1])())
now["t"] = 1_000_000.0
tok = a.login("482913")
a.logout(tok)
check("logging out ends that session", not a.valid(tok))
t1, t2 = a.login("482913"), a.login("482913")
a.logout_all()
check("'sign out everywhere' ends every session", not a.valid(t1) and not a.valid(t2))
check("changing the PIN needs the current one", raises(lambda: a.set_pin("777777", "wrong"), auth.AuthError) and a.login("482913"))
t3 = a.login("482913")
a.set_pin("777777", "482913")
check("after a change, the old PIN stops working and old sessions end", a.login("482913") is None and not a.valid(t3) and a.login("777777"))
check("removing the PIN needs the current one", raises(lambda: a.remove_pin("nope"), auth.AuthError) and a.pin_set())
a.remove_pin("777777")
check("a removed PIN opens the app again", not a.pin_set() and a.valid(""))

# ---- guessing slow-down
a.set_pin("246810")
for i in range(4): a.check("bad%d" % i)
check("four wrong tries do not lock yet", a.check("246810") is True)
for i in range(5): a.check("bad")
try: a.check("246810"); locked = False
except auth.AuthError as e: locked, wait = True, e.wait
check("five wrong tries in a row lock sign-in, even for the right PIN", locked and wait == 30)
now["t"] += 31
check("after 30 seconds the right PIN works again", a.check("246810") is True)
for i in range(5): a.check("bad")
now["t"] += 31
for i in range(5): a.check("bad")
try: a.check("246810"); w2 = 0
except auth.AuthError as e: w2 = e.wait
check("the next lock is twice as long", w2 == 60)
for i in range(8):
    now["t"] += 1000
    for j in range(5): a.check("bad")
try: a.check("246810"); w3 = 0
except auth.AuthError as e: w3 = e.wait
check("the wait never grows past 15 minutes", w3 == 900)
now["t"] += 1000
a.check("246810")
a.remove_pin("246810")

# ---- the real server
from http.server import ThreadingHTTPServer
server.AUTH = auth.Auth(server.DATA)
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
server.save_topics([{"name": "Secret", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "CONFIDENTIAL-TASK", "status": "todo"})]}])
server.write_doc("Secret", "Memo", "local-only", "CONFIDENTIAL-DOC")
(server.DATA / "static").mkdir(exist_ok=True)
def req(method, path, body=None, cookie=None, host=None, raw=None, ctype=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {}
    if cookie: h["Cookie"] = cookie
    if host: h["Host"] = host
    data = raw if raw is not None else (json.dumps(body) if body is not None else None)
    if raw is not None and ctype: h["Content-Type"] = ctype
    elif body is not None: h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse(); txt = r.read()
    try: j = json.loads(txt)
    except ValueError: j = None
    return r.status, j, r, txt
code, j, _, _ = req("GET", "/api/topics")
check("with no PIN the app is open, as before", code == 200 and "CONFIDENTIAL-TASK" in json.dumps(j))
st0 = req("GET", "/api/auth/status")[1]
check("status says no PIN is set", st0["pin_set"] is False and st0["authed"] is True and "idle_minutes" not in st0)
code, j, r, _ = req("POST", "/api/auth/set", {"pin": "135790"})
cookie = r.getheader("Set-Cookie").split(";")[0]
check("setting a PIN signs this device in", code == 200 and cookie.startswith("awa_session=") and len(cookie) > 30)
sc = r.getheader("Set-Cookie")
check("the cookie is HttpOnly and SameSite=Strict (and Secure over https)", "HttpOnly" in sc and "SameSite=Strict" in sc and "Secure" not in sc)
code, j, r, _ = req("POST", "/api/auth/login", {"pin": "135790"}, host="rocalworks-ubuntu.tail9602d6.ts.net")
check("over the Tailscale address the cookie is HTTPS-only", code == 200 and "Secure" in (r.getheader("Set-Cookie") or ""))
code, j, r, _ = req("POST", "/api/auth/set", {"pin": "246810", "current": "wrong"}, cookie=cookie)
check("changing the PIN needs the current one (400)", code == 400 and "current PIN" in j["error"])

# every data endpoint refuses an anonymous device
anon = {}
endpoints = [("GET", "/api/topics"), ("GET", "/api/docs?topic=Secret"), ("GET", "/api/doc?topic=Secret&name=Memo"), ("GET", "/api/chat/Secret"), ("GET", "/api/jobs"),
             ("GET", "/api/settings"), ("GET", "/api/cloud/log"), ("GET", "/api/meeting/audio?topic=Secret&id=x"), ("GET", "/api/health"), ("GET", "/api/models"),
             ("GET", "/api/stt/status"), ("GET", "/api/cc/sessions"), ("GET", "/api/doc/download?topic=Secret&name=Memo"),
             ("POST", "/api/task", {"topic": "Secret", "task": {"title": "x"}}), ("POST", "/api/chat", {"topic": "Secret", "text": "hi", "cid": "z"}),
             ("POST", "/api/job", {"job": {}}), ("POST", "/api/tts", {"text": "hi"}), ("POST", "/api/cloud/send", {"action": {}, "approved": True, "hash": "x"}),
             ("POST", "/api/settings/set", {"claude_model": "x"}), ("POST", "/api/topic/delete", {"name": "Secret"}), ("POST", "/api/doc/delete", {"topic": "Secret", "name": "Memo"}),
             ("POST", "/api/settings/folder/add", {"path": "/"}), ("POST", "/api/doc/save", {"topic": "Secret", "name": "x", "body": "x"})]
for e in endpoints:
    code, j, _, txt = req(e[0], e[1], e[2] if len(e) > 2 else None)
    anon[e[1]] = (code, b"CONFIDENTIAL" in txt)
check("every data endpoint answers 401 'locked' without a sign-in", all(c == 401 for c, _ in anon.values()) and len(anon) == len(endpoints))
check("and none of them leaks a word of the data", not any(leak for _, leak in anon.values()))
code, _, _, _ = req("POST", "/api/upload?name=x.md", raw=b"hello", ctype="application/octet-stream")
check("uploads are refused without a sign-in", code == 401)
code, _, _, _ = req("POST", "/api/stt/transcribe?cid=x", raw=b"x" * 3000, ctype="audio/webm")
check("voice messages are refused without a sign-in", code == 401)
code, _, _, _ = req("POST", "/api/meeting/chunk?topic=Secret&id=aa&seq=0", raw=b"x" * 3000, ctype="audio/webm")
check("meeting recordings are refused without a sign-in", code == 401 and not (server.DATA / "topics" / "secret" / "meetings").exists())
code, _, _, _ = req("GET", "/api/topics", cookie="awa_session=forged-value")
check("a forged session code is refused", code == 401)
code, j, _, _ = req("GET", "/api/topics", cookie=cookie)
check("a signed-in device gets its data", code == 200 and "CONFIDENTIAL-TASK" in json.dumps(j))
code, j, _, _ = req("GET", "/api/doc?topic=Secret&name=Memo", cookie=cookie)
check("and its documents", code == 200 and "CONFIDENTIAL-DOC" in j["body"])
sa, sb = req("GET", "/api/auth/status")[1], req("GET", "/api/auth/status", cookie=cookie)[1]
check("status shows locked for strangers and open for the signed-in", sa["pin_set"] is True and sa["authed"] is False and sb["authed"] is True)
code, _, r, txt = req("GET", "/")
check("the app page itself still loads (it holds no data), so the lock screen can show", code in (200, 404) and b"CONFIDENTIAL" not in txt)

# signing in
code, j, _, _ = req("POST", "/api/auth/login", {"pin": "000000"})
check("a wrong PIN is a 401 with a plain message", code == 401 and j["error"] == "Wrong PIN.")
code, j, r, _ = req("POST", "/api/auth/login", {"pin": "135790"})
c2 = r.getheader("Set-Cookie").split(";")[0]
check("the right PIN signs a device in", code == 200 and req("GET", "/api/topics", cookie=c2)[0] == 200)
for i in range(5): req("POST", "/api/auth/login", {"pin": "bad"})
code, j, _, _ = req("POST", "/api/auth/login", {"pin": "135790"})
check("after five misses even the right PIN gets 429 and a wait time", code == 429 and j["wait"] > 0)
server.AUTH.locked_until = 0.0
code, _, r, _ = req("POST", "/api/auth/logout", {}, cookie=c2)
check("signing out ends that device's session only", code == 200 and "Max-Age=0" in r.getheader("Set-Cookie") and req("GET", "/api/topics", cookie=c2)[0] == 401 and req("GET", "/api/topics", cookie=cookie)[0] == 200)
code, _, r, _ = req("POST", "/api/auth/login", {"pin": "135790"})
c3 = r.getheader("Set-Cookie").split(";")[0]
code, _, r, _ = req("POST", "/api/auth/logout_all", {}, cookie=cookie)
newc = r.getheader("Set-Cookie").split(";")[0]
check("'sign out everywhere' keeps only this device", code == 200 and req("GET", "/api/topics", cookie=c3)[0] == 401 and req("GET", "/api/topics", cookie=cookie)[0] == 401 and req("GET", "/api/topics", cookie=newc)[0] == 200)
cookie = newc
code, j, _, _ = req("POST", "/api/auth/remove", {"current": "wrong"}, cookie=cookie)
check("removing the PIN needs the current one", code == 400 and req("GET", "/api/auth/status")[1]["pin_set"] is True)
code, j, _, _ = req("POST", "/api/auth/remove", {"current": "135790"}, cookie="awa_session=forged")
check("a stranger cannot remove the PIN even by guessing it right", code == 401 and req("GET", "/api/auth/status")[1]["pin_set"] is True)
code, j, r, _ = req("POST", "/api/auth/set", {"pin": "99999999", "current": "135790"}, cookie=cookie)
cookie = r.getheader("Set-Cookie").split(";")[0]
check("a PIN can be changed with the current one", code == 200 and req("POST", "/api/auth/login", {"pin": "135790"})[0] == 401)
check("the lock survives a restart (it is in a file)", auth.Auth(server.DATA).pin_set() and auth.Auth(server.DATA).valid(cookie.split("=", 1)[1]))
code, _, r, _ = req("POST", "/api/auth/remove", {"current": "99999999"}, cookie=cookie)
check("with the PIN removed the app is open again", code == 200 and req("GET", "/api/topics")[0] == 200)

# ---- locking after a time without use
clock = {"t": 5_000_000.0}
ia = auth.Auth(work, clock=lambda: clock["t"])
ia.set_pin("112233")
check("the default idle time is 15 minutes", ia.idle_minutes() == 15 and auth.DEFAULT_IDLE == 15)
tk = ia.login("112233")
clock["t"] += 14 * 60
check("a device in use stays signed in (14 minutes later)", ia.valid(tk))
clock["t"] += 14 * 60
check("and using it again restarts the clock (28 minutes after sign-in)", ia.valid(tk))
clock["t"] += 16 * 60
check("after 16 minutes without use it is locked", not ia.valid(tk))
check("and a locked session does not come back by itself", not ia.valid(tk))
tk = ia.login("112233")
clock["t"] += 10 * 60
check("asking the status (touch=False) is not use...", ia.valid(tk, touch=False))
clock["t"] += 10 * 60
check("...so a page left open and only checking its status locks after 15 minutes", not ia.valid(tk, touch=False))
tk = ia.login("112233")
ia.set_idle(60)
clock["t"] += 50 * 60
check("a longer setting (60 minutes) holds at 50 minutes", ia.valid(tk))
clock["t"] += 61 * 60
check("and locks after 61 minutes", not ia.valid(tk))
ia.set_idle(0)
tk = ia.login("112233")
clock["t"] += 20 * 86400
check("'never' lets a device stay for days without use", ia.valid(tk))
clock["t"] += 11 * 86400
check("but never past the 30-day limit, counted from sign-in", not ia.valid(tk))
check("only the listed times are accepted", all(raises(lambda m=m: ia.set_idle(m), auth.AuthError) for m in (7, -1, 99999, "abc", None)) and all(ia.set_idle(m) is None for m in auth.IDLE_CHOICES))
check("the choice is saved in the file and survives a restart", (ia.set_idle(30), auth.Auth(work, clock=lambda: clock["t"]).idle_minutes())[1] == 30)
ia.set_pin("445566", "112233")
check("changing the PIN keeps the idle choice", ia.idle_minutes() == 30)
ia.remove_pin("445566")
check("no idle choice without a PIN", raises(lambda: ia.set_idle(15), auth.AuthError))
ia.set_pin("112233")
check("a fresh PIN starts at the default again", ia.idle_minutes() == 15)
# sessions written by the older version (just an expiry number) keep working
d = json.loads((work / "auth.json").read_text())
tk = ia.login("112233")
h = list(d.get("sessions", {}).keys())
d2 = json.loads((work / "auth.json").read_text()); only = list(d2["sessions"].keys())[0]
d2["sessions"][only] = clock["t"] + 20 * 86400                           # the old format
(work / "auth.json").write_text(json.dumps(d2))
fresh = auth.Auth(work, clock=lambda: clock["t"])
check("an old-format session is still understood", fresh.valid(tk))
check("and is upgraded to the new format when used", isinstance(json.loads((work / "auth.json").read_text())["sessions"][only], dict))
# "last used" is saved at most once a minute (not on every request)
tk = ia.login("112233"); sess_key = auth._tok(tk)
t0 = clock["t"]
clock["t"] += 10; ia.valid(tk)
check("a request 10 seconds later is remembered in memory but not written to the file", json.loads((work / "auth.json").read_text())["sessions"][sess_key]["seen"] == t0)
clock["t"] += 70; ia.valid(tk)
check("one more than a minute later it is written", json.loads((work / "auth.json").read_text())["sessions"][sess_key]["seen"] == clock["t"])
ia.remove_pin("112233")

# the real server: status checks do not count as use, and the setting needs a sign-in
server.AUTH = auth.Auth(server.DATA)
code, j, r, _ = req("POST", "/api/auth/set", {"pin": "778899"})
ck = r.getheader("Set-Cookie").split(";")[0]
st = req("GET", "/api/auth/status", cookie=ck)[1]
check("the status tells a signed-in device the idle setting and the choices", st["authed"] and st["idle_minutes"] == 15 and 0 in st["idle_choices"] and 1440 in st["idle_choices"])
check("a stranger's status shows no settings", "idle_minutes" not in req("GET", "/api/auth/status")[1])
check("the idle time cannot be changed without signing in", req("POST", "/api/auth/idle", {"minutes": 5})[0] == 401)
code, j, _, _ = req("POST", "/api/auth/idle", {"minutes": 60}, cookie=ck)
check("a signed-in device can change it", code == 200 and j["idle_minutes"] == 60 and req("GET", "/api/auth/status", cookie=ck)[1]["idle_minutes"] == 60)
check("a silly value is a plain 400", req("POST", "/api/auth/idle", {"minutes": 7}, cookie=ck)[0] == 400)
server.AUTH.remove_pin("778899")

# the forgotten-PIN tool
server.AUTH.set_pin("424242")
import subprocess
env = dict(os.environ, AWA_DATA=str(server.DATA))
out = subprocess.run([sys.executable, os.path.join(HERE, "awa_pin.py"), "status"], env=env, capture_output=True, text=True).stdout
check("the reset tool reports a PIN is set", "PIN is set" in out)
subprocess.run([sys.executable, os.path.join(HERE, "awa_pin.py"), "reset"], env=env, capture_output=True, text=True)
check("the reset tool removes the PIN", not auth.Auth(server.DATA).pin_set() and req("GET", "/api/topics")[0] == 200)

# a damaged auth.json must never open the app (2026-12-03: two requests wrote the same temp file at once, the file got a stray "}",
# it read as "no PIN" and the lock was silently off for two days)
dmg = Path(tempfile.mkdtemp(prefix="awa-authdmg-", dir=str(Path.home())))
b = auth.Auth(dmg)
b.set_pin("135790")
toks = [b.issue() for _ in range(4)]
clk = {"t": 2_000_000.0}; b.clock = lambda: clk["t"]
def hammer(t):
    for _ in range(150):
        clk["t"] += 61; b.valid(t)
ths = [threading.Thread(target=hammer, args=(t,)) for t in toks] + [threading.Thread(target=lambda: [b.issue() for _ in range(60)])]
[x.start() for x in ths]; [x.join() for x in ths]
try: json.loads((dmg / "auth.json").read_text()); intact = True
except ValueError: intact = False
check("many requests at once leave auth.json readable", intact and b.pin_set())
check("no stray temporary files are left behind", not list(dmg.glob("*.tmp")))
check("a last good copy is kept, readable only by its owner", (dmg / "auth.json.bak").exists() and stat.S_IMODE((dmg / "auth.json.bak").stat().st_mode) == 0o600)
(dmg / "auth.json").write_text((dmg / "auth.json").read_text() + "}")
check("a damaged auth.json falls back to the last good copy (PIN still set and still works)", b.pin_set() and b.check("135790"))
(dmg / "auth.json.bak").write_text("{")
check("both damaged: the app stays LOCKED, never open", b.pin_set() and not b.valid("") and not b.valid(toks[0]) and not b.check("135790"))
check("both damaged: the PIN cannot be changed from the app", raises(lambda: b.set_pin("246810", "135790"), auth.AuthError))
subprocess.run([sys.executable, os.path.join(HERE, "awa_pin.py"), "reset"], env=dict(os.environ, AWA_DATA=str(dmg)), capture_output=True, text=True)
check("both damaged: the reset tool still recovers", not auth.Auth(dmg).pin_set())
(dmg / "auth.json").unlink(); (dmg / "auth.json.bak").unlink()
check("a missing auth.json still means no PIN yet", not auth.Auth(dmg).pin_set())
shutil.rmtree(dmg, ignore_errors=True)

srv.shutdown()
shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
