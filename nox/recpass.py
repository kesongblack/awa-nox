"""AWA: recording passes. A recording must never stop because the app locked itself (auto-lock) or you tapped the lock button.

When a signed-in device starts a recording it gets a pass for THAT recording only. While the app is locked, the pass lets the
phone keep sending audio pieces, finish the recording (so it gets transcribed) or throw it away. It cannot read anything:
no transcript, no live text, no topics, no files. Every other request still needs the PIN.

* Kept in memory only (a laptop restart ends all passes; the phone then keeps its audio until you sign in again).
* Stored as a hash; tied to one recording id and topic.
* Ends when the recording is finished or cancelled, after 30 minutes with no audio, or 8 hours after it was issued.
"""
import hashlib, hmac, secrets, threading, time

IDLE = 30 * 60
MAX_AGE = 8 * 3600
PASSES = {}
LOCK = threading.Lock()
ALLOWED = ("/api/meeting/chunk", "/api/meeting/finish", "/api/meeting/cancel")


def _h(p):
    return hashlib.sha256(p.encode("utf-8")).hexdigest()


def issue(mid, topic, now=None):
    now = time.time() if now is None else now
    p = secrets.token_urlsafe(24)
    with LOCK:
        for k in [k for k, v in PASSES.items() if _dead(v, now)]:
            del PASSES[k]
        PASSES[_h(p)] = {"mid": mid, "topic": topic, "issued": now, "last": now}
    return p


def _dead(v, now):
    return now - v["last"] > IDLE or now - v["issued"] > MAX_AGE


def check(p, path, mid, topic, now=None):
    """True if pass p allows this one request (path, recording id, topic). A good check counts as use."""
    if not p or path not in ALLOWED or not mid:
        return False
    now = time.time() if now is None else now
    with LOCK:
        v = PASSES.get(_h(p))
        if v is None or _dead(v, now):
            PASSES.pop(_h(p), None)
            return False
        if not (hmac.compare_digest(v["mid"], mid) and v["topic"] == topic):
            return False
        v["last"] = now
        return True


def end(p=None, mid=None):
    with LOCK:
        if p:
            PASSES.pop(_h(p), None)
        if mid:
            for k in [k for k, v in PASSES.items() if v["mid"] == mid]:
                del PASSES[k]
