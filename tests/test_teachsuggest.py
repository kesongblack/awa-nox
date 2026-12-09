"""Workspaces, step 11: the weekly review's suggestions go to the Suggested tab, per workspace, never from venting, saved as 'suggested' only on accept."""
import os, sys, tempfile, time
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-ts-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsmigrate, wsstore, teach, noxreview, noxrules, venting   # noqa: E402
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
D = server.DATA; me = sys.modules["nox.server"]
server.save_topics([{"name": "Home", "label": "local-only", "features": [], "tasks": []}])
m = wsmigrate.migrate(D, server.load_topics); teach.migrate_workspace(D, "current-job", D, expect=m["counts"])
wsstore.create(D, "Side projects"); teach.Store(*teach.ws_paths(D, "side-projects"), "side-projects")._save([], {})
today = time.strftime("%Y-%m-%dT%H:%M:%S")
server.quick_log(server.QUICK_DIR(), "assistant", "Done.")
server.quick_log(server.QUICK_DIR(), "user", "No, that is not what I meant, please keep minutes short")
with workspace.using("side-projects"):
    server.quick_log(server.QUICK_DIR(), "assistant", "Ok.")
    server.quick_log(server.QUICK_DIR(), "user", "No, that is wrong, always call the side budget SB")
venting._add(D, "user", "No, that is not what I meant, I always want deadlines at 8 pm") if hasattr(venting, "_add") else None
since = "2000-01-01T00:00:00"
a = " ".join(x["user"] for x in noxreview.gather(me, since))
with workspace.using("side-projects"):
    b = " ".join(x["user"] for x in noxreview.gather(me, since))
check("current job's review reads only its own chats", "keep minutes short" in a and "side budget" not in a)
check("side projects' review reads only its own chats", "side budget" in b and "keep minutes short" not in b)
check("the venting chat is never read", "deadlines at 8 pm" not in a + b)
# accepting a suggestion lands in Teach Nox as 'suggested', in this workspace only
st = noxreview.load(me)
st["pending"] = [{"id": "s1", "kind": "rule", "text": "Keep minutes short", "topic": "", "quotes": [{"text": "please keep minutes short"}], "problem": "wording"}]
noxreview._save(me, st)
r = noxreview.accept(me, [{"id": "s1", "text": "Keep minutes short", "topic": ""}])
ws = teach.Store(*teach.ws_paths(D, "current-job"), "current-job")
e = next(x for x in ws.entries() if x.get("text") == "Keep minutes short")
check("accepted suggestion is a Teach Nox entry marked suggested", e["source"] == "suggested" and len(r["saved"]) == 1)
check("and not in the other workspace", not any(x.get("text") == "Keep minutes short" for x in teach.Store(*teach.ws_paths(D, "side-projects"), "side-projects").entries()))
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
