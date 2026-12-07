"""Tests for how the app talks to the local model (Ollama): the request it sends and the memory-window sizing. Uses a stand-in server.
Run: python3 test_model.py"""
import json, os, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-modeltest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import server   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception):
    try: fn(); return False
    except exc: return True

seen, mode = [], {"v": "ok"}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append({"path": self.path, **body})
        if mode["v"] == "500":
            self.send_response(500); self.end_headers(); self.wfile.write(b"boom"); return
        out = json.dumps({"message": {"role": "assistant", "content": "HELLO"}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
server.OLLAMA_URL = "http://127.0.0.1:%d" % srv.server_address[1]

m = lambda n: [{"role": "user", "content": "x" * n}]
check("a short prompt uses the small, fast window", server.ctx_for(m(500)) == 16384)
check("a prompt of about 12k tokens still fits the small window", server.ctx_for(m(36000)) == 16384)
check("a longer prompt gets the next window up", server.ctx_for(m(48000)) == 24576)
check("a prompt up to the 60,000-character document limit is accepted", server.ctx_for(m(60000 + 9000)) <= 32768)
check("a prompt that cannot fit says so instead of being silently cut", raises(lambda: server.ctx_for(m(120000)), RuntimeError))
check("a document at the file limit plus history and question fits", server.ctx_for([{"role": "system", "content": "s" * 400}, {"role": "user", "content": "d" * 60000 + "q" * 300}] + [{"role": "assistant", "content": "h" * 1500}] * 6) <= 32768)

r = server.call_ollama([{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}], "qwen3-4b-instruct")
q = seen[-1]
check("it calls Ollama's own chat endpoint and returns the reply text", r == "HELLO" and q["path"] == "/api/chat")
check("it asks for the small window explicitly (so the model stays on the graphics card)", q["options"]["num_ctx"] == 16384)
check("no streaming, the right local model name, the messages untouched", q["stream"] is False and q["model"] == "qwen3:4b-instruct" and q["messages"][1]["content"] == "hi")
check("a low temperature for documents and reports", q["options"]["temperature"] == 0.2)
server.call_ollama([{"role": "user", "content": "hi"}], "ministral-8b", 0.5)
check("the other model and a chat temperature are passed through", seen[-1]["model"].startswith("ministral") and seen[-1]["options"]["temperature"] == 0.5)
server.call_ollama(m(50000), "qwen3-4b-instruct")
check("a big prompt asks for a bigger window", seen[-1]["options"]["num_ctx"] == 24576)
check("an unknown model name falls back to the default model", (server.call_ollama(m(10), "nonsense"), seen[-1]["model"])[1] == "qwen3:4b-instruct")
mode["v"] = "500"
try: server.call_ollama(m(10), "qwen3-4b-instruct"); msg = ""
except RuntimeError as e: msg = str(e)
check("a server error becomes a plain message", "Model error 500" in msg)
srv.shutdown()
server.OLLAMA_URL = "http://127.0.0.1:1"
try: server.call_ollama(m(10), "qwen3-4b-instruct"); msg = ""
except RuntimeError as e: msg = str(e)
check("Ollama not running becomes a plain message", "isn't answering" in msg)

# the chat path no longer needs Hermes
server.call_ollama = lambda msgs, model, temperature=0.2: "DIRECT-REPLY"
server.ensure_hermes = lambda: (_ for _ in ()).throw(AssertionError("Hermes must not be used"))
server.save_topics([{"name": "T", "label": "local-only", "features": [], "tasks": [server.clean_task({"title": "Do the thing", "status": "todo"})]}])
check("main chat answers without starting Hermes", server.ask_hermes("T", "hello", "qwen3-4b-instruct", None) == "DIRECT-REPLY")
check("and the reply is saved in the chat", [x["content"] for x in server.load_chat("T")] == ["hello", "DIRECT-REPLY"])

import shutil
shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
