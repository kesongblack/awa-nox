"""Workspaces, step 2: the store."""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import wsstore as ws

ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
def raises(f):
    try: f()
    except ws.WorkspaceError: return True
    except Exception as e: print("  wrong error:", repr(e)); return False
    return False

root = Path(tempfile.mkdtemp(prefix="awa-wsstore-")) / "data"
root.mkdir()
check("nothing yet", not ws.exists(root) and ws.list_all(root) == [])
a = ws.create(root, "Current job", ws_id="current-job", today="2026-12-09")
check("create writes record and index", ws.exists(root) and a["id"] == "current-job" and (root / "workspaces" / "current-job" / "workspace.json").is_file())
check("defaults", a["default_label"] == "local-only" and a["retention"] == {"chats_days": None, "transcripts_days": None, "audio_days": 90, "trash_days": 30, "venting_days": 30} and a["archived"] is False and a["created"] == "2026-12-09")
b = ws.create(root, "Side projects")
check("id from name", b["id"] == "side-projects")
check("order kept", [r["id"] for r in ws.list_all(root)] == ["current-job", "side-projects"])
check("duplicate id rejected", raises(lambda: ws.create(root, "x", ws_id="current-job")))
check("duplicate name rejected (any case)", raises(lambda: ws.create(root, "SIDE projects")))
for bad_id in ["../x", "a/b", "a\\b", "", "A", "-a", "a-", "all", "venting", "shared", "x" * 41, ".", "..", "a b", 7]:
    check("bad id rejected: %r" % (bad_id,), raises(lambda: ws.create(root, "Name%s" % abs(hash(str(bad_id))), ws_id=bad_id)) if bad_id not in ("",) else raises(lambda: ws.check_id(bad_id)))
check("empty and long names rejected", raises(lambda: ws.create(root, "  ")) and raises(lambda: ws.create(root, "n" * 61)))
check("bad label rejected", raises(lambda: ws.create(root, "Z", default_label="public")))
check("bad retention rejected", raises(lambda: ws.create(root, "Z", retention={"audio_days": 0})) and raises(lambda: ws.create(root, "Z", retention={"nope": 3})) and raises(lambda: ws.create(root, "Z", retention={"audio_days": "9"})))
check("data folder cannot climb out", raises(lambda: ws.create(root, "Z", data_dir="../../x")))
check("failed creates left nothing behind", [r["id"] for r in ws.list_all(root, True)] == ["current-job", "side-projects"])
r = ws.update(root, "side-projects", name="Side work", default_label="cloud-allowed", retention={"audio_days": 30, "venting_days": None})
check("update", r["name"] == "Side work" and r["default_label"] == "cloud-allowed" and r["retention"]["audio_days"] == 30 and r["retention"]["venting_days"] is None and r["retention"]["trash_days"] == 30)
check("rename keeps id", ws.get(root, "side-projects")["name"] == "Side work")
check("rename to existing name rejected", raises(lambda: ws.update(root, "side-projects", name="current JOB")))
check("id, data_dir and created are fixed", raises(lambda: ws.update(root, "side-projects", id="x")) and raises(lambda: ws.update(root, "side-projects", data_dir="/etc")) and raises(lambda: ws.update(root, "side-projects", created="x")))
check("template folder stays inside", raises(lambda: ws.update(root, "side-projects", template_dir="../x")) and raises(lambda: ws.update(root, "side-projects", template_dir="/x")))
check("unknown workspace", raises(lambda: ws.get(root, "nope")) and raises(lambda: ws.update(root, "nope", name="x")))
ws.set_archived(root, "side-projects")
check("archived hidden but kept", [r["id"] for r in ws.list_all(root)] == ["current-job"] and [r["id"] for r in ws.list_all(root, True)] == ["current-job", "side-projects"] and (root / "workspaces" / "side-projects").is_dir())
check("last workspace cannot be archived", raises(lambda: ws.set_archived(root, "current-job")))
ws.set_archived(root, "side-projects", False)
check("unarchive", len(ws.list_all(root)) == 2)
ws.reorder(root, ["side-projects", "current-job"])
check("reorder", [r["id"] for r in ws.list_all(root)] == ["side-projects", "current-job"])
check("bad reorder rejected", raises(lambda: ws.reorder(root, ["current-job"])) and raises(lambda: ws.reorder(root, ["current-job", "current-job"])) and raises(lambda: ws.reorder(root, ["current-job", "x"])))
check("data path: relative inside workspace folder", ws.data_path(root, "side-projects") == root / "workspaces" / "side-projects" / "data")
ws.create(root, "Pointer", data_dir=str(root))
check("data path: absolute pointer kept", ws.data_path(root, "pointer") == root)
check("corrupt index tolerated", (root / "workspaces.json").write_text("{bad") and ws.list_all(root) == [])
# nothing was written outside the root's workspaces.json and workspaces/
check("no writes outside", sorted(p.name for p in root.iterdir()) == ["workspaces", "workspaces.json"] and not list(root.parent.glob("*")) == [] and [p.name for p in root.parent.iterdir()] == ["data"])
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
