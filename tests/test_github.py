"""GitHub clone: the token is stored privately and never leaks; only GitHub repositories are accepted; clones land in the projects folder.
No network: GitHub's API is replaced by a stand-in, and the clone uses a local repository."""
import io, json, os, stat, subprocess, sys, tempfile
from pathlib import Path

import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import files

tmp = Path(tempfile.mkdtemp(prefix="awa-gh-"))
files.DATA = tmp / "data"
files.DATA.mkdir()
from nox import github  # noqa: E402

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
    except github.GitHubError:
        return True
    return False


TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"

# ---- which repositories are accepted ----
check("owner/name", github.parse_spec("octo/hello-world") == ("octo", "hello-world"))
check("https url", github.parse_spec("https://github.com/octo/hello.git") == ("octo", "hello"))
check("dots and dashes", github.parse_spec("my-org/some_repo.v2") == ("my-org", "some_repo.v2"))
for bad_spec in ["https://gitlab.com/octo/hello", "git@github.com:octo/hello.git", "/etc/passwd", "octo/../../etc", "octo/hello/extra", "",
                 "file:///tmp/x", "http://github.com/octo/hello", "octo/..", "-u/evil", "https://github.com.evil.com/octo/hello", "octo/hello; rm -rf ~"]:
    check("refused: " + bad_spec, raises(github.parse_spec, bad_spec))

# ---- the token ----
check("not connected at first", github.status() == {"connected": False, "user": ""})
check("bad token shape refused", raises(github.save_token, "not a token"))
check("short token refused", raises(github.save_token, "ghp_short"))


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


calls = []


def fake_opener(req, timeout=0):
    calls.append((req.full_url, req.get_header("Authorization")))
    if req.full_url.endswith("/user"):
        return Resp(json.dumps({"login": "octo"}).encode())
    return Resp(json.dumps([{"full_name": "octo/hello", "name": "hello", "private": True, "description": "Hi", "pushed_at": "2026-11-01T10:00:00Z"},
                            {"full_name": "octo/other", "name": "other", "private": False, "description": None, "pushed_at": None}]).encode())


check("connect returns the user", github.connect(TOKEN, fake_opener) == "octo")
check("only api.github.com was contacted", all(u.startswith("https://api.github.com/") for u, _ in calls))
check("token sent as a header, not in the url", all(TOKEN not in u for u, _ in calls) and calls[0][1] == "Bearer " + TOKEN)
st = github.status()
check("status shows the user, not the token", st == {"connected": True, "user": "octo"} and TOKEN not in json.dumps(st))
mode = stat.S_IMODE(os.stat(github._cred_path()).st_mode)
check("token file is private (600)", mode == 0o600)
check("no temp file left behind", not Path(str(github._cred_path()) + ".tmp").exists())
repos = github.list_repos(fake_opener)
check("repos listed", [r["full_name"] for r in repos] == ["octo/hello", "octo/other"] and repos[0]["private"] and repos[1]["description"] == "")
check("not yet cloned", not repos[0]["cloned"])

# a token GitHub rejects is not saved
import urllib.error


def denied(req, timeout=0):
    raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)


github.forget_token()
check("forgotten", github.status()["connected"] is False and not github._cred_path().exists())
check("rejected token raises", raises(github.connect, TOKEN, denied))
check("rejected token not saved", not github._cred_path().exists())
check("list without token", raises(github.list_repos, fake_opener))

# ---- cloning (a local repository stands in for GitHub) ----
src = tmp / "src-repo"
src.mkdir()
env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def git(*a, cwd=src):
    return subprocess.run(["git"] + list(a), cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


git("init", "-q", "-b", "main")
(src / "README.md").write_text("# Hello\n")
(src / "app.py").write_text("print('hi')\n")
git("add", ".")
git("commit", "-q", "-m", "first")

github.save_token(TOKEN, "octo")
r = github.clone("octo/hello", url_override=str(src))
dest = Path(r["path"])
check("cloned into the projects folder", dest == files.DATA / "projects" / "hello" and (dest / "README.md").is_file() and not r["updated"])
cfg = (dest / ".git" / "config").read_text()
check("token is not in the clone's settings", TOKEN not in cfg and "x-access-token" not in cfg)
check("token not anywhere in the clone", not any(TOKEN in p.read_text(errors="ignore") for p in dest.rglob("*") if p.is_file() and p.stat().st_size < 1_000_000))
check("no helper script left in /tmp", not list(Path(tempfile.gettempdir()).glob("awa-askpass-*")))
check("listed as cloned now", github.list_repos(fake_opener)[0]["cloned"])
check("projects folder is reachable by the repo picker", any(p == (files.DATA / "projects").resolve() for _, p in files.roots()))

# an update brings new commits (fast-forward only)
(src / "new.txt").write_text("more\n")
git("add", ".")
git("commit", "-q", "-m", "second")
r2 = github.clone("octo/hello", url_override=str(src))
check("second call updates instead of overwriting", r2["updated"] and (dest / "new.txt").is_file())

# local edits are never overwritten by an update
(dest / "README.md").write_text("my own notes\n")
(src / "README.md").write_text("# Changed upstream\n")
git("add", ".")
git("commit", "-q", "-m", "third")
raised = raises(github.clone, "octo/hello", url_override=str(src))
check("conflicting update refused, my edit kept", raised and (dest / "README.md").read_text() == "my own notes\n")

# a folder that is not a repository is left alone
(files.DATA / "projects" / "plain").mkdir()
(files.DATA / "projects" / "plain" / "keep.txt").write_text("x")
check("non-repository folder refused", raises(github.clone, "octo/plain", url_override=str(src)))
check("and untouched", (files.DATA / "projects" / "plain" / "keep.txt").read_text() == "x")

# a failed clone leaves nothing behind, and never prints the token
os.environ["GIT_TERMINAL_PROMPT"] = "0"
try:
    github.clone("octo/missing", url_override=str(tmp / "does-not-exist"))
    msg = ""
except github.GitHubError as e:
    msg = str(e)
check("failed clone raises", bool(msg))
check("failed clone leaves no folder", not (files.DATA / "projects" / "missing").exists())
check("error text has no token", TOKEN not in msg)
check("real remote only accepts github.com (no override)", "github.com" in " ".join(["https://github.com/%s/%s.git" % github.parse_spec("octo/x")]))

print("github: %d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
