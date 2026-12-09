"""Self-test for claude_code.py using a stand-in `claude` program (nothing is sent anywhere). Run: python3 test_claude_code.py"""
import json, os, shutil, stat, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import claude_code as cl

work = Path.home() / "awa-cltest"
shutil.rmtree(work, ignore_errors=True)
(work / "repo").mkdir(parents=True)
(work / "data").mkdir()
rec = work / "args.json"
stub = work / "claude"

def make_stub(logged_in=True, answer="stub answer", exit_code=0, is_error=False):
    stub.write_text("""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:1] == ["--version"]: print("9.9.9 (stub)"); sys.exit(0)
if a[:2] == ["auth", "status"]: print(json.dumps({"loggedIn": %s})); sys.exit(0)
json.dump({"args": a, "cwd": os.getcwd()}, open(%r, "w"))
print(json.dumps({"result": %r, "is_error": %s}))
sys.exit(%d)
""" % (logged_in, str(rec), answer, is_error, exit_code))
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    os.environ["AWA_CLAUDE_BIN"] = str(stub)
    cl._status.update(t=0, v=None)

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc):
    try: fn(); return False
    except exc: return True

make_stub()
st = cl.status(force=True)
check("status reports installed + signed in", st["installed"] and st["logged_in"] and "stub" in st["version"])

check("refuses without approval", raises(lambda: cl.ask(work / "repo", "why?", False, work / "data"), PermissionError))
check("nothing was run or logged without approval", not rec.exists() and not (work / "data" / cl.LOG_NAME).exists())

ans = cl.ask(work / "repo", "Why does login fail?\nIt says error 401", True, work / "data")
check("returns the answer", ans == "stub answer")
call = json.loads(rec.read_text())
check("runs inside the repository folder", call["cwd"] == str((work / "repo").resolve()) or call["cwd"] == str(work / "repo"))
args = call["args"]
check("print mode, json output, turn limit", "-p" in args and args[args.index("--output-format") + 1] == "json" and "--max-turns" in args)
allowed = args[args.index("--allowedTools") + 1].split(",")
denied = args[args.index("--disallowedTools") + 1].split(",")
check("only read tools are allowed", sorted(allowed) == ["Glob", "Grep", "LS", "Read"])
check("editing, commands and browsing are denied", all(t in denied for t in ("Bash", "Edit", "Write", "WebFetch", "WebSearch", "NotebookEdit")))
check("secret files are denied", all(t in denied for t in ("Read(**/.env)", "Read(**/*.pem)", "Read(**/id_rsa*)", "Read(**/credentials*)")))
check("the question is in the prompt", "Why does login fail?" in args[args.index("-p") + 1] and "error 401" in args[args.index("-p") + 1])
check("no skip-permissions flag", not any("dangerously" in a for a in args))
check("default is Sonnet 5.5 at medium effort", args[args.index("--model") + 1] == "claude-sonnet-5-5" and args[args.index("--effort") + 1] == "medium")
cl.ask(work / "repo", "q", True, work / "data", "claude-opus-5-5", "high")
a2 = json.loads(rec.read_text())["args"]
check("model and effort can be changed", a2[a2.index("--model") + 1] == "claude-opus-5-5" and a2[a2.index("--effort") + 1] == "high")
cl.ask(work / "repo", "q", True, work / "data", "evil; rm -rf /", "bogus")
a3 = json.loads(rec.read_text())["args"]
check("unknown model/effort fall back to the defaults", a3[a3.index("--model") + 1] == "claude-sonnet-5-5" and a3[a3.index("--effort") + 1] == "medium")
check("log records model and effort", "claude-opus-5-5, effort high" in (work / "data" / cl.LOG_NAME).read_text())

log = (work / "data" / cl.LOG_NAME).read_text()
check("use is recorded in the cloud log", "Claude Code" in log and "Why does login fail?" in log and "answered" in log and str(work / "repo") in log)

make_stub(logged_in=False)
check("not signed in gives a clear message", raises(lambda: cl.ask(work / "repo", "q", True, work / "data"), RuntimeError))
make_stub(exit_code=1, answer="", is_error=True)
check("a failing run is reported and logged", raises(lambda: cl.ask(work / "repo", "q2", True, work / "data"), RuntimeError) and "failed" in (work / "data" / cl.LOG_NAME).read_text())
make_stub()
check("empty question refused", raises(lambda: cl.ask(work / "repo", "  ", True, work / "data"), ValueError))
check("missing folder refused", raises(lambda: cl.ask(work / "nope", "q", True, work / "data"), ValueError))
os.environ["AWA_CLAUDE_BIN"] = str(work / "does-not-exist")
cl._status.update(t=0, v=None)
check("not installed is detected and reported clearly",
      cl.binary() is None and not cl.status(force=True)["installed"] and raises(lambda: cl.ask(work / "repo", "q", True, work / "data"), RuntimeError))

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
