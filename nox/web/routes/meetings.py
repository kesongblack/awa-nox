"""Voice: dictation, speaking, meeting recordings and their transcripts."""
import re
import secrets
import shutil
from pathlib import Path

from fastapi import Depends, Request
from fastapi.responses import Response, StreamingResponse

from ... import files, live, minutes, recpass, server, speakers, stt
from ..common import Body, Params, Refused, Reply, clean_id, job, open_router, query, send_data, session_token, unlocked, use_workspace, workspace_router
from ..uploads import body_reader, declared_size


def unlocked_or_recording(request: Request, q=Depends(query)):
    """A recording in progress may keep sending audio (and finish or cancel) while the app is locked, with the pass it got
    when it started. Only for that one recording; it can never read anything. Signed-in devices go through the normal lock."""
    request.state.recording = None
    given = request.headers.get("X-AWA-Rec", "")
    if given and server.AUTH.pin_set() and not server.AUTH.valid(session_token(request), touch=False):
        mid = clean_id(q.get("id", ""))
        if recpass.check(given, request.url.path, mid, q.get("topic", "")):
            request.state.recording = (mid, q.get("topic", ""))
            return
    unlocked(request)


def only_that_recording(request, body):
    allowed = request.state.recording
    if allowed and (clean_id(body.get("id", "")) != allowed[0] or body.get("topic") != allowed[1]):
        raise Refused(401, "locked")


router = workspace_router()
recording = open_router(use_workspace, unlocked_or_recording)      # the three routes a recording pass may use
routers = [router, recording]


# ---------- voice ----------

@router.get("/stt/status")
def voice_status():
    s = files.load_settings()
    voices = server.tts_voices()
    return {**stt.status(), "tts": bool(voices), "voices": voices, "language": s.get("stt_language", ""), "model_choice": s.get("stt_model", "turbo"),
            "device": s.get("stt_device", "cpu"), "keep_recordings": s.get("keep_recordings", True), "live": s.get("live_transcribe", True),
            "auto_tasks": s.get("auto_tasks", True), "change_intro": s.get("nox_change_intro", "describe"),
            "speakers_available": speakers.available(), "speaker_labels": s.get("speaker_labels", True),
            "voice": s.get("tts_voice"), "speed": s.get("tts_speed", 1.0)}


@router.post("/stt/transcribe")
def dictate(request: Request, q: Params, read=body_reader):
    """A short voice message: the audio is the body."""
    if declared_size(request) > server.MAX_VOICE:
        raise Refused(413, "That recording is too long for a voice message.")
    folder = server.DATA / "tmp"
    folder.mkdir(parents=True, exist_ok=True)
    audio = folder / ("voice-%s%s" % (secrets.token_hex(4), server.audio_ext(request.headers.get("Content-Type", ""))))
    audio.write_bytes(read())

    def transcribe():
        try:
            s = files.load_settings()
            r = stt.voice_transcribe(audio, q.get("language") or s.get("stt_language", ""), s.get("stt_device", "cpu"))
            return {"text": r["text"], "language": r["language"], "duration": r["duration"]}
        finally:
            audio.unlink(missing_ok=True)

    return job(q.get("cid", ""), "voice", transcribe)


@router.post("/tts")
def speak(body: Body):
    if not body.get("text", "").strip():
        raise Refused(400, "Nothing to say.")
    return send_data(server.tts_speak(body["text"], body.get("voice"), body.get("speed")), "audio/mpeg")


# ---------- recording a meeting ----------

@router.post("/meeting/warm")
def recording_starts(body: Body):
    """Loads the model now so the first words appear sooner, and hands out the recording pass."""
    s = files.load_settings()
    mid = clean_id(body["id"])
    if s.get("live_transcribe", True) and mid:
        live.start(mid, server.meet_dir(body["topic"], mid), body.get("language") or s.get("stt_language", ""), s.get("stt_device", "cpu"))
    return {"ok": True, "pass": recpass.issue(mid, body["topic"]) if mid else ""}


def meeting_upload_checks(request):
    if declared_size(request) > server.MAX_MEETING:
        raise Refused(413, "That recording is larger than %d MB." % (server.MAX_MEETING // 1024 // 1024))


@recording.post("/meeting/chunk")
def recording_piece(request: Request, q: Params, read=body_reader):
    """A recording arrives in pieces, so a paused phone or a dropped connection loses little."""
    meeting_upload_checks(request)
    topic = q["topic"]
    mid = clean_id(q.get("id", "")) or secrets.token_hex(6)
    folder = server.meet_dir(topic, mid)
    seq = int(q.get("seq", 0))
    audio = folder / ("audio" + server.audio_ext(request.headers.get("Content-Type", ""), q.get("name", "")))
    counter = folder / "seq.txt"
    have = int(counter.read_text()) if counter.exists() else 0
    if seq < have:                      # a retried piece we already have
        return {"ok": True, "next": have}
    if seq > have:
        raise Refused(409, "A piece of the recording is missing.", next=have)
    data = read()
    with audio.open("ab") as f:
        f.write(data)
    counter.write_text(str(seq + 1))
    s = files.load_settings()
    running = live.get(mid)
    if running:
        running.touch()
    elif seq == 0 and s.get("live_transcribe", True):
        live.start(mid, audio, q.get("language") or s.get("stt_language", ""), s.get("stt_device", "cpu"))
    return {"ok": True, "next": seq + 1, "id": mid}


@router.post("/meeting/upload")
def upload_recording(request: Request, q: Params, read=body_reader):
    """A whole audio file at once."""
    meeting_upload_checks(request)
    topic = q["topic"]
    mid = clean_id(q.get("id", "")) or secrets.token_hex(6)
    audio = server.meet_dir(topic, mid) / ("audio" + server.audio_ext(request.headers.get("Content-Type", ""), q.get("name", "")))
    audio.write_bytes(read())
    title = (q.get("title") or Path(q.get("name", "")).stem or "Meeting").strip()[:70]
    return server.meeting_start(mid, topic, title, q.get("language", ""), q.get("conv"), audio, server.spk_count(q.get("speakers")))


@recording.post("/meeting/finish")
def recording_finished(body: Body, request: Request):
    """The recording has been uploaded piece by piece: start transcribing."""
    only_that_recording(request, body)
    folder = server.meet_dir(body["topic"], body["id"])
    audio = next((p for p in folder.glob("audio.*")), None)
    if audio is None or audio.stat().st_size < 2000:
        raise Refused(400, "No recording was received.")
    started = server.meeting_start(clean_id(body["id"]), body["topic"], (body.get("title") or "Meeting").strip()[:70],
                                   body.get("language", ""), body.get("conv"), audio, server.spk_count(body.get("speakers")))
    recpass.end(mid=started["id"])
    return {"id": started["id"], "state": started["state"]}


@recording.post("/meeting/cancel")
def recording_thrown_away(body: Body, request: Request):
    """Stops the live transcription and deletes the pieces."""
    only_that_recording(request, body)
    mid = clean_id(body["id"])
    running = live.get(mid)
    if running:
        running.cancel()
    folder = server.meet_dir(body["topic"], body["id"])
    if not any(m.get("id") == mid for m in server.MEET.values()):
        shutil.rmtree(folder, ignore_errors=True)
    recpass.end(mid=mid)
    return {"ok": True}


# ---------- after the meeting ----------

@router.get("/meeting/status")
def meeting_status(q: Params):
    mid = clean_id(q.get("id", ""))
    running = live.get(mid)
    if mid not in server.MEET and running:
        return {"id": mid, "state": "recording", "live": running.snapshot()}
    if mid not in server.MEET:
        folder = next(server.WS().topics_dir().glob("*/meetings/" + mid), None)
        if folder is not None and (folder / "seq.txt").exists():
            return {"id": mid, "state": "recording", "live": None}
    return server.MEET.get(mid) or {"state": "unknown"}


@router.get("/meeting/audio")
def meeting_audio(request: Request, q: Params):
    mid = clean_id(q.get("id", ""))[:24]
    folder = server.WS().meetings_dir(server.slug(q.get("topic", ""))) / mid
    audio = next((p for p in folder.glob("audio.*") if p.suffix.lower() in server.AUDIO_SUFFIXES), None) if mid and folder.is_dir() else None
    if audio is None:
        raise Refused(404, "recording not found")
    return file_in_pieces(request, audio, server.AUDIO_MIME.get(audio.suffix.lower(), "application/octet-stream"))


def file_in_pieces(request, path, content_type):
    """Serves part of a file (HTTP Range), which is what lets an audio player jump to a point without downloading everything."""
    size = path.stat().st_size
    start, end, status = 0, size - 1, 200
    wanted = re.match(r"bytes=(\d*)-(\d*)$", request.headers.get("Range", "").strip())
    if wanted and (wanted.group(1) or wanted.group(2)):
        if wanted.group(1):
            start = int(wanted.group(1))
            end = min(int(wanted.group(2)), size - 1) if wanted.group(2) else size - 1
        else:
            start = max(0, size - int(wanted.group(2)))
        if start > end or start >= size:
            return Response(status_code=416, headers={"Content-Range": "bytes */%d" % size})
        status = 206

    def pieces():
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                piece = f.read(min(65536, left))
                if not piece:
                    break
                left -= len(piece)
                yield piece

    headers = {"Content-Type": content_type, "Accept-Ranges": "bytes", "Content-Length": str(end - start + 1), "Cache-Control": "private, max-age=3600"}
    if status == 206:
        headers["Content-Range"] = "bytes %d-%d/%d" % (start, end, size)
    return StreamingResponse(pieces(), status, headers)


@router.post("/meeting/summarize")
def summarize(body: Body):
    """Minutes or action items from a transcript, written by the local model."""
    return job(body["cid"], body["topic"] + "|minutes", lambda: minutes.run(server, body["topic"], body["name"], body["kind"], body.get("model")))


@router.post("/meeting/speakers")
def name_speakers(body: Body):
    """Renames "Speaker 1" to "Jon" throughout a transcript."""
    topic, name = body["topic"], body["name"]
    names = {k: v.strip()[:40] for k, v in (body.get("map") or {}).items()
             if isinstance(v, str) and v.strip() and "*" not in v and ":" not in v and "\n" not in v}
    with server.LOCK:
        doc = server.read_doc(topic, name)
        renamed = speakers.rename(doc["body"], names)
        if renamed != doc["body"]:
            server.write_doc(topic, name, doc["label"], renamed)
    return {"ok": True}
