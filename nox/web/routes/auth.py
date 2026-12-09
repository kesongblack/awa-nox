"""Signing in: the PIN and passkeys."""
import json
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, Request

from ... import auth, files, passkey, server
from ..common import Refused, Reply, open_router, session_token

router = open_router()      # these cannot sit behind the PIN lock; the ones that need a signed-in device check it themselves
routers = [router]


async def sign_in_body(request: Request):
    try:
        return json.loads(await request.body() or b"{}")
    except ValueError:
        raise Refused(400, "Bad request.")


Body = Annotated[dict, Depends(sign_in_body)]


def signed_in(request):
    if not server.AUTH.valid(session_token(request)):
        raise Refused(401, "locked")


def with_cookie(request, token, answer=None):
    """Answer and set (or, with an empty token, clear) the sign-in cookie."""
    host = request.headers.get("Host", "").split(":")[0]
    secure = "" if host in ("localhost", "127.0.0.1", "[::1]") else "; Secure"     # over https (Tailscale) the cookie is HTTPS-only
    cookie = "%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s" % (server.COOKIE, token, auth.SESSION_DAYS * 86400 if token else 0, secure)
    return Reply(answer or {"ok": True}, headers={"Set-Cookie": cookie})


@contextmanager
def auth_errors():
    try:
        yield
    except (auth.AuthError, passkey.PasskeyError) as e:
        wait = getattr(e, "wait", 0)      # too many wrong tries: the app counts down
        raise Refused(429 if wait else 400, str(e), wait=wait)
    except ValueError:
        raise Refused(400, "Bad request.")


# ---------- open to anyone: this is how a device proves itself ----------

@router.get("/auth/status")
def status(request: Request):
    authed = server.AUTH.valid(session_token(request), touch=False)     # checking is not "use": the page cannot keep itself signed in by asking
    answer = {"pin_set": server.AUTH.pin_set(), "authed": authed, "has_passkey": server.AUTH.has_passkeys(), "passkey_ready": passkey.available()}
    theme = files.load_settings().get("theme")      # light/dark is shared by every device (not data: the lock screen uses it too)
    if theme:
        answer["theme"] = theme
    if authed and server.AUTH.pin_set():
        answer.update(idle_minutes=server.AUTH.idle_minutes(), idle_choices=list(auth.IDLE_CHOICES))
    return answer


@router.post("/auth/login")
def login(body: Body, request: Request):
    with auth_errors():
        if not server.AUTH.pin_set():
            raise Refused(400, "No PIN is set.")
        token = server.AUTH.login(str(body.get("pin", "")))
        if token is None:
            raise Refused(401, "Wrong PIN.")
        return with_cookie(request, token)


@router.post("/auth/passkey/login/begin")
def passkey_login_begin(request: Request):
    with auth_errors():
        return passkey.begin_login(server.AUTH, request.headers.get("Origin", ""))


@router.post("/auth/passkey/login/finish")
def passkey_login_finish(body: Body, request: Request):
    with auth_errors():
        passkey.finish_login(server.AUTH, request.headers.get("Origin", ""), body)
        return with_cookie(request, server.AUTH.issue())


@router.post("/auth/logout")
def logout(request: Request):
    with auth_errors():
        server.AUTH.logout(session_token(request))
        return with_cookie(request, "")


# ---------- changing the lock needs a signed-in device ----------

@router.get("/auth/passkeys")
def passkeys(request: Request):
    """Names and dates only, for Settings."""
    signed_in(request)
    return {"passkeys": [{k: c.get(k, "") for k in ("id", "name", "created", "last_used", "rp_id")} for c in server.AUTH.credentials()]}


@router.post("/auth/set")
def set_pin(body: Body, request: Request):
    signed_in(request)
    with auth_errors():
        server.AUTH.set_pin(body.get("pin"), body.get("current"))
        return with_cookie(request, server.AUTH.issue())


@router.post("/auth/remove")
def remove_pin(body: Body, request: Request):
    signed_in(request)
    with auth_errors():
        server.AUTH.remove_pin(body.get("current"))
        return with_cookie(request, "")


@router.post("/auth/passkey/register/begin")
def passkey_register_begin(request: Request):
    signed_in(request)
    with auth_errors():
        return passkey.begin_register(server.AUTH, request.headers.get("Origin", ""))


@router.post("/auth/passkey/register/finish")
def passkey_register_finish(body: Body, request: Request):
    signed_in(request)
    with auth_errors():
        return {"ok": True, "passkey": passkey.finish_register(server.AUTH, request.headers.get("Origin", ""), body)}


@router.post("/auth/passkey/remove")
def passkey_remove(body: Body, request: Request):
    signed_in(request)
    with auth_errors():
        server.AUTH.remove_credential(str(body.get("id", "")))
        return {"ok": True}


@router.post("/auth/idle")
def idle_time(body: Body, request: Request):
    signed_in(request)
    with auth_errors():
        server.AUTH.set_idle(body.get("minutes"))
        return {"ok": True, "idle_minutes": server.AUTH.idle_minutes()}


@router.post("/auth/logout_all")
def logout_everywhere(request: Request):
    signed_in(request)
    with auth_errors():
        server.AUTH.logout_all()
        return with_cookie(request, server.AUTH.issue() if server.AUTH.pin_set() else "")
