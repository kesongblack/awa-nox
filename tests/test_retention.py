"""Workspaces, step 13: retention preview then trash, with fake clocks. Never touches tasks, documents or anything else; nothing is erased."""
import json, os, sys, tempfile, time
from pathlib import Path
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-rt-"))
os.environ["AWA_DATA"] = str(work / "data")
os.environ["AWA_BACKUP_DIR"] = str(work / "bk")
from nox import server, workspace, wsmigrate, wsstore, venting, retention   # noqa: E402
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else:
        bad += 1; print("FAIL:", name)
D = server.DATA
server.save_topics([{"name": "Alpha", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "KEEP-ME", "status": "todo"})]}])
server.write_doc("Alpha", "Report", "local-only", "doc body")
NOW = "2026-12-09T12:00:00"
def old(days): return time.mktime(time.strptime(NOW, "%Y-%m-%dT%H:%M:%S")) - days * 86400
def audio(base, topic, mid, days):
    p = base / "topics" / topic / "meetings" / mid; p.mkdir(parents=True, exist_ok=True)
    f = p / "audio.webm"; f.write_bytes(b"x" * 100); os.utime(f, (old(days), old(days))); (p / "meta.json").write_text("{}")
    return f
a_old = audio(D, "alpha", "m1", 100); a_new = audio(D, "alpha", "m2", 10)
wsmigrate.migrate(D, server.load_topics); wsstore.create(D, "Side projects", retention={"audio_days": 30, "venting_days": 7})
b_old = audio(Path(wsstore.data_path(D, "side-projects")), "beta", "m3", 40); b_new = audio(Path(wsstore.data_path(D, "side-projects")), "beta", "m4", 5)
def vmsg(days, text):
    d = venting.folder(D); d.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(old(days)))
    with (d / "chat.jsonl").open("a") as f: f.write(json.dumps({"role": "user", "content": text, "ts": ts}) + "\n")
vmsg(20, "twenty days ago"); vmsg(8, "eight days ago"); vmsg(2, "two days ago")
def snapshot():
    return {str(p): p.read_bytes() for p in D.rglob("*") if p.is_file() and "venting" not in p.parts and "retention-trash" not in p.parts and p.suffix != ".webm"}
base = snapshot()
pv = retention.preview(D, NOW)
check("venting uses the shortest setting among workspaces", pv["venting"]["days"] == 7 and pv["venting"]["messages"] == 2)
paths = {a["path"] for a in pv["audio"]}
check("audio: each workspace's own limit (90 and 30 days)", paths == {str(a_old.relative_to(D)), str(b_old.relative_to(D))})
check("preview changes nothing", a_old.exists() and b_old.exists() and len(venting.history(D)) == 3 and not (D / "retention-trash").exists())
r = retention.apply(D, NOW)
check("apply moves the old recordings and old chat lines", r["audio"] == 2 and r["venting"] == 2)
check("recent audio stays", a_new.exists() and b_new.exists() and not a_old.exists() and not b_old.exists())
check("recent venting stays, in order", [m["content"] for m in venting.history(D)] == ["two days ago"])
box = Path(r["trash"])
check("nothing is erased: it is all in retention-trash with its path", (box / a_old.relative_to(D)).read_bytes() == b"x" * 100 and (box / b_old.relative_to(D)).exists() and "twenty days ago" in (box / "venting-chat.jsonl").read_text())
check("tasks, documents, meta and rules are untouched", snapshot() == base)
check("a second run finds nothing", retention.preview(D, NOW)["audio"] == [] and retention.preview(D, NOW)["venting"]["messages"] == 0)
wsstore.update(D, "side-projects", retention={"audio_days": None, "venting_days": None}); wsstore.update(D, "current-job", retention={"venting_days": None, "audio_days": None})
audio(D, "alpha", "m9", 500); vmsg(400, "ancient")
p = retention.preview(D, NOW)
check("empty means keep forever", p["audio"] == [] and p["venting"]["days"] is None and p["venting"]["messages"] == 0)
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
