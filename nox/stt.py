"""AWA: local speech-to-text (Whisper large-v3-turbo through faster-whisper). Nothing leaves the laptop.

faster-whisper already lives in Hermes's Python environment, so the transcription runs in a small worker program (stt_worker.py)
started with that interpreter. Two ways to use it:
  * transcribe_file(...): one-shot worker per job (meetings: long, runs in the background, may use the GPU)
  * voice_transcribe(...): a long-lived worker that keeps the model loaded for short voice messages, and exits after 10 idle minutes
"""
import json, os, subprocess, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
MODELS_DIR = HERE / "models"
CHOICES = {"turbo": "whisper-turbo", "large-v3": "whisper-large-v3"}    # Settings: fast model, or the larger, more accurate one (better for Tagalog)
_ENV_MODEL = os.environ.get("AWA_STT_MODEL")


def model_dir():
    """The speech model folder chosen in Settings (falls back to the fast one if the large one is not there)."""
    if _ENV_MODEL:
        return Path(_ENV_MODEL)
    try:
        from . import files
        pick = files.load_settings().get("stt_model", "turbo")
    except Exception:
        pick = "turbo"
    d = MODELS_DIR / CHOICES.get(pick, "whisper-turbo")
    return d if (d / "model.bin").exists() else MODELS_DIR / "whisper-turbo"


def large_available():
    return (MODELS_DIR / CHOICES["large-v3"] / "model.bin").exists()
VENV_FILE = HERE / ".stt-python-venv"
IDLE_SECONDS = 600
IDLE_GPU = 120


def python_bin():
    try:
        p = Path(VENV_FILE.read_text().strip()) / "bin" / "python"
        return str(p) if p.exists() else None
    except OSError:
        return None


def available():
    return bool(python_bin()) and (model_dir() / "model.bin").exists()


def status():
    return {"available": available(), "model": model_dir().name, "has_python": bool(python_bin()), "has_model": (model_dir() / "model.bin").exists(), "large_available": large_available()}


def resolve_language(setting):
    """The language setting -> (language to force, languages automatic detection may choose from).
    ""  = detect, but only between English and Tagalog (so Tagalog is not mistaken for Indonesian);  "any" = detect among all languages;  "en"/"tl" = fixed."""
    s = (setting or "").strip().lower()
    if s == "any":
        return "", []
    if s == "":
        return "", ["en", "tl"]
    return s, []


def _compute(device):
    return "int8_float16" if device == "cuda" else "int8"


def _env():
    """The GPU needs NVIDIA's cuBLAS/cuDNN libraries, kept in ~/awa/cuda-libs (separate from Hermes's environment)."""
    env = dict(os.environ)
    paths = [str(p) for p in sorted((HERE / "cuda-libs" / "nvidia").glob("*/lib"))] if (HERE / "cuda-libs").exists() else []
    if paths:
        env["LD_LIBRARY_PATH"] = ":".join(paths + [env["LD_LIBRARY_PATH"]] if env.get("LD_LIBRARY_PATH") else paths)
    return env


class Worker:
    def __init__(self, device="cpu", threads=8):
        self.device = device
        self.proc = subprocess.Popen([python_bin(), str(HERE / "nox" / "stt_worker.py"), str(model_dir()), device, _compute(device), str(threads)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1, env=_env())
        first = self._read()
        if not first or first.get("type") != "ready":
            self.close()
            raise RuntimeError((first or {}).get("error") or "The speech model could not start.")
        self.load_s = first.get("load_s")

    def _read(self):
        line = self.proc.stdout.readline()
        if not line:
            return None
        try:
            return json.loads(line)
        except ValueError:
            return {"type": "noise"}

    def transcribe(self, path, language="", on_info=None, on_segment=None, start=0, prompt="", words=False):
        """Returns {text, segments, duration, language}. on_info / on_segment are called as results stream in."""
        lang, langs = resolve_language(language)
        self.proc.stdin.write(json.dumps({"cmd": "transcribe", "path": str(path), "language": lang, "languages": langs, "start": start, "prompt": prompt, "words": words}) + "\n")
        self.proc.stdin.flush()
        info, segments = {}, []
        while True:
            m = self._read()
            if m is None:
                raise RuntimeError("The speech worker stopped unexpectedly.")
            t = m.get("type")
            if t == "info":
                info = m
                if on_info:
                    on_info(m)
            elif t == "segment":
                segments.append(m)
                if on_segment:
                    on_segment(m, info)
            elif t == "error":
                raise RuntimeError(m.get("error") or "Transcription failed.")
            elif t == "done":
                break
        return {"text": " ".join(s["text"] for s in segments).strip(), "segments": segments,
                "duration": info.get("duration", 0), "language": info.get("language", "")}

    def close(self):
        try:
            if self.proc.poll() is None:
                self.proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


def transcribe_file(path, language="", device="cpu", on_info=None, on_segment=None, start=0, prompt="", words=False):
    """One-shot: starts a worker, transcribes, shuts it down. Falls back to the CPU if the GPU can't hold the model."""
    if not available():
        raise RuntimeError("Speech-to-text isn't set up yet (the Whisper model is missing).")
    try:
        w = Worker(device)
    except RuntimeError:
        if device == "cpu":
            raise
        w = Worker("cpu")
    try:
        try:
            return w.transcribe(path, language, on_info, on_segment, start, prompt, words)
        except RuntimeError:
            if device == "cpu":
                raise
            w.close()
            w = Worker("cpu")          # GPU libraries missing or out of memory: redo it on the CPU
            return w.transcribe(path, language, on_info, on_segment, start, prompt, words)
    finally:
        w.close()


# ---- the long-lived worker for voice messages ----
_voice = {"w": None, "last": 0.0, "lock": threading.Lock(), "timer": None}


def _reap():
    with _voice["lock"]:
        w = _voice["w"]
        if w and time.time() - _voice["last"] >= (IDLE_GPU if w.device == "cuda" else IDLE_SECONDS):
            _voice["w"].close()
            _voice["w"] = None


def voice_transcribe(path, language="", device="cpu"):
    """Short voice messages. On the graphics card a message takes about a second; it is released after 2 idle minutes so the chat model
    gets its memory back. Falls back to the processor if the card can't be used."""
    if not available():
        raise RuntimeError("Speech-to-text isn't set up yet (the Whisper model is missing).")
    with _voice["lock"]:
        w = _voice["w"]
        if w is None or w.proc.poll() is not None or (device == "cuda" and w.device != "cuda"):
            if w is not None:
                w.close()
            try:
                w = Worker(device)
            except RuntimeError:
                w = Worker("cpu")
            _voice["w"] = w
        try:
            try:
                out = w.transcribe(path, language)
            except RuntimeError:
                if w.device == "cpu":
                    raise
                w.close()
                w = _voice["w"] = Worker("cpu")   # the card ran out of memory or its libraries are missing: use the processor
                out = w.transcribe(path, language)
        except RuntimeError:
            _voice["w"] = None
            raise
        _voice["last"] = time.time()
        idle = IDLE_GPU if w.device == "cuda" else IDLE_SECONDS
    t = threading.Timer(idle + 5, _reap)
    t.daemon = True
    t.start()
    return out


def stop_voice_worker():
    with _voice["lock"]:
        if _voice["w"]:
            _voice["w"].close()
            _voice["w"] = None


def remux(path):
    """Make a phone recording seekable (adds its length and an index; the sound is not re-encoded). Best effort: keeps the original if anything fails."""
    path = Path(path)
    if not python_bin() or not path.exists():
        return False
    tmp = path.with_name("seekable" + path.suffix)
    try:
        r = subprocess.run([python_bin(), str(HERE / "nox" / "audio_remux.py"), str(path), str(tmp)], capture_output=True, timeout=300, env=_env())
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0.5 * path.stat().st_size:
            os.replace(tmp, path)
            return True
    except Exception:
        pass
    tmp.unlink(missing_ok=True)
    return False
