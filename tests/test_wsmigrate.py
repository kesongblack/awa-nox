"""Workspaces, step 3: migration into Current job."""
import json, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import wsmigrate as m, wsstore, workspace

ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)

def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in Path(root).rglob("*") if p.is_file() and p.relative_to(root).parts[0] not in m.OWN and not p.relative_to(root).parts[0].startswith("workspaces-")}

def make(tmp, name="data"):
    root = Path(tmp) / name
    (root / "topics" / "alpha" / "chats").mkdir(parents=True)
    (root / "topics" / "beta" / "docs").mkdir(parents=True)
    (root / "quick").mkdir()
    (root / "TASKS.md").write_text("tasks", encoding="utf-8")
    (root / "topics" / "alpha" / "chats" / "chat.jsonl").write_text('{"a":1}\n', encoding="utf-8")
    (root / "topics" / "beta" / "docs" / "x.md").write_text("doc", encoding="utf-8")
    (root / "quick" / "chat.jsonl").write_text("{}\n", encoding="utf-8")
    (root / "settings.json").write_text("{}", encoding="utf-8")
    (root / "nox-rules.json").write_text(json.dumps([{"id": "1", "text": "a"}, {"id": "2", "text": "b"}]), encoding="utf-8")
    (root / "routing.json").write_text(json.dumps({"task": {"add": ["log this", "note it"], "block": ["x y"]}, "action": {"add": [], "block": []}}), encoding="utf-8")
    return root

TOPICS = [{"name": "Alpha", "tasks": [1, 2, 3]}, {"name": "Beta", "tasks": [4]}]
tmp = tempfile.mkdtemp(prefix="awa-wsmig-")

# fresh install: empty data folder
fresh = Path(tmp) / "fresh"; fresh.mkdir()
r = m.migrate(fresh, lambda: [])
check("fresh install migrates", r["state"] == "done" and r["counts"]["topics"] == 0 and m.migrated(fresh))

# existing install
root = make(tmp)
before = snapshot(root)
r = m.migrate(root, lambda: TOPICS, today="2026-12-09")
c = r["counts"]
check("existing install migrates", r["state"] == "done")
check("counts are right", (c["topics"], c["tasks"], c["rules"], c["phrases"]) == (2, 4, 2, 3))
check("message", r["message"] == "Moved into Current job: 2 topics, 4 tasks, 2 rules, 3 phrases")
check("not one existing file changed or moved", snapshot(root) == before)
check("workspace points at the same folder", wsstore.data_path(root, "current-job") == root.resolve() and wsstore.get(root, "current-job")["default_label"] == "local-only")
check("venting starts empty", (root / "venting").is_dir() and not any((root / "venting").iterdir()))
check("flag written with counts", m.status(root)["done"] and m.status(root)["counts"] == c)
check("safety copy of control files", (root / m.status(root)["safety_copy"] / "TASKS.md").read_text() == "tasks" and (root / m.status(root)["safety_copy"] / "nox-rules.json").is_file())
check("resolver follows the pointer", workspace.workspace_ctx(root=root).data == root.resolve())

# run twice
files1 = sorted(str(p) for p in root.rglob("*"))
r2 = m.migrate(root, lambda: TOPICS)
check("second run is a no-op", r2["state"] == "already" and sorted(str(p) for p in root.rglob("*")) == files1)

# count mismatch aborts and leaves the old behaviour
root2 = make(tmp, "data2")
calls = {"n": 0}
def flaky():
    calls["n"] += 1
    return TOPICS if calls["n"] == 1 else TOPICS[:1]
r3 = m.migrate(root2, flaky, now="T1")
check("mismatch aborts", r3["state"] == "aborted" and "Counts changed" in r3["message"])
check("nothing of the migration is left in place", not (root2 / "workspaces.json").exists() and not (root2 / "workspaces").exists() and not (root2 / "venting").exists() and not (root2 / m.FLAG).exists() and not m.migrated(root2))
check("what was added is set aside, not deleted", (root2 / "workspaces-rolledback-T1" / "workspaces.json").is_file())
check("old data untouched after abort", snapshot(root2) == snapshot(make(tmp, "data2-ref")))
check("resolver falls back to the old folder", workspace.workspace_ctx(root=root2).data == root2)
r4 = m.migrate(root2, lambda: TOPICS)
check("retry after an abort works", r4["state"] == "done" and m.migrated(root2))

# a changing file count during migration also aborts
root3 = make(tmp, "data3")
n = {"i": 0}
def growing():
    n["i"] += 1
    if n["i"] == 2:
        (root3 / "late.txt").write_text("x")
    return TOPICS
check("file count change aborts", m.migrate(root3, growing, now="T2")["state"] == "aborted" and not m.migrated(root3))

# rollback
root4 = make(tmp, "data4"); ref = snapshot(root4)
m.migrate(root4, lambda: TOPICS)
dest = m.rollback(root4, now="R1")
check("rollback sets everything aside", dest and not (root4 / "workspaces.json").exists() and not (root4 / "workspaces").exists() and not (root4 / m.FLAG).exists() and (dest / "workspaces.json").is_file())
check("rollback leaves data identical", snapshot(root4) == ref and workspace.workspace_ctx(root=root4).data == root4)
check("migrate again after rollback", m.migrate(root4, lambda: TOPICS)["state"] == "done")
(root4 / "venting" / "v.jsonl").write_text("private")
m.rollback(root4, now="R2")
check("rollback keeps a venting folder that has content", (root4 / "venting" / "v.jsonl").read_text() == "private")

# a workspaces.json that is not ours is never overwritten
root5 = make(tmp, "data5")
wsstore.create(root5, "Other", ws_id="other")
before5 = (root5 / "workspaces.json").read_text()
r5 = m.migrate(root5, lambda: TOPICS, now="T5")
check("foreign workspaces.json left alone", r5["state"] == "aborted" and (root5 / "workspaces.json").read_text() == before5 and (root5 / "workspaces" / "other").is_dir())
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
