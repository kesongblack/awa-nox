"""New meeting documents get a Word copy under Files/<workspace>/<topic>/<meeting>; your own changes to a copy are never overwritten."""
import os, tempfile, zipfile
from pathlib import Path
from xml.dom import minidom

tmp = Path(tempfile.mkdtemp(prefix="awa-filing-"))
os.environ["AWA_DATA"] = str(tmp / "data")
os.environ["AWA_DROP"] = str(tmp / "drop")
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import files  # noqa: E402
files.init(tmp / "data")
files.default_upload_dir = lambda: tmp / "inbox"
from nox import dropbox, filing, server  # noqa: E402

server.DATA = tmp / "data"
files.init(tmp / "data")
ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


def text(p):
    x = minidom.parseString(zipfile.ZipFile(p).read("word/document.xml"))
    return "\n".join("".join(t.firstChild.data if t.firstChild else "" for t in para.getElementsByTagName("w:t")) for para in x.getElementsByTagName("w:p"))


T = "Patrol Deployment and Monitoring System (PDMS)"
server.save_topics([{"name": T, "label": "cloud-allowed", "tasks": []}])
drop = tmp / "drop"
folder = drop / "Current job" / "PDMS" / "PDMS Meeting"

server.write_doc(T, "Meeting - PDMS Meeting 2026-12-10", "local-only", "# PDMS Meeting\n\nhello <all> & **welcome**")
copy = folder / "Meeting - PDMS Meeting 2026-12-10.docx"
check("transcript filed under workspace / topic / meeting", copy.is_file())
check("readable Word text", copy.is_file() and text(copy) == "PDMS Meeting\n\nhello <all> & welcome")
server.write_doc(T, "Minutes - PDMS Meeting 2026-12-10", "local-only", "# Minutes\n- one\n- [ ] two")
server.write_doc(T, "Action items - PDMS Meeting 2026-12-10 - 2", "local-only", "x")
check("minutes and action items join it", sorted(p.name for p in folder.iterdir()) == [
    "Action items - PDMS Meeting 2026-12-10 - 2.docx", "Meeting - PDMS Meeting 2026-12-10.docx", "Minutes - PDMS Meeting 2026-12-10.docx"])

server.write_doc(T, "Meeting - PDMS Meeting 2026-12-10", "local-only", "speakers added")
check("an untouched copy is refreshed", text(copy) == "speakers added")
copy.write_bytes(b"my own edit")
server.write_doc(T, "Meeting - PDMS Meeting 2026-12-10", "local-only", "again")
check("a copy you changed is left alone", copy.read_bytes() == b"my own edit")
copy.unlink()
server.write_doc(T, "Meeting - PDMS Meeting 2026-12-10", "local-only", "once more")
check("a copy you removed is not brought back", not copy.exists())

server.write_doc(T, "Compliance log", "local-only", "x")
log = drop / "Current job" / "PDMS" / "Compliance log.docx"
check("other documents go into the topic folder", log.is_file())
check("a local-only copy stays local-only, also after a rename", filing.file_label(log, "cloud-allowed") == "local-only")
log.rename(drop / "renamed.docx")
check("renamed copy still local-only", filing.file_label(drop / "renamed.docx", "cloud-allowed") == "local-only")
server.write_doc(T, "Public plan", "cloud-allowed", "x")
check("a cloud-allowed document's copy follows the topic", filing.file_label(drop / "Current job" / "PDMS" / "Public plan.docx", "cloud-allowed") == "cloud-allowed")
old = server.doc_path(T, "Meeting - Old 2026-11-30")
old.write_text("label: local-only\n\nold\n", encoding="utf-8")
server.write_doc(T, "Meeting - Old 2026-11-30", "local-only", "edited")
check("documents from before are not filed", not (drop / "Current job" / "PDMS" / "Old").exists())

mine = folder / "Minutes - PDMS Meeting 2026-12-10.docx"
check("meeting copy stays local-only in a cloud-allowed topic", filing.file_label(mine, "cloud-allowed") == "local-only")
check("other files keep the topic's label", filing.file_label(drop / "plan.docx", "cloud-allowed") == "cloud-allowed")
check("topic without brackets and odd characters", filing.short_topic("Home / Admin") == "Home / Admin" and filing._folder_name("Home / Admin", "x") == "Home   Admin")
check("the app can open the copy", files.read_file(str(mine))["text"].find("one") >= 0)

sound = tmp / "audio.webm"
sound.write_bytes(b"sound")
server.write_doc(T, "Meeting - Standup 2026-12-10 2", "local-only", "x")
r = filing.recording(server.WS(), T, "Meeting - Standup 2026-12-10 2", sound)
check("recording goes beside its transcript", r == "Current job/PDMS/Standup/Meeting - Standup 2026-12-10 2.webm" and (drop / r).read_bytes() == b"sound")
(drop / r).unlink()
check("filed once only: a removed recording is not brought back", filing.recording(server.WS(), T, "Meeting - Standup 2026-12-10 2", sound) is None and not (drop / r).exists())
check("the original recording is untouched", sound.read_bytes() == b"sound")

ws = server.WS()
want = {"topic": T, "name": "Meeting - Standup 2026-12-10 2"}
word = drop / "Current job" / "PDMS" / "Standup" / "Meeting - Standup 2026-12-10 2.docx"
check("the Word copy leads back to its meeting", filing.source_of(ws, word) == want)
word.rename(drop / "moved.docx")
check("also after it is moved", filing.source_of(ws, drop / "moved.docx") == want)
(drop / "moved.docx").write_bytes(b"my own edit")
check("a copy you changed opens as a file", filing.source_of(ws, drop / "moved.docx") is None)
server.write_doc(T, "Meeting - Sync 2026-12-10", "local-only", "y")
r = filing.recording(ws, T, "Meeting - Sync 2026-12-10", sound)
check("the recording leads to its meeting", filing.source_of(ws, drop / r) == {"topic": T, "name": "Meeting - Sync 2026-12-10"})
(drop / "song.webm").write_bytes(b"la")
check("other recordings do not", filing.source_of(ws, drop / "song.webm") is None)
check("other documents open as files", filing.source_of(ws, drop / "Current job" / "PDMS" / "Public plan.docx") is None)
check("nothing outside the Files folder", filing.source_of(ws, sound) is None)

mdir = server.WS().meetings_dir(server.slug(T)) / "abc"
mdir.mkdir(parents=True)
(mdir / "audio.webm").write_bytes(b"sound")
(mdir / "meta.json").write_text('{"name": "Meeting - Twice 2026-12-10 (2)"}', encoding="utf-8")
check("a second recording with the same title finds its audio", (server.meeting_audio(T, "Meeting - Twice 2026-12-10 2") or {}).get("id") == "abc")
check("and no other transcript gets it", server.meeting_audio(T, "Meeting - Twice 2026-12-10") is None)

print("test_filing: %d passed, %d failed" % (ok, bad))
raise SystemExit(1 if bad else 0)
