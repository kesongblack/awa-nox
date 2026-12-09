"""Workspaces, step 1: the resolver gives exactly the paths the app used before, and nothing else exists yet."""
import os, sys, tempfile, types
from pathlib import Path

work = Path(tempfile.mkdtemp(prefix="awa-wstest-"))
os.environ["AWA_DATA"] = str(work / "data")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import files, workspace

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


files.init(work / "data")
w = workspace.workspace_ctx()
D = work / "data"
check("default workspace id", w.id == "current-job" and workspace.workspace_ctx("current-job").id == "current-job")
check("data folder is the old data folder", w.data == D and w.root == D)
check("tasks files", w.tasks_file() == D / "TASKS.md" and w.tasks_prev() == D / "TASKS.md.prev" and w.tasks_tmp() == D / "TASKS.md.tmp")
check("topic folders", w.topic_dir("a") == D / "topics" / "a" and w.chats_dir("a") == D / "topics" / "a" / "chats"
      and w.docs_dir("a") == D / "topics" / "a" / "docs" and w.meetings_dir("a") == D / "topics" / "a" / "meetings" and w.topics_dir() == D / "topics")
check("quick and trash", w.quick_dir() == D / "quick" and w.trash_dir() == D / "trash")
check("files named as before", [w.completions().name, w.jobs_file().name, w.routing_file().name, w.rules_file().name, w.review_file().name, w.topics_meta().name, w.actions_log().name]
      == ["completions.jsonl", "jobs.json", "routing.json", "nox-rules.json", "nox-review.json", "topics-meta.json", "nox-actions-log.md"])
check("follows files.DATA", (files.init(work / "other"), workspace.workspace_ctx().data)[1] == work / "other")
files.init(D)
stub = types.SimpleNamespace(DATA=work / "stub")
check("a server stand-in's DATA wins (as before)", workspace.ctx_for(stub).tasks_file() == work / "stub" / "TASKS.md")
try:
    workspace.ctx_for(types.SimpleNamespace())
    check("an object without DATA is an error, never the real folder", False)
except AttributeError:
    check("an object without DATA is an error, never the real folder", True)
for bad_id in ["other", "../x", "current-job/..", 5]:
    try:
        workspace.workspace_ctx(bad_id)
        check("rejected " + repr(bad_id), bad_id in (None,) )
    except KeyError:
        check("rejected " + repr(bad_id), True)
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
