"""AWA: bring a GitHub repository onto the laptop, into the AWA projects folder, so "Code repository" can answer questions about it.

* The access token is the one the user pastes in (a fine-grained token with read-only "Contents" access is enough). It is kept in a file
  only the user can read (mode 600), never shown again, never logged, never put in a URL, a command line or the cloned repo's settings.
* Only github.com is ever contacted, and only when the user taps Connect, List or Clone.
* A clone is a read-only copy. Nothing here pushes, commits or changes the repository.
"""
import json, os, re, stat, subprocess, tempfile, urllib.error, urllib.request
from pathlib import Path

from . import files

API = "https://api.github.com"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
SPEC_RE = re.compile(r"^(?:https://github\.com/)?([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$")
GIT_TIMEOUT = 900


class GitHubError(ValueError):
    pass


def projects_dir():
    d = files.DATA / "projects"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cred_path():
    return files.DATA / "github.json"


# ---------- the token ----------
def load_token():
    try:
        return str(json.loads(_cred_path().read_text(encoding="utf-8")).get("token") or "")
    except (OSError, ValueError):
        return ""


def save_token(token, user=""):
    token = (token or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{20,255}", token):
        raise GitHubError("That doesn't look like a GitHub token. Copy it again from GitHub (it starts with ghp_ or github_pat_).")
    files.DATA.mkdir(parents=True, exist_ok=True)
    p = _cred_path()
    fd = os.open(str(p) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"token": token, "user": user}, f)
    os.replace(str(p) + ".tmp", p)
    os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)


def forget_token():
    try:
        _cred_path().unlink()
    except FileNotFoundError:
        pass


def status():
    """What the app may know: whether a token is saved and whose it is. NEVER the token."""
    try:
        d = json.loads(_cred_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"connected": False, "user": ""}
    return {"connected": bool(d.get("token")), "user": d.get("user") or ""}


# ---------- talking to GitHub (read-only) ----------
def _api(path, token, opener=urllib.request.urlopen):
    req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                                                      "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "awa-local"})
    try:
        with opener(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise GitHubError("GitHub didn't accept that token (it may be wrong, expired, or without access).")
        raise GitHubError("GitHub answered with an error (%s)." % e.code)
    except (urllib.error.URLError, OSError):
        raise GitHubError("Couldn't reach github.com from the laptop. Check the internet connection.")


def connect(token, opener=urllib.request.urlopen):
    """Checks the token against GitHub, then saves it. Returns the user name."""
    token = (token or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{20,255}", token):
        raise GitHubError("That doesn't look like a GitHub token. Copy it again from GitHub (it starts with ghp_ or github_pat_).")
    user = str(_api("/user", token, opener).get("login") or "")
    save_token(token, user)
    return user


def list_repos(opener=urllib.request.urlopen):
    token = load_token()
    if not token:
        raise GitHubError("Connect GitHub first.")
    rows = _api("/user/repos?per_page=100&sort=pushed&affiliation=owner,collaborator,organization_member", token, opener)
    have = {p.name for p in projects_dir().iterdir() if p.is_dir()}
    return [{"full_name": r["full_name"], "private": bool(r.get("private")), "description": (r.get("description") or "")[:160],
             "pushed": (r.get("pushed_at") or "")[:10], "cloned": r["name"] in have} for r in rows if isinstance(r, dict) and r.get("full_name")]


# ---------- cloning ----------
def parse_spec(spec):
    """'owner/name' or 'https://github.com/owner/name(.git)' -> (owner, name). Anything else (other hosts, ssh, local paths) is refused."""
    m = SPEC_RE.match((spec or "").strip())
    if not m or not NAME_RE.match(m.group(2)) or m.group(2) in (".", ".."):
        raise GitHubError("Use the form owner/repository, or a https://github.com/owner/repository address. Only GitHub is supported.")
    return m.group(1), m.group(2)


def _askpass(token):
    """A throwaway helper script git calls to get the password. The token travels in the environment, not on a command line or in a file."""
    fd, path = tempfile.mkstemp(prefix="awa-askpass-", suffix=".sh")
    with os.fdopen(fd, "w") as f:
        f.write('#!/bin/sh\ncase "$1" in\n  Username*) echo x-access-token ;;\n  *) echo "$AWA_GH_TOKEN" ;;\nesac\n')
    os.chmod(path, 0o700)
    return path


def _git(args, token, cwd=None, allow_file=False):
    helper = _askpass(token) if token else ""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
    if token:
        env.update(GIT_ASKPASS=helper, AWA_GH_TOKEN=token)
    try:
        r = subprocess.run(["git", "-c", "credential.helper=", "-c", "protocol.file.allow=" + ("always" if allow_file else "never"), "-c", "core.hooksPath=/dev/null"] + args,
                           cwd=cwd, env=env, capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise GitHubError("That took too long and was stopped.")
    finally:
        if helper:
            try:
                os.unlink(helper)
            except OSError:
                pass
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        last = msg[-1] if msg else "git failed"
        if token:
            last = last.replace(token, "***")
        if "Authentication failed" in last or "could not read Username" in last or "not found" in last.lower():
            last = "GitHub refused access to that repository. Check the name, and that your token can read it."
        raise GitHubError(last[:300])
    return r.stdout


def clone(spec, url_override=None):
    """Clones owner/name into <AWA data>/projects/<name>. If it is already there, it is updated instead (fast-forward only, never overwritten).
    Returns {"path", "name", "updated": bool}. `url_override` is for tests only (a local repository)."""
    owner, name = parse_spec(spec)
    token = load_token()
    dest = projects_dir() / name
    if dest.exists():
        if not (dest / ".git").is_dir():
            raise GitHubError("A folder named “%s” is already in the projects folder and isn't a repository, so I left it alone." % name)
        _git(["pull", "--ff-only", "--no-recurse-submodules"], token, cwd=str(dest), allow_file=bool(url_override))
        return {"path": str(dest), "name": name, "updated": True}
    url = url_override or "https://github.com/%s/%s.git" % (owner, name)
    try:
        _git(["clone", "--no-recurse-submodules", "--", url, str(dest)], token, allow_file=bool(url_override))
    except GitHubError:
        import shutil
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)    # a half-finished clone made by this very call
        raise
    return {"path": str(dest), "name": name, "updated": False}
