"""Settings, backup, scheduled jobs, and "is everything running"."""
import threading
import time
from pathlib import Path

from ... import claude_code, files, jobs, noxactions, noxrules, persona, server, stt, topics_admin, workspace
from ..common import Body, Refused, clean_id, workspace_router
from .files import file_errors

router = workspace_router()
routers = [router]


@router.get("/health")
def health():
    return {"ok": True, "hermes": server.hermes_ok()}


@router.get("/models")
def models():
    return {"models": server.MODELS, "cloud": {"available": False, "why": "Cloud needs the approval gate (Stage 4), which isn't built yet."}}


# ---------- settings ----------

@router.get("/settings")
def settings():
    with file_errors():
        s = files.load_settings()
        last_backup = ""
        try:
            last_backup = Path("/mnt/c/Users/rocal/AWA-backup/backup.log").read_text(encoding="utf-8").strip().splitlines()[-1][:19]
        except (OSError, IndexError):
            pass
        added = [f["path"] for f in s["folders"]]
        return {**s, "cloud_auto_left": max(0, int(s.get("cloud_auto_until", 0) - time.time())),     # seconds, by the laptop's clock
                "suggestions": [x for x in files.suggestions() if x not in added],
                "data_dir": str(server.DATA), "last_backup": last_backup, "version": "Stage 2",
                "word_available": files.word.available(),
                "upload_dir": str(files.upload_dir()), "upload_default": str(files.default_upload_dir()),
                "claude_models": [{"id": m, "label": label} for m, label in claude_code.MODELS], "claude_efforts": claude_code.EFFORTS,
                "persona_default": persona.DEFAULT_STYLE}


@router.post("/settings/folder/add")
def add_folder(body: Body):
    return files.add_folder(body["path"])


@router.post("/settings/folder/remove")
def remove_folder(body: Body):
    return files.remove_folder(body["path"])


@router.post("/settings/upload_dir")
def set_upload_folder(body: Body):
    return files.set_upload_dir(body.get("path", ""), bool(body.get("move", True)))


# settings that are simply on or off
SWITCHES = ("ask_overwrite", "track_changes", "speaker_labels", "live_transcribe", "keep_recordings", "auto_tasks", "persona_enabled")

# how long "send to Claude without asking" can be allowed for, in minutes (0: off). There is no permanent choice.
CLOUD_AUTO_MINUTES = (0, 15, 60, 480)


@router.post("/settings/set")
def change_settings(body: Body):
    """Only known settings with allowed values are saved; anything else is ignored."""
    s = files.load_settings()
    allowed = {
        "theme": ("auto", "light", "dark"),
        "docx_engine": ("auto", "xml"),
        "claude_model": {m for m, _ in claude_code.MODELS},
        "claude_effort": claude_code.EFFORTS,
        "stt_language": ("", "en", "tl", "any"),
        "stt_device": ("cpu", "cuda"),
        "nox_change_intro": noxactions.INTRO_MODES,
        "tts_voice": server.tts_voices(),
    }
    for key, choices in allowed.items():
        if body.get(key) in choices:
            s[key] = body[key]
    minutes = body.get("cloud_auto_minutes")
    if minutes in CLOUD_AUTO_MINUTES:
        s["cloud_auto_until"] = int(time.time()) + minutes * 60 if minutes else 0
    for key in SWITCHES:
        if key in body:
            s[key] = bool(body[key])
    if body.get("stt_model") in stt.CHOICES and (body["stt_model"] == "turbo" or stt.large_available()):
        s["stt_model"] = body["stt_model"]
        stt.stop_voice_worker()      # the next dictation loads the chosen model
    if "tts_speed" in body:
        try:
            s["tts_speed"] = max(0.6, min(1.6, float(body["tts_speed"])))
        except (TypeError, ValueError):
            pass
    for key in persona.ADD_KEYS.values():     # additions to her attitude: the fixed checks can't be talked away
        problem = noxrules.locked_problem(body[key]) if isinstance(body.get(key), str) else ""
        if problem:
            raise Refused(400, problem.replace("That can't be a rule", "That can't be part of her attitude")
                          .replace("; rules can change how she words or chooses changes, not skip the card", ""))
    if body.get("persona_reset"):      # back to the built-in attitude: every addition cleared (name, address and notes stay)
        for key in persona.ADD_KEYS.values():
            s[key] = ""
        s["persona_style"] = ""
    for key, limit in persona.LIMITS.items():
        if key in body and isinstance(body[key], str):
            s[key] = body[key].strip()[:limit]
    files.save_settings(s)
    return s


# ---------- backup ----------

@router.get("/backup/status")
def backup_status():
    return server.backup_status()


@router.post("/backup/run")
def backup_now():
    return {"started": server.backup_now(), **server.backup_status()}


# ---------- scheduled jobs ----------

@router.get("/jobs")
def scheduled_jobs():
    archived = set(topics_admin._meta(server)["archived"])
    return {"jobs": jobs.listing(server), "topics": [t["name"] for t in server.load_topics() if t["name"] not in archived],
            "models": [{"id": m["id"], "label": m["label"]} for m in server.MODELS]}


@router.post("/job")
def save_job(body: Body):
    """Creates or changes a scheduled job."""
    try:
        saved = jobs.upsert(server, body["job"])
    except ValueError as e:
        raise Refused(400, str(e))
    return {"job": saved, "jobs": jobs.listing(server)}


@router.post("/job/delete")
def delete_job(body: Body):
    jobs.delete(server, body["id"])
    return {"jobs": jobs.listing(server)}


@router.post("/job/run")
def run_job(body: Body):
    """Runs it now, in the background (the job list shows when it is finished)."""
    jid = clean_id(body.get("id", ""))
    if not any(j["id"] == jid for j in jobs.load(server)):
        raise Refused(404, "No such job.")
    if jid in jobs.RUNNING:
        raise Refused(409, "This job is already running.")
    threading.Thread(target=workspace.carry(jobs.run), args=(server, jid, "manual"), daemon=True).start()
    return {"ok": True}
