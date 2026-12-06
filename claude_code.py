"""AWA: ask Claude Code (the real CLI, signed in with your own Claude account) a question about a repository.

This is the one route that sends code off the laptop, so it is never automatic:
  * the app only calls it after the user explicitly approves each question (checked again here, on the server);
  * it runs read-only: only Read / Grep / Glob / LS are allowed, everything that edits, runs commands or browses is denied,
    and common secret files are denied as well;
  * every use is recorded in <data folder>/cloud-log.md.
"""
import json, os, shutil, subprocess, time
from pathlib import Path

ALLOW = ["Read", "Grep", "Glob", "LS"]
DENY = ["Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "WebFetch", "WebSearch", "Task",
        "Read(**/.env)", "Read(**/.env.*)", "Read(**/*.pem)", "Read(**/*.key)", "Read(**/*.p12)", "Read(**/*.pfx)",
        "Read(**/id_rsa*)", "Read(**/id_ed25519*)", "Read(**/credentials*)", "Read(**/secrets*)", "Read(**/*.kdbx)"]
TIMEOUT = 300
LOG_NAME = "cloud-log.md"
MODELS = [("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-opus-5-5", "Opus 5.5"), ("claude-haiku-5-5", "Haiku 5.5"), ("claude-fable-5-2", "Fable 5.2")]
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
DEFAULT_MODEL, DEFAULT_EFFORT = "claude-sonnet-5-5", "medium"


def binary():
    b = os.environ.get("AWA_CLAUDE_BIN") or shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")
    return b if b and os.path.exists(b) else None


_status = {"t": 0, "v": None}


def status(force=False):
    """{installed, logged_in, version}. Does not call the model, so it costs nothing."""
    if not force and _status["v"] and time.time() - _status["t"] < 60:
        return _status["v"]
    b = binary()
    s = {"installed": bool(b), "logged_in": False, "version": ""}
    if b:
        try:
            s["version"] = subprocess.run([b, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
            r = subprocess.run([b, "auth", "status"], capture_output=True, text=True, timeout=20)
            s["logged_in"] = bool(json.loads(r.stdout or "{}").get("loggedIn"))
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    _status.update(t=time.time(), v=s)
    return s


def log_use(data_dir, repo, question, outcome, chars, model="", effort=""):
    p = Path(data_dir) / LOG_NAME
    if not p.exists():
        p.write_text("# Cloud log\n\nEverything that was sent off this laptop, newest last.\n\n", encoding="utf-8")
    entry = ("## %s: Claude Code\n- Repository: `%s`\n- Model: %s, effort %s\n- Question sent: %s\n"
             "- Claude Code could read files in that folder (read-only; common secret files blocked).\n"
             "- Outcome: %s (%d characters returned)\n\n") % (time.strftime("%Y-%m-%d %H:%M:%S"), repo, model or "default", effort or "default",
                                                              question.replace("\n", " "), outcome, chars)
    with p.open("a", encoding="utf-8") as f:
        f.write(entry)


def complete(system, prompt, model=DEFAULT_MODEL, effort=DEFAULT_EFFORT, sandbox=None):
    """Plain text completion through Claude Code with EVERY tool disabled: text in, text out. Runs in an empty folder, keeps no
    session, and loads no skills, so nothing but the prompt given here is available to it. Only cloud.py (the gate) calls this."""
    model = model if model in {m for m, _ in MODELS} else DEFAULT_MODEL
    effort = effort if effort in EFFORTS else DEFAULT_EFFORT
    st = status(force=True)
    if not st["installed"]:
        raise RuntimeError("Claude Code isn't installed in Ubuntu.")
    if not st["logged_in"]:
        raise RuntimeError("Claude Code isn't signed in in Ubuntu. Open an Ubuntu terminal, run `claude auth login`, then try again.")
    sandbox = Path(sandbox or "/tmp/awa-cloud-sandbox")
    sandbox.mkdir(parents=True, exist_ok=True)
    cmd = [binary(), "-p", "--output-format", "json", "--max-turns", "2", "--model", model, "--effort", effort,
           "--tools", "", "--system-prompt", system or "You are a helpful assistant. Reply with text only.",
           "--no-session-persistence", "--disable-slash-commands"]
    try:
        r = subprocess.run(cmd, input=prompt, cwd=str(sandbox), capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Claude took longer than %d minutes, so I stopped it." % (TIMEOUT // 60))
    out = (r.stdout or "").strip()
    try:
        d = json.loads(out.splitlines()[-1]) if out else {}
    except ValueError:
        d = {}
    text = (d.get("result") or "").strip()
    if r.returncode != 0 or d.get("is_error") or not text:
        raise RuntimeError("Claude didn't give an answer: " + (text or r.stderr or out or "no answer").strip()[:300])
    return text


def ask(repo_path, question, approved, data_dir, model=DEFAULT_MODEL, effort=DEFAULT_EFFORT):
    if not approved:
        raise PermissionError("Claude Code is only used after you approve each question.")
    model = model if model in {m for m, _ in MODELS} else DEFAULT_MODEL
    effort = effort if effort in EFFORTS else DEFAULT_EFFORT
    question = (question or "").strip()
    if not question:
        raise ValueError("The question is empty.")
    repo = Path(repo_path)
    if not repo.is_dir():
        raise ValueError("That repository folder wasn't found.")
    st = status(force=True)
    if not st["installed"]:
        raise RuntimeError("Claude Code isn't installed in Ubuntu.")
    if not st["logged_in"]:
        raise RuntimeError("Claude Code isn't signed in in Ubuntu. Open an Ubuntu terminal, run `claude`, sign in, then try again.")
    prompt = ("Answer this question about the code repository in the current folder. You may only read files. "
              "Be concrete: name the files and functions you relied on.\n\nQuestion: " + question)
    cmd = [binary(), "-p", prompt, "--output-format", "json", "--max-turns", "15", "--model", model, "--effort", effort,
           "--allowedTools", ",".join(ALLOW), "--disallowedTools", ",".join(DENY)]
    try:
        r = subprocess.run(cmd, cwd=str(repo), capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        log_use(data_dir, repo, question, "timed out", 0, model, effort)
        raise RuntimeError("Claude Code took longer than %d minutes, so I stopped it." % (TIMEOUT // 60))
    out = (r.stdout or "").strip()
    try:
        d = json.loads(out.splitlines()[-1]) if out else {}
    except ValueError:
        d = {}
    text = (d.get("result") or "").strip()
    if r.returncode != 0 or d.get("is_error") or not text:
        msg = (text or r.stderr or out or "no answer").strip()[:300]
        log_use(data_dir, repo, question, "failed: " + msg.replace("\n", " "), 0, model, effort)
        raise RuntimeError("Claude Code didn't give an answer: " + msg)
    log_use(data_dir, repo, question, "answered", len(text), model, effort)
    return text
