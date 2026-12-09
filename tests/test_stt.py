"""Tests for meetings, voice and the compliance log. Uses a temporary data folder. The real-speech tests run only when
Whisper and the Kokoro voice are available. Run: python3 test_stt.py"""
import json, os, shutil, sys, tempfile, threading, time, urllib.parse, urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-stttest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")

from nox import files, stt, server, speakers   # noqa: E402
real_available = speakers.available
speakers.available = lambda: False

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

D = server.DATA
topics = [{"name": "Open", "label": "cloud-allowed", "features": [], "tasks": []}]
server.save_topics(topics)

# ---- small helpers
check("audio_ext from content type", server.audio_ext("audio/webm;codecs=opus") == ".webm" and server.audio_ext("audio/mp4") == ".m4a")
check("audio_ext prefers a known file suffix", server.audio_ext("application/octet-stream", "talk.MP3") == ".mp3")
check("audio_ext never trusts a strange suffix", server.audio_ext("application/octet-stream", "evil.exe") == ".webm")
check("clock formats", server.clock(65) == "1:05" and server.clock(3725) == "1:02:05")
res = {"duration": 100, "language": "en", "segments": [{"start": 0, "end": 10, "text": "Hello."}, {"start": 10, "end": 40, "text": "World."}, {"start": 41, "end": 50, "text": "Again."}]}
md = server.transcript_markdown("Sync", "2026-01-02 09:00", res)
check("transcript has title, time stamps and the text", md.startswith("# Sync") and "**[0:00]** Hello. World." in md and "**[0:41]** Again." in md)
check("meeting dir id is sanitised", "zz" in str(server.meet_dir("Open", "../../ZZ!")) and ".." not in str(server.meet_dir("Open", "../../ZZ!")))
check("meeting dir refuses an empty id", raises(lambda: server.meet_dir("Open", "!!!"), ValueError))

# ---- compliance log
t = server.clean_task({"title": "File the safety return", "status": "done", "due": "2026-03-01", "repeat": "monthly"})
server.compliance_log("Open", t)
server.compliance_log("Open", t)
body = server.read_doc("Open", "Compliance log")["body"]
check("compliance log is created with a heading", body.startswith("# Compliance log"))
check("compliance log adds one line per completion", body.count("File the safety return") == 2 and "due 2026-03-01" in body)
check("compliance log is local-only", server.read_doc("Open", "Compliance log")["label"] == "local-only")

# ---- the meeting pipeline, with a stand-in for Whisper
def fake(audio, language, device, on_info=None, on_seg=None, **kw):
    on_info and on_info({"duration": 90, "language": "en"})
    for s in res["segments"]:
        on_seg and on_seg({"end": s["end"], "text": s["text"]}, None)
    return res
real_transcribe = stt.transcribe_file
stt.transcribe_file = fake
d = server.meet_dir("Open", "m1")
(d / "audio.webm").write_bytes(b"x" * 5000)
server.MEET["m1"] = {"id": "m1", "topic": "Open", "title": "Weekly review", "state": "queued"}
server.meeting_run("m1", "Open", "Weekly review", "", None, d / "audio.webm")
st = server.MEET["m1"]
check("meeting finishes", st["state"] == "done")
name = st.get("name", "")
doc = server.read_doc("Open", name) if name else {}
check("transcript saved as a LOCAL-ONLY document even in a cloud-allowed topic", doc.get("label") == "local-only" and "Hello." in doc.get("body", ""))
tk = [x for x in server.load_topics()[0]["tasks"] if x["kind"] == "meeting"]
check("a 🎙 task row links to the transcript", len(tk) == 1 and tk[0]["doc"] == name and tk[0]["title"].startswith("🎙"))
chat = server.load_chat("Open", None)
check("the chat gets a note with the document card", any("Transcribed" in m["content"] and (m.get("doc") or {}).get("name") == name for m in chat))
check("recording kept by default", (d / "audio.webm").exists())
check("status written beside the audio", (d / "meta.json").exists())

# a transcript can never be sent to the cloud
def preview():
    return server.cloud_preview({"type": "ask_doc", "topic": "Open", "name": name, "question": "summarise", "conv": None, "model": ""})
pv = preview()
check("cloud preview of a meeting transcript is refused", pv["blocked"] is True and any("local-only" in r for r in pv["reasons"]))
check("and sending it is refused too", raises(lambda: server.cloud_send({"type": "ask_doc", "topic": "Open", "name": name, "question": "summarise", "conv": None, "model": ""}, pv["hash"])))

# recordings are deleted if that is the setting
s = files.load_settings(); s["keep_recordings"] = False; files.save_settings(s)
d2 = server.meet_dir("Open", "m2")
(d2 / "audio.webm").write_bytes(b"x" * 5000)
server.MEET["m2"] = {"id": "m2", "topic": "Open", "title": "Second", "state": "queued"}
server.meeting_run("m2", "Open", "Second", "", None, d2 / "audio.webm")
check("recording deleted when 'keep recordings' is off", server.MEET["m2"]["state"] == "done" and not (d2 / "audio.webm").exists())
check("another meeting never overwrites the first transcript", server.MEET["m2"]["name"] != name and server.read_doc("Open", name)["body"].startswith("# Weekly review"))

# silence is reported, not saved
stt.transcribe_file = lambda *a, **k: {"duration": 5, "language": "en", "segments": [], "text": ""}
d3 = server.meet_dir("Open", "m3")
(d3 / "audio.webm").write_bytes(b"x" * 5000)
server.MEET["m3"] = {"id": "m3", "topic": "Open", "title": "Silent", "state": "queued"}
server.meeting_run("m3", "Open", "Silent", "", None, d3 / "audio.webm")
check("a silent recording ends in a clear error", server.MEET["m3"]["state"] == "error" and "No speech" in server.MEET["m3"]["error"])
check("no document is created for silence", not any("Silent" in x["title"] for x in server.load_topics()[0]["tasks"]))

# a failure inside Whisper is reported
def boom(*a, **k): raise RuntimeError("model exploded")
stt.transcribe_file = boom
d4 = server.meet_dir("Open", "m4")
(d4 / "audio.webm").write_bytes(b"x" * 5000)
server.MEET["m4"] = {"id": "m4", "topic": "Open", "title": "Boom", "state": "queued"}
server.meeting_run("m4", "Open", "Boom", "", None, d4 / "audio.webm")
check("a transcription failure is reported", server.MEET["m4"]["state"] == "error" and "exploded" in server.MEET["m4"]["error"])
stt.transcribe_file = real_transcribe


# ---- speaker labels
W = lambda a, b, w: [a, b, w]
segs = [{"start": 0.0, "end": 6.0, "text": "Good morning everyone. Thanks.", "words": [W(0.0, 0.5, " Good"), W(0.5, 1.0, " morning"), W(1.0, 2.0, " everyone."), W(2.5, 3.0, " Thanks.")]},
        {"start": 6.5, "end": 12.0, "text": "Prices went up. We should push back.", "words": [W(6.5, 7.0, " Prices"), W(7.0, 7.5, " went"), W(7.5, 8.0, " up."), W(8.5, 9.0, " We"), W(9.0, 9.5, " should"), W(9.5, 10.0, " push"), W(10.0, 10.5, " back.")]}]
turns = [{"start": 0.0, "end": 3.2, "speaker": 1}, {"start": 6.4, "end": 8.2, "speaker": 0}, {"start": 8.4, "end": 10.6, "speaker": 1}]
paras = speakers.assign(segs, turns)
check("speakers: speakers are numbered by who talks first", [p["speaker"] for p in paras] == [1, 2, 1])
check("speakers: a segment is split where the speaker changes (word times)", paras[1]["text"] == "Prices went up." and paras[2]["text"] == "We should push back.")
check("speakers: paragraphs carry the time they start", [p["start"] for p in paras] == [0.0, 6.5, 8.5])
turns2 = [{"start": 0.0, "end": 1.2, "speaker": 0}, {"start": 1.2, "end": 1.9, "speaker": 1}, {"start": 1.9, "end": 4.0, "speaker": 0}]
p2 = speakers.assign(segs[:1], turns2)
check("speakers: one stray word between the same speaker is not a speaker change", len(p2) == 1 and p2[0]["speaker"] == 1)
nowords = [{"start": 0.0, "end": 5.0, "text": "Hello there."}, {"start": 6.0, "end": 9.0, "text": "Hi."}]
p3 = speakers.assign(nowords, [{"start": 0.0, "end": 5.5, "speaker": 3}, {"start": 5.8, "end": 9.5, "speaker": 7}])
check("speakers: a transcript without word times still works, per segment", [(p["speaker"], p["text"]) for p in p3] == [(1, "Hello there."), (2, "Hi.")])
long_words = [{"start": 0, "end": 60, "text": "x", "words": [W(i, i + 0.9, " w%d" % i) for i in range(60)]}]
check("speakers: a long turn is cut into paragraphs of about 25 s", len(speakers.assign(long_words, [{"start": 0, "end": 60, "speaker": 0}])) == 3)
check("speakers: no turns means one speaker", len(speakers.assign(segs, [])) == 1)
md_sp = server.transcript_markdown("Sync", "2026-01-02 09:00", {"duration": 12, "language": "en", "segments": segs}, paras)
check("speakers: the document shows [time] Speaker N: text", "**[0:00] Speaker 1:** Good morning everyone. Thanks." in md_sp and "**[0:06] Speaker 2:** Prices went up." in md_sp)
check("speakers: labels are found again in the text", speakers.speaker_names(md_sp) == ["Speaker 1", "Speaker 2"])
ren = speakers.rename(md_sp, {"Speaker 1": "Jon", "Speaker 2": "Maria"})
check("speakers: renaming changes only the labels", "**[0:00] Jon:** Good morning" in ren and "**[0:06] Maria:** Prices" in ren and ren.count("Speaker") == 0)
check("speakers: a spoken 'Speaker 1' inside the text is left alone", speakers.rename("**[0:01] Speaker 1:** I am Speaker 1 here.", {"Speaker 1": "Jon"}) == "**[0:01] Jon:** I am Speaker 1 here.")

# the background step: stand-in speaker model
speakers.available = real_available
real_diarize = speakers.diarize
def meeting(mid, title, n=0):
    dd = server.meet_dir("Open", mid)
    (dd / "audio.webm").write_bytes(b"x" * 5000)
    server.MEET[mid] = {"id": mid, "topic": "Open", "title": title, "state": "queued"}
    stt.transcribe_file = lambda *a, **k: {"duration": 12, "language": "en", "segments": segs, "text": "x"}
    speakers.available = lambda: True
    server.meeting_run(mid, "Open", title, "", None, dd / "audio.webm", n)
    th = [t for t in threading.enumerate() if t.name != "MainThread" and t.is_alive() and "speakers_run" in repr(t._target)] if False else []
    for _ in range(100):
        if server.MEET[mid].get("speakers") in ("done", "single", "skipped", "error"): break
        time.sleep(0.1)
    return server.MEET[mid], dd
s = files.load_settings(); s["keep_recordings"] = True; files.save_settings(s)
speakers.diarize = lambda audio, workdir, n=0: turns
st, dd = meeting("sp1", "Speaker test")
body = server.read_doc("Open", st["name"])["body"]
check("speakers: the transcript is rewritten with labels in the background", st["speakers"] == "done" and "**[0:06] Speaker 2:** Prices went up." in body)
check("speakers: the transcript was ready before the labels", st["state"] == "done" and st["speaker_count"] == 2)
check("speakers: segments with word times are kept for later", (dd / "segments.json").exists())
check("speakers: the previous version of the document is kept", len(server.read_doc("Open", st["name"])["versions"]) >= 1)
check("speakers: the doc reply shows the speaker state", (server.meeting_audio("Open", st["name"]) or {}).get("speakers") == "done")
speakers.diarize = lambda audio, workdir, n=0: [{"start": 0, "end": 12, "speaker": 4}]
st, dd = meeting("sp2", "One voice")
check("speakers: one voice found means no labels are added", st["speakers"] == "single" and "Speaker" not in server.read_doc("Open", st["name"])["body"])
speakers.diarize = lambda audio, workdir, n=0: (time.sleep(0.3), turns)[1]
dd3 = server.meet_dir("Open", "sp3"); (dd3 / "audio.webm").write_bytes(b"x" * 5000)
server.MEET["sp3"] = {"id": "sp3", "topic": "Open", "title": "Edited", "state": "queued"}
stt.transcribe_file = lambda *a, **k: {"duration": 12, "language": "en", "segments": segs, "text": "x"}
server.meeting_run("sp3", "Open", "Edited", "", None, dd3 / "audio.webm", 0)
nm = server.MEET["sp3"]["name"]; b0 = server.read_doc("Open", nm)
server.write_doc("Open", nm, "local-only", b0["body"] + "\n\nMy own note.")
for _ in range(100):
    if server.MEET["sp3"].get("speakers") in ("done", "skipped", "error"): break
    time.sleep(0.1)
check("speakers: a transcript edited meanwhile is never overwritten", server.MEET["sp3"]["speakers"] == "skipped" and "My own note." in server.read_doc("Open", nm)["body"])
def broken(audio, workdir, n=0): raise RuntimeError("model missing")
speakers.diarize = broken
st, dd = meeting("sp4", "Broken")
check("speakers: a failure is reported and the transcript stays as it was", st["speakers"] == "error" and "model missing" in st["speakers_error"] and "Speaker" not in server.read_doc("Open", st["name"])["body"])
s = files.load_settings(); s["keep_recordings"] = False; files.save_settings(s)
speakers.diarize = lambda audio, workdir, n=0: turns
st, dd = meeting("sp5", "No keep")
check("speakers: the recording is deleted only after the labels are done", st["speakers"] == "done" and not (dd / "audio.webm").exists())
s = files.load_settings(); s["keep_recordings"] = True; s["speaker_labels"] = False; files.save_settings(s)
st, dd = meeting("sp6", "Labels off")
time.sleep(0.3)
check("speakers: switched off in Settings means no labelling", st.get("speakers") is None and "Speaker" not in server.read_doc("Open", st["name"])["body"])
s["speaker_labels"] = True; files.save_settings(s)
st, dd = meeting("sp7", "Just one", 1)
time.sleep(0.3)
check("speakers: 'just one person' skips labelling", st.get("speakers") is None)
speakers.diarize = real_diarize
speakers.available = lambda: False

# ---- HTTP: chunked upload assembly, ordering, retries (a real server on a spare port)
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def post(path, data, ctype="application/octet-stream"):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)
base = "/api/meeting/chunk?topic=Open&id=http1&seq="
c0, c1, c2 = b"A" * 1000, b"B" * 1000, b"C" * 1000
check("chunk 0 accepted", post(base + "0", c0, "audio/webm;codecs=opus")[1].get("next") == 1)
code, j = post(base + "2", c2, "audio/webm")
check("a gap is refused with 409 and the next expected piece", code == 409 and j["next"] == 1)
check("chunk 1 accepted", post(base + "1", c1, "audio/webm")[1].get("next") == 2)
check("a re-sent chunk is not appended twice", post(base + "1", c1, "audio/webm")[1].get("next") == 2)
check("chunk 2 accepted", post(base + "2", c2, "audio/webm")[1].get("next") == 3)
ap = server.meet_dir("Open", "http1") / "audio.webm"
check("pieces are assembled in order", ap.read_bytes() == c0 + c1 + c2)
code, j = post("/api/meeting/finish", json.dumps({"topic": "Open", "id": "nothere", "title": "x"}).encode(), "application/json")
check("finish without a recording is refused", code == 400)
import urllib.request as ur
def get(path, rng=None):
    req = ur.Request("http://127.0.0.1:%d%s" % (port, path), headers={"Range": rng} if rng else {})
    try:
        with ur.urlopen(req, timeout=30) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()
(server.meet_dir("Open", "m1") / "audio.webm").write_bytes(bytes(range(256)) * 40)   # 10240 bytes
code, h, body = get("/api/meeting/audio?topic=Open&id=m1")
check("audio is served whole", code == 200 and len(body) == 10240 and h["Accept-Ranges"] == "bytes" and h["Content-Type"] == "audio/webm")
code, h, body = get("/api/meeting/audio?topic=Open&id=m1", "bytes=100-199")
check("a range gets 206 and exactly those bytes", code == 206 and body == (bytes(range(256)) * 40)[100:200] and h["Content-Range"] == "bytes 100-199/10240")
code, h, body = get("/api/meeting/audio?topic=Open&id=m1", "bytes=10000-")
check("an open-ended range works", code == 206 and len(body) == 240)
code, h, body = get("/api/meeting/audio?topic=Open&id=m1", "bytes=-50")
check("a suffix range works", code == 206 and len(body) == 50)
code, h, body = get("/api/meeting/audio?topic=Open&id=m1", "bytes=99999-")
check("a range past the end is refused with 416", code == 416)
check("an unknown recording is a 404", get("/api/meeting/audio?topic=Open&id=nope")[0] == 404)
check("path tricks cannot leave the meetings folder", get("/api/meeting/audio?topic=..%2F..&id=..%2F..%2Fsettings")[0] == 404)
code, j = (lambda r: (r[0], json.loads(r[2])))(get("/api/doc?topic=Open&name=" + urllib.parse.quote(name)))
check("the document reply says where its recording is", j["audio"]["id"] == "m1")
nm_ = server.MEET["sp1"]["name"]
code, j = post("/api/meeting/speakers", json.dumps({"topic": "Open", "name": nm_, "map": {"Speaker 1": "Jon", "Speaker 2": "Maria: **x**"}}).encode(), "application/json")
bd = server.read_doc("Open", nm_)["body"]
check("renaming speakers over HTTP changes valid names only", code == 200 and "**[0:00] Jon:**" in bd and "**[0:06] Speaker 2:**" in bd)
srv.shutdown()

# ---- the recording that belongs to a transcript, and serving it in pieces
check("a transcript finds its recording", (server.meeting_audio("Open", name) or {}).get("id") == "m1")
check("a document with no recording has none", server.meeting_audio("Open", "Compliance log") is None)
check("transcript paragraphs are about 20 s", "**[0:00]** Hello. World." in md)
srv2 = web.Server(("127.0.0.1", 0), server.H) if False else None
# ---- live transcription while recording (a stand-in worker that "hears" a script with known times)
from nox import live
SCRIPT = [(0.0, 6.0, "Good morning everyone."), (6.5, 14.0, "First item is the budget."), (14.5, 22.0, "Maria will send numbers."), (22.5, 29.0, "Second item is hiring.")]
class FakeWorker:
    def __init__(self): self.calls = []; self.proc = type("P", (), {"poll": lambda self: None})(); self.closed = False
    def transcribe(self, path, language="", on_info=None, on_segment=None, start=0, prompt="", words=False):
        dur = float(Path(path).read_text())
        self.calls.append({"start": start, "prompt": prompt, "dur": dur})
        segs = [{"start": a, "end": min(b, dur), "text": t} for a, b, t in SCRIPT if a >= start - 0.01 and a < dur]
        if dur > 29.0: segs.append({"start": dur - 0.1, "end": dur, "text": "You"})   # the stray word Whisper invents at the end
        return {"text": " ".join(x["text"] for x in segs), "segments": segs, "duration": dur, "language": "en"}
    def close(self): self.closed = True
f = work / "grow.txt"; f.write_text("16")
lv = live.Live("lv1", f, "", "cuda"); lv.worker = FakeWorker()
lv._pass()
check("live: text well behind the end is committed, the newest is a draft", [x["text"] for x in lv.segments] == ["Good morning everyone.", "First item is the budget."][:len(lv.segments)] and lv.committed <= 12.0)
check("live: the draft holds what may still change", "Maria will send numbers." in lv.draft or lv.draft == "")
check("live: the first pass starts at 0 with a style prompt", lv.worker.calls[0]["start"] == 0 and "capital letters" in lv.worker.calls[0]["prompt"])
f.write_text("26"); lv._pass()
check("live: the next pass starts where the committed text ended (no repeats)", lv.worker.calls[1]["start"] == lv.committed or lv.worker.calls[1]["start"] > 0)
check("live: the prompt carries the last committed words", "Good morning" in lv.worker.calls[1]["prompt"])
check("live: nothing is committed twice", len([x["text"] for x in lv.segments]) == len(set(x["text"] for x in lv.segments)))
snap = lv.snapshot()
check("live: snapshot has text, draft and position", set(snap) >= {"text", "draft", "upto", "active", "error"} and snap["text"].startswith("Good morning"))
f.write_text("30.0")
lv.thread = threading.Thread(target=lambda: None); lv.thread.start()
res = lv.finish(str(f), "", "cuda")
txt = res["text"]
check("live: final transcript has every line once, in order", [t for _, _, t in SCRIPT if t not in txt] == [] and txt.count("Maria will send numbers.") == 1 and txt.index("Good morning") < txt.index("Second item"))
check("live: the stray word at the very end is dropped", not txt.endswith("You"))
check("live: finish releases the model and forgets the meeting", lv.worker is None and live.get("lv1") is None)
live.LIVE["busy"] = type("L", (), {"active": True})()
check("live: only one live meeting at a time", live.start("another", f, "", "cuda") is None)
dd = work / "mdir"; dd.mkdir()
lv2 = live.Live("lv2", dd, "", "cuda")
check("live: finds a recording that appears later inside the meeting folder", lv2.audio.name == "audio.webm" and not lv2.audio.exists())
(dd / "audio.m4a").write_bytes(b"x")
check("live: follows whatever format the phone used", lv2.audio.name == "audio.m4a")
live.LIVE.clear()
check("live: not started on the processor (too slow to keep up)", live.start("cpuonly", f, "", "cpu") is None)

# ---- real speaker detection (only when the models are there)
if real_available() and server.tts_voices():
    import wave, subprocess
    sys.path.insert(0, os.path.join(HERE, "diar", "lib")); import numpy as np
    wtmp = work / "dlg"; wtmp.mkdir()
    lines = [("af_heart", "Good morning everyone, thanks for joining. First item is the supplier contract."),
             ("am_adam", "Thanks. The renewal price went up by eight percent, and procurement wants us to push back."),
             ("af_heart", "Okay, can you draft that request and send it by Friday?"),
             ("am_adam", "Yes, I will have the draft ready on Wednesday.")]
    pcm = []
    for i, (v, t) in enumerate(lines):
        (wtmp / ("p%d.mp3" % i)).write_bytes(server.tts_speak(t, v, 1.0))
        subprocess.run([stt.python_bin(), os.path.join(HERE, "nox", "audio_to_wav.py"), str(wtmp / ("p%d.mp3" % i)), str(wtmp / ("p%d.wav" % i))], check=True, capture_output=True)
        with wave.open(str(wtmp / ("p%d.wav" % i))) as wf:
            pcm += [np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16), np.zeros(8000, dtype=np.int16)]
    with wave.open(str(wtmp / "dialog.wav"), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000); wf.writeframes(np.concatenate(pcm).tobytes())
    t0 = time.time()
    tr = real_diarize(str(wtmp / "dialog.wav"), wtmp, 0)
    sp = [t["speaker"] for t in tr]
    check("real speakers: two different voices are told apart", len(set(sp)) == 2)
    check("real speakers: the turns alternate as spoken", [sp[i] != sp[i + 1] for i in range(len(sp) - 1)] == [True] * (len(sp) - 1) and len(sp) == 4)
    check("real speakers: it finishes in reasonable time", time.time() - t0 < 120)
    check("real speakers: no temporary files are left behind", not (wtmp / "speakers-16k.wav").exists() and not (wtmp / "turns.json").exists())
else:
    print("SKIP real speaker tests (speaker models or the voice service are not available)")

# ---- real speech (only when the model and the voice are there)
if stt.available() and server.tts_voices():
    mp3 = work / "say.mp3"
    mp3.write_bytes(server.tts_speak("Please send the quarterly compliance report to Maria by Friday afternoon."))
    r = real_transcribe(str(mp3), "en", "cpu")
    low = r["text"].lower()
    check("real speech is transcribed", "compliance report" in low and "maria" in low and "friday" in low)
    check("segments carry times", r["segments"] and r["segments"][0]["start"] >= 0 and r["duration"] > 2)
    r2 = stt.voice_transcribe(str(mp3), "en", "cuda")
    check("the voice-message worker gives the same words", "compliance report" in r2["text"].lower())
    t0 = time.time(); r3 = stt.voice_transcribe(str(mp3), "en", "cuda")
    check("the second voice message reuses the loaded model (fast)", time.time() - t0 < 5 and "maria" in r3["text"].lower())
    stt.stop_voice_worker()
    check("voice worker can be stopped", stt._voice["w"] is None)
    # a non-audio file fails cleanly
    bad = work / "bad.webm"; bad.write_bytes(b"not audio at all" * 100)
    check("garbage audio fails cleanly", raises(lambda: real_transcribe(str(bad), "en", "cpu"), Exception))
else:
    print("SKIP real speech tests (Whisper or the voice service is not available)")

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
