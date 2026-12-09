"""Tests for passkeys (WebAuthn). A software "authenticator" built from the cryptography library plays the part of a phone's fingerprint sensor.
Run: python3 test_passkey.py"""
import hashlib, http.client, json, os, shutil, struct, sys, tempfile, threading, time
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-passkeytest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import auth, passkey, server   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def err(fn):
    try: fn(); return None
    except (passkey.PasskeyError, auth.AuthError) as e: return str(e)

if not passkey.available():
    print("SKIP: passkey support is not installed (~/awa/passkey/lib is missing)"); sys.exit(0)
sys.path.insert(0, str(passkey.LIB))
from cryptography.hazmat.primitives import hashes                                  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa             # noqa: E402

b64e, b64d = passkey.b64e, passkey.b64d
ORIGIN = "https://rocalworks-ubuntu.tail9602d6.ts.net"
RP = "rocalworks-ubuntu.tail9602d6.ts.net"

# ---- a tiny CBOR writer, only for building test messages
def cb(v):
    if isinstance(v, bool): return b"\xf5" if v else b"\xf4"
    if isinstance(v, int):
        if v >= 0: return head(0, v)
        return head(1, -1 - v)
    if isinstance(v, bytes): return head(2, len(v)) + v
    if isinstance(v, str): e = v.encode(); return head(3, len(e)) + e
    if isinstance(v, list): return head(4, len(v)) + b"".join(cb(x) for x in v)
    if isinstance(v, dict): return head(5, len(v)) + b"".join(cb(k) + cb(x) for k, x in v.items())
    raise TypeError(v)
def head(major, n):
    m = major << 5
    if n < 24: return bytes([m | n])
    if n < 256: return bytes([m | 24, n])
    if n < 65536: return bytes([m | 25]) + n.to_bytes(2, "big")
    return bytes([m | 26]) + n.to_bytes(4, "big")

class Device:
    """Plays a phone: makes a key pair, answers registration and sign-in requests."""
    def __init__(self, kind="es256", origin=ORIGIN, uv=True, up=True):
        self.kind, self.origin, self.uv, self.up, self.count = kind, origin, uv, up, 0
        self.cred_id = os.urandom(32)
        if kind == "es256":
            self.key = ec.generate_private_key(ec.SECP256R1())
            n = self.key.public_key().public_numbers()
            self.cose = {1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")}
        else:
            self.key = rsa.generate_private_key(65537, 2048)
            n = self.key.public_key().public_numbers()
            self.cose = {1: 3, 3: -257, -1: n.n.to_bytes(256, "big"), -2: n.e.to_bytes(3, "big")}
    def flags(self, attested=False):
        return (0x01 if self.up else 0) | (0x04 if self.uv else 0) | (0x40 if attested else 0)
    def register(self, opts, rp=RP, origin=None, kind="webauthn.create", fmt="none", challenge=None):
        cd = json.dumps({"type": kind, "challenge": challenge or opts["challenge"], "origin": origin or self.origin, "crossOrigin": False}).encode()
        ad = hashlib.sha256(rp.encode()).digest() + bytes([self.flags(True)]) + struct.pack(">I", self.count) + b"\x00" * 16 + struct.pack(">H", len(self.cred_id)) + self.cred_id + cb(self.cose)
        return {"id": b64e(self.cred_id), "clientDataJSON": b64e(cd), "attestationObject": b64e(cb({"fmt": fmt, "attStmt": {}, "authData": ad})), "name": "Test phone"}
    def sign_in(self, opts, rp=RP, origin=None, kind="webauthn.get", count=None, challenge=None, tamper=False, cred_id=None):
        self.count = self.count + 1 if count is None else count
        cd = json.dumps({"type": kind, "challenge": challenge or opts["challenge"], "origin": origin or self.origin}).encode()
        ad = hashlib.sha256(rp.encode()).digest() + bytes([self.flags()]) + struct.pack(">I", self.count)
        msg = ad + hashlib.sha256(cd).digest()
        sig = self.key.sign(msg, ec.ECDSA(hashes.SHA256())) if self.kind == "es256" else self.key.sign(msg, padding.PKCS1v15(), hashes.SHA256())
        if tamper: sig = sig[:-1] + bytes([sig[-1] ^ 1])
        return {"id": cred_id or b64e(self.cred_id), "clientDataJSON": b64e(cd), "authenticatorData": b64e(ad), "signature": b64e(sig)}

clock = {"t": 7_000_000.0}
A = auth.Auth(work, clock=lambda: clock["t"])
now = lambda: clock["t"]

# ---- reading the device's messages
check("the CBOR reader handles every kind of value passkeys use", passkey.cbor(cb({1: 2, 3: -7, -1: b"xy", "a": [1, "b", True]}))[0] == {1: 2, 3: -7, -1: b"xy", "a": [1, "b", True]})
check("big numbers and negatives read correctly", passkey.cbor(cb([300, -300, 70000, -70000]))[0] == [300, -300, 70000, -70000])
bad = [b"", b"\xff", b"\x5f", b"\x7a\xff\xff\xff\xff", b"\xa1", b"\x42a", b"\x9f\x01\xff", b"\xbf"]
check("truncated or hostile CBOR is refused, never crashes", all(err(lambda b=b: passkey.cbor(b)) for b in bad))
deep = b"\x81" * 20 + b"\x01"
check("absurdly nested data is refused", err(lambda: passkey.cbor(deep)) is not None)

# ---- the address
check("the Tailscale address is accepted as itself", passkey.rp_from_origin(ORIGIN) == RP)
check("localhost is allowed for testing", passkey.rp_from_origin("http://localhost:8780") == "localhost")
check("plain http on a real address is refused", "secure" in (err(lambda: passkey.rp_from_origin("http://example.com")) or ""))
check("a missing address is refused", err(lambda: passkey.rp_from_origin("")) is not None)

# ---- adding a passkey
check("a PIN is required before passkeys", "PIN" in (err(lambda: passkey.begin_register(A, ORIGIN, now)) or ""))
A.set_pin("246810")
dev = Device()
opts = passkey.begin_register(A, ORIGIN, now)
check("the registration request names the address and asks for fingerprint/face", opts["rp"]["id"] == RP and opts["authenticatorSelection"]["userVerification"] == "required" and opts["attestation"] == "none")
check("it offers ES256 and RS256 and carries a fresh challenge", [p["alg"] for p in opts["pubKeyCredParams"]] == [-7, -257] and len(b64d(opts["challenge"])) == 32)
check("the user handle is stable and holds no personal details", opts["user"]["name"] == "owner" and passkey.begin_register(A, ORIGIN, now)["user"]["id"] == opts["user"]["id"])
res = passkey.finish_register(A, ORIGIN, dev.register(opts), now)
check("a good registration is stored", res["name"] == "Test phone" and len(A.credentials()) == 1 and A.has_passkeys())
raw = (work / "auth.json").read_text()
priv = dev.key.private_numbers().private_value.to_bytes(32, "big")
check("only the PUBLIC key is stored (the private value is nowhere in the file)", "cose" in raw and b64e(cb(dev.cose)) in raw and b64e(priv) not in raw and priv.hex() not in raw)
check("the stored record has the address, a name and a date", A.credentials()[0]["rp_id"] == RP and A.credentials()[0]["created"])
check("the same passkey cannot be added twice", "already" in (err(lambda: passkey.finish_register(A, ORIGIN, dev.register(passkey.begin_register(A, ORIGIN, now)), now)) or ""))
o = passkey.begin_register(A, ORIGIN, now)
check("already-added passkeys are excluded so a phone isn't enrolled twice", [e["id"] for e in o["excludeCredentials"]] == [b64e(dev.cred_id)])
def reg_err(device=None, **kw):
    d = device or Device()
    return err(lambda: passkey.finish_register(A, ORIGIN, d.register(passkey.begin_register(A, ORIGIN, now), **kw), now))
check("a registration for a different address is refused", "different address" in (reg_err(rp="evil.example.com") or ""))
check("a registration whose page said another origin is refused", "different address" in (reg_err(origin="https://evil.example.com") or ""))
check("a sign-in message cannot be used to register", "kind" in (reg_err(kind="webauthn.get") or ""))
check("a registration without the fingerprint/face step is refused", "confirmed" in (reg_err(device=Device(uv=False)) or ""))
check("a registration without a person present is refused", "present" in (reg_err(device=Device(up=False)) or ""))
check("a wrong challenge is refused", "expired" in (reg_err(challenge=b64e(b"x" * 32)) or ""))
o = passkey.begin_register(A, ORIGIN, now); d2 = Device(); msg = d2.register(o)
passkey.finish_register(A, ORIGIN, msg, now)
check("a challenge works once only (replay refused)", "expired" in (err(lambda: passkey.finish_register(A, ORIGIN, d2.register(o), now)) or ""))
o = passkey.begin_register(A, ORIGIN, now); clock["t"] += 301
check("a challenge expires after 5 minutes", "expired" in (err(lambda: passkey.finish_register(A, ORIGIN, Device().register(o), now)) or ""))
o = passkey.begin_register(A, ORIGIN, now)
check("a registration begun at one address cannot be finished at another", "different address" in (err(lambda: passkey.finish_register(A, "https://other.ts.net", Device(origin="https://other.ts.net").register(o, rp="other.ts.net"), now)) or ""))
d3 = Device(); m3 = d3.register(passkey.begin_register(A, ORIGIN, now)); m3["attestationObject"] = b64e(b"garbage")
check("garbage in place of a passkey is refused", err(lambda: passkey.finish_register(A, ORIGIN, m3, now)) is not None)
d4 = Device(); m4 = d4.register(passkey.begin_register(A, ORIGIN, now)); m4["id"] = b64e(b"another-id")
check("an identity that doesn't match is refused", "identity" in (err(lambda: passkey.finish_register(A, ORIGIN, m4, now)) or ""))
dx = Device(); dx.cose = {1: 2, 3: -8, -1: 6}
check("a kind of key the app can't check is refused plainly", "doesn't support" in (reg_err(device=dx) or ""))
de = Device(); de.cose[-2] = b"\x00" * 32; de.cose[-3] = b"\x00" * 32
check("a key that isn't on the curve is refused", reg_err(device=de) is not None)
check("registering with other attestation formats works too (we don't check the maker)", reg_err(device=Device(), fmt="packed") is None)
check("the name is trimmed and capped", len(passkey.finish_register(A, ORIGIN, {**Device().register(passkey.begin_register(A, ORIGIN, now)), "name": "  " + "x" * 80}, now)["name"]) == 40)

# ---- signing in
n_before = len(A.credentials())
sin = passkey.begin_login(A, ORIGIN, now)
check("the sign-in request lists the passkeys for this address", sin["rpId"] == RP and b64e(dev.cred_id) in [c["id"] for c in sin["allowCredentials"]] and sin["userVerification"] == "required")
check("a good sign-in succeeds and names the passkey", passkey.finish_login(A, ORIGIN, dev.sign_in(sin), now) == b64e(dev.cred_id))
check("the counter and the time of use are saved", A.credentials()[0]["count"] == 1 and A.credentials()[0]["last_used"])
def in_err(device=None, **kw):
    d = device or dev
    return err(lambda: passkey.finish_login(A, ORIGIN, d.sign_in(passkey.begin_login(A, ORIGIN, now), **kw), now))
clock["t"] += 400
check("a good second sign-in works (counter 2)", in_err() is None)
dev.count = 1
check("a signature from the wrong key is refused", "signature" in (in_err(device=Device(), cred_id=b64e(dev.cred_id)) or ""))
check("a tampered signature is refused", "signature" in (in_err(tamper=True) or ""))
check("a wrong challenge is refused", "expired" in (in_err(challenge=b64e(b"y" * 32)) or ""))
check("a different address is refused (a look-alike site)", "different address" in (in_err(origin="https://evil.example.com") or "") or "address" in (in_err(rp="evil.example.com") or ""))
sin = passkey.begin_login(A, ORIGIN, now); m = dev.sign_in(sin, count=9)
passkey.finish_login(A, ORIGIN, m, now)
check("a sign-in message cannot be replayed", "expired" in (err(lambda: passkey.finish_login(A, ORIGIN, m, now)) or ""))
check("a counter that goes backwards (a copied passkey) is refused", "backwards" in (in_err(count=3) or ""))
check("registration messages cannot be used to sign in", "kind" in (in_err(kind="webauthn.create") or ""))
check("an unknown passkey is refused", "isn't known" in (in_err(cred_id=b64e(b"nobody")) or ""))
dev.uv = False
check("a sign-in without the fingerprint/face step is refused", "confirmed" in (in_err() or ""))
dev.uv = True
check("a sign-in for another address's hash is refused", "different address" in (in_err(rp="evil.example.com") or ""))
dz = Device(); dz.cred_id = os.urandom(32)
mz = dz.register(passkey.begin_register(A, ORIGIN, now)); passkey.finish_register(A, ORIGIN, mz, now)
check("a passkey whose counter always stays 0 (synced passkeys do this) still works", passkey.finish_login(A, ORIGIN, dz.sign_in(passkey.begin_login(A, ORIGIN, now), count=0), now) == b64e(dz.cred_id) and passkey.finish_login(A, ORIGIN, dz.sign_in(passkey.begin_login(A, ORIGIN, now), count=0), now))
# RSA (Windows Hello style)
dr = Device("rs256"); passkey.finish_register(A, ORIGIN, dr.register(passkey.begin_register(A, ORIGIN, now)), now)
check("an RS256 passkey registers and signs in", passkey.finish_login(A, ORIGIN, dr.sign_in(passkey.begin_login(A, ORIGIN, now)), now) == b64e(dr.cred_id))
check("an RS256 passkey with a bad signature is refused", "signature" in (in_err(device=dr, tamper=True) or ""))
# an address with no passkey
check("an address with no passkeys says so plainly", "No passkey" in (err(lambda: passkey.begin_login(A, "https://other.ts.net", now)) or ""))
# guessing slow-down
for i in range(8): in_err(device=Device(), cred_id=b64e(dev.cred_id))
check("eight failed tries in a row slow guessing down", "Too many" in (in_err() or ""))
clock["t"] += 61
dev.count = 50
check("and it lets a real passkey in again after the wait", in_err() is None)

# ---- removing
cid = A.credentials()[1]["id"]
A.remove_credential(cid)
check("a passkey can be removed", all(c["id"] != cid for c in A.credentials()))
check("removing something that isn't there is refused", err(lambda: A.remove_credential("nope")) is not None)
n = len(A.credentials())
A.set_pin("135790", "246810")
check("changing the PIN keeps the passkeys", len(A.credentials()) == n)
A.remove_pin("135790")
check("removing the PIN removes the passkeys too", A.credentials() == [] and not A.has_passkeys())

# ---- through the real server (the browser sends an Origin header)
from http.server import ThreadingHTTPServer
server.AUTH = auth.Auth(server.DATA)
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
server.save_topics([{"name": "Secret", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "CONFIDENTIAL-TASK", "status": "todo"})]}])
def req(method, path, body=None, cookie=None, origin=ORIGIN):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = {"Content-Type": "application/json"}
    if cookie: h["Cookie"] = cookie
    if origin: h["Origin"] = origin
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); txt = r.read()
    try: j = json.loads(txt)
    except ValueError: j = None
    return r.status, j, r
code, j, r = req("POST", "/api/auth/set", {"pin": "424242"})
ck = r.getheader("Set-Cookie").split(";")[0]
check("status says passkeys are ready but none added yet", req("GET", "/api/auth/status")[1]["has_passkey"] is False and req("GET", "/api/auth/status")[1]["passkey_ready"] is True)
check("registering needs a signed-in device", req("POST", "/api/auth/passkey/register/begin", {})[0] == 401)
code, opts, _ = req("POST", "/api/auth/passkey/register/begin", {}, cookie=ck)
phone = Device()
code, j, _ = req("POST", "/api/auth/passkey/register/finish", phone.register(opts), cookie=ck)
check("a passkey can be added over HTTP", code == 200 and j["passkey"]["name"] == "Test phone")
code, j, _ = req("GET", "/api/auth/passkeys", cookie=ck)
check("Settings can list passkeys (names and dates only, no keys)", code == 200 and j["passkeys"][0]["name"] == "Test phone" and "cose" not in json.dumps(j))
check("the list needs a sign-in", req("GET", "/api/auth/passkeys")[0] == 401)
check("a stranger can see only that a passkey exists", req("GET", "/api/auth/status")[1]["has_passkey"] is True and "idle_minutes" not in req("GET", "/api/auth/status")[1])
check("data is locked before signing in", req("GET", "/api/topics")[0] == 401)
code, sin, _ = req("POST", "/api/auth/passkey/login/begin", {})
check("anyone may ask to sign in with a passkey (it proves nothing yet)", code == 200 and sin["allowCredentials"])
code, j, r = req("POST", "/api/auth/passkey/login/finish", phone.sign_in(sin))
newck = (r.getheader("Set-Cookie") or "").split(";")[0]
check("a good passkey sign-in sets the session cookie", code == 200 and newck.startswith("awa_session=") and "HttpOnly" in r.getheader("Set-Cookie"))
code, j, _ = req("GET", "/api/topics", cookie=newck)
check("and that device can then read its data", code == 200 and "CONFIDENTIAL-TASK" in json.dumps(j))
code, sin2, _ = req("POST", "/api/auth/passkey/login/begin", {})
code, j, r = req("POST", "/api/auth/passkey/login/finish", phone.sign_in(sin2, tamper=True))
check("a forged passkey sign-in gets no session", code == 400 and not r.getheader("Set-Cookie"))
code, sin3, _ = req("POST", "/api/auth/passkey/login/begin", {}, origin="http://evil.example.com")
check("a passkey sign-in from a non-secure look-alike address is refused", code == 400)
code, j, _ = req("POST", "/api/auth/passkey/remove", {"id": b64e(phone.cred_id)})
check("removing a passkey needs a signed-in device", code == 401)
code, j, _ = req("POST", "/api/auth/passkey/remove", {"id": b64e(phone.cred_id)}, cookie=newck)
check("a signed-in device can remove it", code == 200 and req("GET", "/api/auth/passkeys", cookie=newck)[1]["passkeys"] == [])
check("with no passkeys, the sign-in request says so", req("POST", "/api/auth/passkey/login/begin", {})[0] == 400)
srv.shutdown()

# ---- the forgotten-PIN tool clears everything, passkeys included
import subprocess
server.AUTH.set_pin("424242", "424242"); server.AUTH.add_credential({"id": "x", "cose": "y", "alg": -7, "count": 0, "name": "n", "rp_id": RP, "created": "", "last_used": ""})
subprocess.run([sys.executable, os.path.join(HERE, "awa_pin.py"), "reset"], env=dict(os.environ, AWA_DATA=str(server.DATA)), capture_output=True)
check("the reset tool removes the PIN and the passkeys", not auth.Auth(server.DATA).pin_set() and auth.Auth(server.DATA).credentials() == [])

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
