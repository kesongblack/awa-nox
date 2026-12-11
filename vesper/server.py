"""Vesper (Story Chat): a small private chat page for local Ollama models. Runs separately from Nox.
The PIN and the stories live in ~/storychat, outside this repo, which Nox never reads or backs up. Nothing is logged."""
import hashlib, hmac, json, os, re, secrets, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
HOME_DIR = os.path.expanduser("~/storychat")                        # private files, never in git
PORT = int(os.environ.get("STORY_PORT", "8798"))
PIN_FILE = os.environ.get("STORY_PIN_FILE", os.path.join(HOME_DIR, "pin.json"))
OLLAMA = "http://127.0.0.1:11434/api/chat"
KOKORO = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880")     # the read-aloud voice on this laptop
AWA = os.environ.get("STORY_AWA", os.path.expanduser("~/awa"))     # voice typing borrows Nox's speech model
STATIC = {"/icon.svg": "image/svg+xml", "/icon-192.png": "image/png", "/icon-512.png": "image/png",
          "/manifest.webmanifest": "application/manifest+json"}
STORIES = os.environ.get("STORY_DATA", os.path.join(HOME_DIR, "data", "stories"))
os.makedirs(STORIES, mode=0o700, exist_ok=True)

# id -> (label, model name, extra request fields)
MODELS = {
    "stheno": ("Stheno 8B (roleplay)", "hf.co/bartowski/L3-8B-Stheno-v3.2-GGUF:Q4_K_M", {}),
    "anubis": ("Anubis Mini 8B (roleplay)", "hf.co/bartowski/TheDrummer_Anubis-Mini-8B-v1-GGUF:Q4_K_M", {}),
    "ministral": ("Ministral 8B (Nox's)", "ministral-3:8b-instruct-2512-q4_K_M", {}),
}
TURNS = (" Write only your own characters and the narration: never write the user's lines or decide what their "
         "character does. Then stop and wait for the user.")
# id -> (instruction, stop at the first sentence end after this many characters, hard token limit)
LENGTHS = {
    "short": ("Keep each reply to 2-4 sentences." + TURNS, 300, 220),
    "medium": ("Keep each reply to one or two short paragraphs." + TURNS, 800, 450),
    "long": ("", None, 900),
}
SENTENCE_END = re.compile(r"""[.!?\u2026]["'\u201d\u2019*)]*(?=\s)""")
SYSTEM = ("You are a creative fiction co-writer. Keep every fact in the story bible consistent, "
          "stay in the story, and let the user steer.")

SESSIONS = {}          # token -> expiry
LOCK = threading.Lock()
FAILS = {"n": 0, "until": 0.0}


def pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def load_pin():
    try:
        with open(PIN_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def story_path(sid):
    if not re.fullmatch(r"[0-9a-f]{16}", sid):
        raise ValueError("bad story id")
    return os.path.join(STORIES, sid + ".json")


def clean_codex(entries):
    return [{"name": str(e.get("name", ""))[:80], "keys": str(e.get("keys", ""))[:300],
             "text": str(e.get("text", ""))[:3000], "always": bool(e.get("always"))} for e in list(entries)[:200]]


def codex_for(entries, messages, limit=5000):
    """The entries that matter right now: those marked 'always', then those whose name or another word for it
    appears in the last few messages (the newest mention first)."""
    recent = [m["content"] for m in messages[-6:]][::-1]
    found = []
    for i, e in enumerate(entries):
        if not e["text"].strip():
            continue
        if e["always"]:
            found.append((-1, i, e))
            continue
        words = [w.strip() for w in [e["name"], *e["keys"].split(",")] if w.strip()]
        if not words:
            continue
        pattern = re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(map(re.escape, words)), re.I)
        age = next((n for n, text in enumerate(recent) if pattern.search(text)), None)
        if age is not None:
            found.append((age, i, e))
    out, size = [], 0
    for _, _, e in sorted(found, key=lambda f: f[:2]):
        block = (e["name"].strip() + ": " if e["name"].strip() else "") + e["text"].strip()
        if size + len(block) <= limit:
            out.append(block)
            size += len(block)
    return "\n\n".join(out)


def list_stories():
    out = []
    for name in os.listdir(STORIES):
        if name.endswith(".json"):
            try:
                with open(os.path.join(STORIES, name), encoding="utf-8") as f:
                    s = json.load(f)
                out.append({"id": s["id"], "title": s["title"], "updated": s["updated"]})
            except (OSError, ValueError, KeyError):
                pass
    return sorted(out, key=lambda s: s["updated"], reverse=True)


def save_story(body):
    sid = str(body.get("id") or secrets.token_hex(8))
    path = story_path(sid)
    messages = [{"role": m["role"], "content": str(m["content"])} for m in body["messages"]
                if m["role"] in ("user", "assistant")]
    bible = str(body.get("bible", ""))
    codex = clean_codex(body.get("codex", []))
    first = next((m["content"] for m in messages if m["role"] == "user"), bible)
    story = {"id": sid, "title": " ".join(first.split())[:40] or "Untitled story", "updated": time.time(),
             "bible": bible, "codex": codex, "messages": messages}
    with LOCK:
        with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(story, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    return {"id": sid, "title": story["title"]}


def trim(messages, limit=18000):
    """Keep the newest messages that fit in the model's memory; the story bible is sent separately."""
    kept, size = [], 0
    for m in reversed(messages):
        size += len(m["content"])
        if kept and size > limit:
            break
        kept.append(m)
    return kept[::-1]


def voices():
    try:
        with urllib.request.urlopen(KOKORO + "/v1/audio/voices", timeout=5) as r:
            found = json.load(r).get("voices", [])
    except (OSError, ValueError):
        return []
    return [v["id"] if isinstance(v, dict) else v for v in found]


def speech(text, voice, speed):
    have = voices()
    voice = voice if voice in have else "af_heart"
    speed = max(0.6, min(1.6, float(speed or 1)))
    req = urllib.request.Request(KOKORO + "/v1/audio/speech", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"model": "kokoro", "input": text[:1500], "voice": voice,
                                                  "response_format": "mp3", "speed": speed}).encode())
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.read()


def transcribe(audio, ctype):
    """A short voice message becomes text. The recording is deleted straight away."""
    os.environ.setdefault("AWA_STT_MODEL", os.path.join(AWA, "models", "whisper-turbo"))
    if AWA not in sys.path:
        sys.path.append(AWA)
    sys.dont_write_bytecode = True
    from nox import stt
    ext = ".mp4" if "mp4" in ctype else ".ogg" if "ogg" in ctype else ".wav" if "wav" in ctype else ".webm"
    fd, path = tempfile.mkstemp(suffix=ext)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(audio)
        return stt.voice_transcribe(path)["text"].strip()
    finally:
        os.remove(path)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", cookie=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(data)

    def authed(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "story" and SESSIONS.get(v, 0) > time.time():
                return True
        return False

    def do_GET(self):
        if self.path == "/":
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if self.path in STATIC:
            try:
                with open(os.path.join(HERE, self.path[1:]), "rb") as f:
                    return self.send(200, f.read(), STATIC[self.path])
            except OSError:
                return self.send(404, {"error": "not found"})
        if self.path == "/api/status":
            ok = self.authed()
            return self.send(200, {"has_pin": load_pin() is not None, "authed": ok,
                                   "models": [[k, v[0]] for k, v in MODELS.items()] if ok else []})
        if self.path == "/api/voices":
            if not self.authed():
                return self.send(401, {"error": "locked"})
            return self.send(200, {"voices": voices()})
        if self.path.startswith("/api/stor"):
            if not self.authed():
                return self.send(401, {"error": "locked"})
            if self.path == "/api/stories":
                return self.send(200, {"stories": list_stories()})
            if self.path.startswith("/api/story/"):
                try:
                    with open(story_path(self.path.rsplit("/", 1)[1]), "rb") as f:
                        return self.send(200, f.read())
                except (OSError, ValueError):
                    return self.send(404, {"error": "not found"})
        self.send(404, {"error": "not found"})

    def hear(self):
        if not self.authed():
            return self.send(401, {"error": "locked"})
        n = int(self.headers.get("Content-Length", 0))
        ctype = self.headers.get("Content-Type", "")
        if not ctype.startswith("audio/"):
            return self.send(415, {"error": "audio only"})
        if not 0 < n <= 10_000_000:
            return self.send(413, {"error": "That recording is too long."})
        try:
            return self.send(200, {"text": transcribe(self.rfile.read(n), ctype)})
        except Exception:
            return self.send(502, {"error": "Couldn't turn that into text. Try again."})

    def do_POST(self):
        if self.path == "/api/transcribe":
            return self.hear()
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.send(415, {"error": "json only"})
        n = int(self.headers.get("Content-Length", 0))
        if n > 2_000_000:
            return self.send(413, {"error": "That is too long."})
        try:
            body = json.loads(self.rfile.read(n))
            if self.path == "/api/unlock":
                return self.unlock(str(body.get("pin", "")))
            if self.path == "/api/chat":
                if not self.authed():
                    return self.send(401, {"error": "locked"})
                return self.chat(body)
            if self.path == "/api/tts":
                if not self.authed():
                    return self.send(401, {"error": "locked"})
                try:
                    return self.send(200, speech(str(body["text"]), body.get("voice"), body.get("speed")), "audio/mpeg")
                except OSError:
                    return self.send(502, {"error": "The read-aloud voice didn't answer."})
            if self.path in ("/api/story/save", "/api/story/delete"):
                if not self.authed():
                    return self.send(401, {"error": "locked"})
                if self.path == "/api/story/save":
                    return self.send(200, save_story(body))
                try:
                    os.remove(story_path(str(body["id"])))
                except FileNotFoundError:
                    pass
                return self.send(200, {"ok": True})
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send(400, {"error": "bad request"})
        self.send(404, {"error": "not found"})

    def unlock(self, pin):
        with LOCK:
            if time.time() < FAILS["until"]:
                return self.send(429, {"error": "Too many tries. Wait a minute."})
            saved = load_pin()
            if saved is None:
                if len(pin) < 4:
                    return self.send(400, {"error": "Use at least 4 characters."})
                salt = secrets.token_hex(16)
                with open(os.open(PIN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                    json.dump({"salt": salt, "hash": pin_hash(pin, salt)}, f)
            elif not hmac.compare_digest(pin_hash(pin, saved["salt"]), saved["hash"]):
                FAILS["n"] += 1
                if FAILS["n"] >= 5:
                    FAILS.update(n=0, until=time.time() + 60)
                return self.send(403, {"error": "Wrong PIN."})
            FAILS["n"] = 0
            token = secrets.token_urlsafe(32)
            SESSIONS[token] = time.time() + 12 * 3600
        self.send(200, {"ok": True}, cookie=f"story={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200")

    def chat(self, body):
        label, model, extra = MODELS[body["model"]]
        history = [{"role": m["role"], "content": str(m["content"])} for m in body["messages"]
                   if m["role"] in ("user", "assistant")]
        bible = str(body.get("bible", "")).strip()[:8000]
        rule, soft, hard = LENGTHS.get(str(body.get("length")), LENGTHS["medium"])
        codex = codex_for(clean_codex(body.get("codex", [])), history)
        system = (SYSTEM + ("\n\nSTORY BIBLE:\n" + bible if bible else "")
                  + ("\n\nCODEX (facts about things in the current scene):\n" + codex if codex else "")
                  + ("\n\n" + rule if rule else ""))
        req = {"model": model, "stream": True, "keep_alive": "5m",
               "messages": [{"role": "system", "content": system}] + trim(history, 18000 - len(codex)),
               "options": {"num_ctx": 8192, "num_predict": hard, "temperature": 0.9,
                           "min_p": 0.05, "repeat_penalty": 1.08}, **extra}
        try:
            up = urllib.request.urlopen(urllib.request.Request(
                OLLAMA, json.dumps(req).encode(), {"Content-Type": "application/json"}), timeout=600)
        except OSError:
            return self.send(502, {"error": "The model did not start. Try again in a moment."})
        with up:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                text, sent = "", 0
                for line in up:
                    piece = json.loads(line).get("message", {}).get("content", "")
                    if not piece:
                        continue
                    text += piece
                    end = SENTENCE_END.search(text, soft) if soft else None
                    self.wfile.write(text[sent:end.end() if end else None].encode())
                    self.wfile.flush()
                    sent = len(text)
                    if end:
                        break  # long enough: closing `up` stops the model
            except OSError:
                pass  # the reader pressed Stop or closed the page; closing `up` stops the model


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
