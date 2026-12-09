"""AWA: the app PIN. Without it, anyone who can reach the laptop on your Tailscale network can open the app.

* The PIN is optional until you set it (Settings, "App lock"). Once set, the server refuses every request for data until a device has
  signed in, so it cannot be bypassed by editing the web page.
* The PIN is never stored: only a salted PBKDF2 hash, in AWA-data/auth.json (readable only by you).
* Signing in gives the device a random session code in a cookie (kept on the laptop only as a hash). It lasts 30 days at most, and it
  also ends after a period without use (15 minutes by default; you choose in Settings, App lock).
* Wrong PINs slow guessing down for everyone: 5 misses in a row lock sign-in for 30 seconds, then the wait doubles up to 15 minutes.
* Forgotten PIN: run `python3 ~/awa/awa_pin.py reset` in Ubuntu (you must be at the laptop or in its terminal).
"""
import hashlib, hmac, json, os, secrets, threading, time
from pathlib import Path

ITERATIONS = 200_000
SESSION_DAYS = 30
DEFAULT_IDLE = 15                       # minutes of no use after which a device must sign in again
IDLE_CHOICES = (0, 1, 5, 15, 30, 60, 240, 1440)   # 0 = never (only the 30-day limit applies)
SEEN_WRITE_EVERY = 60                   # seconds: how often "last used" is saved to the file
MAX_SESSIONS = 30
FREE_TRIES = 5
MIN_LEN, MAX_LEN = 4, 64


class AuthError(Exception):
    def __init__(self, msg, wait=0):
        super().__init__(msg)
        self.wait = wait


def _hash(pin, salt, iters):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iters).hex()


def _exp(v):
    """A session is stored as {"exp", "seen"}; older files stored just the expiry time."""
    return v["exp"] if isinstance(v, dict) else float(v)


def _seen(v, exp):
    """When a session was last used. An old-format session has no record: it is treated as used just now (once), so nobody is signed out by the upgrade itself."""
    return v.get("seen") if isinstance(v, dict) and v.get("seen") else None


def _tok(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Auth:
    def __init__(self, data_dir, clock=time.time):
        self.path = Path(data_dir) / "auth.json"
        self.clock = clock
        self.lock = threading.RLock()    # every read-change-write of auth.json happens under it (the server answers many requests at once)
        self.fails, self.locked_until, self.strikes = 0, 0.0, 0
        self._seen = {}                 # session hash -> when it was last used (saved to the file at most once a minute)

    # ---- storage
    def _load(self):
        """The saved settings. A missing file means no PIN. A file that cannot be read (half-written, damaged) must NEVER count as
        "no PIN": that would silently open the app. Then the last good copy (auth.json.bak) is used, and if that is damaged too the
        app stays locked for everyone until `python3 ~/awa/awa_pin.py reset`."""
        for p in (self.path, self.path.with_suffix(".json.bak")):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except FileNotFoundError:
                if p == self.path:
                    return {}
            except (OSError, ValueError):
                pass
        return {"hash": "damaged", "salt": "", "damaged": True, "sessions": {}}

    def _save(self, d):
        """Write auth.json safely: one writer at a time, each with its own temporary file, then an atomic swap.
        (Two requests once wrote the same temporary file at the same moment and left a damaged auth.json, which read as "no PIN".)"""
        with self.lock:
            tmp = self.path.with_name("auth.json.%d.%d.tmp" % (os.getpid(), threading.get_ident()))
            tmp.write_text(json.dumps(d), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            tmp.replace(self.path)
            try:                                 # the last good copy, used only if auth.json itself is ever unreadable
                bak = self.path.with_name("auth.json.bak.tmp")
                bak.write_text(json.dumps(d), encoding="utf-8")
                os.chmod(bak, 0o600)
                bak.replace(self.path.with_suffix(".json.bak"))
            except OSError:
                pass

    def damaged(self):
        return bool(self._load().get("damaged"))

    def pin_set(self):
        return bool(self._load().get("hash"))

    # ---- checking a PIN (with the slow-down)
    def _verify(self, pin, d):
        if d.get("damaged") or not d.get("salt"):
            return False
        return bool(d.get("hash")) and hmac.compare_digest(_hash(str(pin), bytes.fromhex(d["salt"]), d.get("iter", ITERATIONS)), d["hash"])

    def check(self, pin):
        """True if the PIN is right. Raises AuthError (with the seconds to wait) while sign-in is locked."""
        with self.lock:
            now = self.clock()
            if now < self.locked_until:
                raise AuthError("Too many wrong PINs. Try again in %d seconds." % int(self.locked_until - now + 0.999), int(self.locked_until - now + 0.999))
            good = self._verify(pin, self._load())
            if good:
                self.fails = self.strikes = 0
                return True
            self.fails += 1
            if self.fails >= FREE_TRIES:
                self.strikes += 1
                wait = min(900, 30 * 2 ** (self.strikes - 1))
                self.locked_until, self.fails = now + wait, 0
            return False

    # ---- PIN management
    def set_pin(self, new, current=None):
        new = str(new or "")
        if not (MIN_LEN <= len(new) <= MAX_LEN):
            raise AuthError("The PIN must be %d to %d characters." % (MIN_LEN, MAX_LEN))
        if self.pin_set() and not self.check(current or ""):
            raise AuthError("The current PIN is wrong.")
        salt = secrets.token_bytes(16)
        old = self._load()
        d = {"salt": salt.hex(), "iter": ITERATIONS, "hash": _hash(new, salt, ITERATIONS), "sessions": {},    # changing the PIN signs everyone out
             "idle_minutes": old.get("idle_minutes", DEFAULT_IDLE), "credentials": old.get("credentials", []), "user_id": old.get("user_id", "")}
        self._save(d)
        self._seen.clear()

    def remove_pin(self, current):
        if self.pin_set() and not self.check(current or ""):
            raise AuthError("The current PIN is wrong.")
        self._save({})
        self._seen.clear()

    def idle_minutes(self):
        return self._load().get("idle_minutes", DEFAULT_IDLE)

    def set_idle(self, minutes):
        with self.lock:
            try:
                minutes = int(minutes)
            except (TypeError, ValueError):
                raise AuthError("Choose one of the listed times.")
            if minutes not in IDLE_CHOICES:
                raise AuthError("Choose one of the listed times.")
            d = self._load()
            if not d.get("hash"):
                raise AuthError("Set a PIN first.")
            d["idle_minutes"] = minutes
            self._save(d)

    # ---- passkeys (the checking itself is in passkey.py; this only stores the public halves)
    def credentials(self):
        return list(self._load().get("credentials", []))

    def has_passkeys(self):
        return bool(self._load().get("hash")) and bool(self._load().get("credentials"))

    def user_id(self):
        with self.lock:
            d = self._load()
            if not d.get("user_id"):
                d["user_id"] = secrets.token_hex(16)
                self._save(d)
            return bytes.fromhex(d["user_id"])

    def add_credential(self, cred):
        with self.lock:
            d = self._load()
            if not d.get("hash"):
                raise AuthError("Set a PIN first.")
            d.setdefault("credentials", []).append(cred)
            self._save(d)

    def touch_credential(self, cid, count, when):
        with self.lock:
            d = self._load()
            for c in d.get("credentials", []):
                if c["id"] == cid:
                    c["count"], c["last_used"] = count, when
            self._save(d)

    def remove_credential(self, cid):
        with self.lock:
            d = self._load()
            before = len(d.get("credentials", []))
            d["credentials"] = [c for c in d.get("credentials", []) if c["id"] != cid]
            if len(d["credentials"]) == before:
                raise AuthError("That passkey isn't there.")
            self._save(d)

    # ---- sessions
    def login(self, pin):
        """Returns a new session token if the PIN is right, else None."""
        if not self.pin_set():
            return None
        if not self.check(pin):
            return None
        return self.issue()

    def issue(self):
        """A new session code for a device that has proved who it is."""
        with self.lock:
            token = secrets.token_urlsafe(32)
            d = self._load()
            now = self.clock()
            sess = {k: v for k, v in d.get("sessions", {}).items() if _exp(v) > now}
            for k in sorted(sess, key=lambda k: _exp(sess[k]))[:max(0, len(sess) - MAX_SESSIONS + 1)]:
                del sess[k]
            sess[_tok(token)] = {"exp": now + SESSION_DAYS * 86400, "seen": now}
            d["sessions"] = sess
            self._save(d)
            self._seen[_tok(token)] = now
            return token

    def valid(self, token, touch=True):
        """Is this session code good? With no PIN set, everyone is. A session also ends after the idle time with no use.
        touch=True (every real request) counts as use; the status check the app makes on its own passes touch=False,
        so merely keeping the page open never keeps you signed in."""
        with self.lock:
            d = self._load()
            if not d.get("hash"):
                return True
            if not token:
                return False
            h = _tok(token)
            raw = d.get("sessions", {}).get(h)
            if raw is None:
                return False
            now = self.clock()
            exp = _exp(raw)
            if exp <= now:
                return False
            recorded = _seen(raw, exp)
            seen = max(recorded if recorded is not None else now, self._seen.get(h, 0))
            idle = d.get("idle_minutes", DEFAULT_IDLE)
            if idle and now - seen > idle * 60:
                d["sessions"].pop(h, None)               # unused for too long: it ends here
                self._save(d)
                self._seen.pop(h, None)
                return False
            if touch:
                self._seen[h] = now
                if recorded is None or now - recorded >= SEEN_WRITE_EVERY:
                    d["sessions"][h] = {"exp": exp, "seen": now}
                    self._save(d)
            return True

    def logout(self, token):
        with self.lock:
            d = self._load()
            if d.get("sessions", {}).pop(_tok(token or ""), None) is not None:
                self._save(d)

    def logout_all(self):
        with self.lock:
            d = self._load()
            if d.get("hash"):
                d["sessions"] = {}
                self._save(d)
