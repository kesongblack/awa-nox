"""AWA: passkeys (WebAuthn): sign in with the phone's or laptop's fingerprint, face or screen lock instead of typing the PIN.

* The PIN stays as the backup and is needed to add or remove passkeys.
* Only the PUBLIC half of each passkey is kept on the laptop (in AWA-data/auth.json). The private half never leaves your device.
* A passkey belongs to one web address (the Tailscale name). If that name ever changes, passkeys stop working and the PIN is used to add new ones.
* Checking a passkey needs signature maths, done by the `cryptography` library kept in ~/awa/passkey/lib (separate from everything else).
"""
import base64, hashlib, json, secrets, struct, sys, threading, time
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
LIB = HERE / "passkey" / "lib"
CHALLENGE_SECONDS = 300
MAX_CHALLENGES = 50
RP_NAME = "Nox: AI Work Assistant"
ALG_ES256, ALG_RS256 = -7, -257
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


class PasskeyError(Exception):
    pass


def available():
    return (LIB / "cryptography").exists()


def _crypto():
    if not available():
        raise PasskeyError("Passkey support isn't installed on the laptop yet.")
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    from cryptography.exceptions import InvalidSignature
    return hashes, ec, padding, rsa, InvalidSignature


def b64e(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def b64d(s):
    try:
        s = str(s)
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    except Exception:
        raise PasskeyError("Malformed data from the device.")


# ---------- a small CBOR reader (all WebAuthn needs: ints, byte/text strings, arrays, maps) ----------
def cbor(data, i=0, depth=0):
    if depth > 8 or i >= len(data):
        raise PasskeyError("Malformed passkey data.")
    b = data[i]
    major, info = b >> 5, b & 31
    i += 1
    if major == 7:                       # true, false, null (floats and other special values are not needed)
        if info in (20, 21, 22, 23):
            return {20: False, 21: True, 22: None, 23: None}[info], i
        raise PasskeyError("Unsupported passkey data.")
    if info < 24:
        n = info
    elif info in (24, 25, 26, 27):
        size = {24: 1, 25: 2, 26: 4, 27: 8}[info]
        if i + size > len(data):
            raise PasskeyError("Malformed passkey data.")
        n = int.from_bytes(data[i:i + size], "big")
        i += size
    else:
        if major == 7 and info in (20, 21, 22, 23):
            return {20: False, 21: True, 22: None, 23: None}[info], i
        raise PasskeyError("Unsupported passkey data.")
    if major == 0:
        return n, i
    if major == 1:
        return -1 - n, i
    if major in (2, 3):
        if n > len(data) - i:
            raise PasskeyError("Malformed passkey data.")
        raw = data[i:i + n]
        return (raw if major == 2 else raw.decode("utf-8", "replace")), i + n
    if major == 4:
        if n > 64:
            raise PasskeyError("Malformed passkey data.")
        out = []
        for _ in range(n):
            v, i = cbor(data, i, depth + 1)
            out.append(v)
        return out, i
    if major == 5:
        if n > 64:
            raise PasskeyError("Malformed passkey data.")
        out = {}
        for _ in range(n):
            k, i = cbor(data, i, depth + 1)
            v, i = cbor(data, i, depth + 1)
            out[k] = v
        return out, i
    if major == 6:
        return cbor(data, i, depth + 1)
    raise PasskeyError("Unsupported passkey data.")


# ---------- challenges (one use each, short lived) ----------
_challenges = {}
_lock = threading.Lock()
_fails = {"n": 0, "until": 0.0, "strikes": 0}


def _new_challenge(kind, origin, clock):
    ch = secrets.token_bytes(32)
    with _lock:
        now = clock()
        for k in [k for k, v in _challenges.items() if v["exp"] < now]:
            del _challenges[k]
        while len(_challenges) >= MAX_CHALLENGES:
            _challenges.pop(next(iter(_challenges)))
        _challenges[b64e(ch)] = {"kind": kind, "origin": origin, "exp": now + CHALLENGE_SECONDS}
    return b64e(ch)


def _use_challenge(ch, kind, origin, clock):
    with _lock:
        c = _challenges.pop(ch, None)
    if not c or c["kind"] != kind or c["exp"] < clock():
        raise PasskeyError("That sign-in attempt expired. Try again.")
    if c["origin"] != origin:
        raise PasskeyError("That sign-in was started from a different address.")


def _throttle(clock):
    with _lock:
        if clock() < _fails["until"]:
            raise PasskeyError("Too many failed attempts. Try again in %d seconds." % int(_fails["until"] - clock() + 0.999))


def _failed(clock):
    with _lock:
        _fails["n"] += 1
        if _fails["n"] >= 8:
            _fails["strikes"] += 1
            _fails["n"], _fails["until"] = 0, clock() + min(900, 60 * 2 ** (_fails["strikes"] - 1))


def _ok():
    with _lock:
        _fails.update(n=0, strikes=0)


# ---------- the address ----------
def rp_from_origin(origin):
    """The web address the browser says it is at (its Origin header). Passkeys need https (or localhost for testing)."""
    u = urlparse(origin or "")
    host = u.hostname or ""
    if not host:
        raise PasskeyError("The browser didn't say which address it is at.")
    if u.scheme != "https" and host not in ("localhost", "127.0.0.1"):
        raise PasskeyError("Passkeys only work on the secure (https) address.")
    return host


def _client_data(raw_b64, kind, origin, clock):
    raw = b64d(raw_b64)
    try:
        cd = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise PasskeyError("Malformed data from the device.")
    if cd.get("type") != kind:
        raise PasskeyError("Wrong kind of passkey message.")
    if cd.get("origin") != origin:
        raise PasskeyError("The passkey was made for a different address.")
    _use_challenge(cd.get("challenge", ""), kind, origin, clock)
    return raw


def _auth_data(ad, rp_id):
    """Checks the part of the device's answer that says who it is for and that you were there. Returns (flags, sign count, rest)."""
    if len(ad) < 37:
        raise PasskeyError("Malformed passkey data.")
    if ad[:32] != hashlib.sha256(rp_id.encode("utf-8")).digest():
        raise PasskeyError("The passkey is for a different address.")
    flags = ad[32]
    if not flags & 0x01:
        raise PasskeyError("The passkey wasn't used by a person being present.")
    if not flags & 0x04:
        raise PasskeyError("Your fingerprint, face or screen lock wasn't confirmed.")
    return flags, struct.unpack(">I", ad[33:37])[0], ad[37:]


def _public_key(cose):
    """Builds a verifier from a COSE key (ES256 or RS256) and checks it is well formed. Returns (alg, key object)."""
    hashes, ec, padding, rsa, _ = _crypto()
    alg = cose.get(3)
    if alg == ALG_ES256 and cose.get(1) == 2 and cose.get(-1) == 1 and isinstance(cose.get(-2), bytes) and isinstance(cose.get(-3), bytes) and len(cose[-2]) == 32 and len(cose[-3]) == 32:
        try:
            return alg, ec.EllipticCurvePublicNumbers(int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-3], "big"), ec.SECP256R1()).public_key()
        except ValueError:
            raise PasskeyError("This passkey's key is not valid.")
    if alg == ALG_RS256 and cose.get(1) == 3 and isinstance(cose.get(-1), bytes) and isinstance(cose.get(-2), bytes) and len(cose[-1]) >= 256:
        return alg, rsa.RSAPublicNumbers(int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-1], "big")).public_key()
    raise PasskeyError("This device uses a kind of passkey the app doesn't support (it needs ES256 or RS256).")


def _verify(alg, key, signature, data):
    hashes, ec, padding, rsa, Invalid = _crypto()
    try:
        if alg == ALG_ES256:
            key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
        else:
            key.verify(signature, data, padding.PKCS1v15(), hashes.SHA256())
    except Invalid:
        raise PasskeyError("The passkey's signature didn't check out.")


# ---------- adding a passkey ----------
def begin_register(auth, origin, clock=time.time):
    rp_id = rp_from_origin(origin)
    if not auth.pin_set():
        raise PasskeyError("Set a PIN first: passkeys are an extra way in, and the PIN is the backup.")
    creds = auth.credentials()
    return {"challenge": _new_challenge("webauthn.create", origin, clock),
            "rp": {"id": rp_id, "name": RP_NAME},
            "user": {"id": b64e(auth.user_id()), "name": "owner", "displayName": "Owner"},
            "pubKeyCredParams": [{"type": "public-key", "alg": ALG_ES256}, {"type": "public-key", "alg": ALG_RS256}],
            "authenticatorSelection": {"residentKey": "preferred", "userVerification": "required"},
            "attestation": "none", "timeout": 120000,
            "excludeCredentials": [{"type": "public-key", "id": c["id"]} for c in creds if c["rp_id"] == rp_id]}


def finish_register(auth, origin, body, clock=time.time):
    rp_id = rp_from_origin(origin)
    _client_data(body.get("clientDataJSON"), "webauthn.create", origin, clock)
    att, _ = cbor(b64d(body.get("attestationObject")))
    if not isinstance(att, dict) or not isinstance(att.get("authData"), bytes):
        raise PasskeyError("Malformed passkey data.")
    ad = att["authData"]
    flags, count, rest = _auth_data(ad, rp_id)
    if not flags & 0x40 or len(rest) < 18:
        raise PasskeyError("The device didn't send a new passkey.")
    n = struct.unpack(">H", rest[16:18])[0]
    cred_id, tail = rest[18:18 + n], rest[18 + n:]
    if len(cred_id) != n or not tail:
        raise PasskeyError("Malformed passkey data.")
    if body.get("id") and b64d(body["id"]) != cred_id:
        raise PasskeyError("The passkey's identity didn't match.")
    cose, _ = cbor(tail)
    alg, _key = _public_key(cose)
    cid = b64e(cred_id)
    if any(c["id"] == cid for c in auth.credentials()):
        raise PasskeyError("This passkey is already added.")
    name = " ".join(str(body.get("name") or "").split())[:40] or "Passkey"
    cred = {"id": cid, "cose": b64e(tail), "alg": alg, "count": count, "name": name, "rp_id": rp_id,
            "created": time.strftime("%Y-%m-%d %H:%M", time.localtime(clock())), "last_used": ""}
    auth.add_credential(cred)
    return {k: cred[k] for k in ("id", "name", "created", "last_used", "rp_id")}


# ---------- signing in ----------
def begin_login(auth, origin, clock=time.time):
    rp_id = rp_from_origin(origin)
    if not auth.pin_set():
        raise PasskeyError("No PIN is set.")
    mine = [c for c in auth.credentials() if c["rp_id"] == rp_id]
    if not mine:
        raise PasskeyError("No passkey has been added for this address. Sign in with the PIN.")
    return {"challenge": _new_challenge("webauthn.get", origin, clock), "rpId": rp_id, "timeout": 120000, "userVerification": "required",
            "allowCredentials": [{"type": "public-key", "id": c["id"]} for c in mine]}


def finish_login(auth, origin, body, clock=time.time):
    """Returns the credential id if the passkey proves itself; raises PasskeyError otherwise. The caller then starts the session."""
    _throttle(clock)
    try:
        rp_id = rp_from_origin(origin)
        cred = next((c for c in auth.credentials() if c["id"] == body.get("id") and c["rp_id"] == rp_id), None)
        if cred is None:
            raise PasskeyError("This passkey isn't known to the app (it may have been removed).")
        raw_client = _client_data(body.get("clientDataJSON"), "webauthn.get", origin, clock)
        ad = b64d(body.get("authenticatorData"))
        _flags, count, _ = _auth_data(ad, rp_id)
        alg, key = _public_key(cbor(b64d(cred["cose"]))[0])
        _verify(alg, key, b64d(body.get("signature")), ad + hashlib.sha256(raw_client).digest())
        if (count or cred["count"]) and count <= cred["count"]:
            raise PasskeyError("This passkey's counter went backwards, so it may have been copied. It was refused.")
    except PasskeyError:
        _failed(clock)
        raise
    _ok()
    auth.touch_credential(cred["id"], count, time.strftime("%Y-%m-%d %H:%M", time.localtime(clock())))
    return cred["id"]
