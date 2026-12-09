"""Tests for reading PDFs and pictures (PyMuPDF + RapidOCR, all local). Needs ~/awa/pdf/lib2. Run: python3 test_docread.py"""
import json, os, shutil, sys, tempfile, threading, time, urllib.request, warnings
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
work = Path(tempfile.mkdtemp(prefix="awa-docreadtest-", dir=str(Path.home())))
os.environ["AWA_DATA"] = str(work / "data")
from nox import docreader, files, server   # noqa: E402

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)
def raises(fn, exc=Exception, text=None):
    try: fn(); return False
    except exc as e: return text is None or text.lower() in str(e).lower()

if not docreader.available():
    print("SKIP: PDF reading is not installed (~/awa/pdf/lib2 is missing)"); sys.exit(0)

sys.path.insert(0, str(docreader.LIB))
import pymupdf                                   # noqa: E402
from PIL import Image, ImageDraw, ImageFont     # noqa: E402

FONT = ImageFont.load_default(size=44)
def text_image(lines, size=(1400, 500)):
    im = Image.new("RGB", size, "white"); d = ImageDraw.Draw(im)
    for i, l in enumerate(lines): d.text((40, 40 + i * 90), l, fill="black", font=FONT)
    return im
def png_bytes(im):
    import io; b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()
def make_pdf(path, pages, scanned=(), password=None):
    doc = pymupdf.open()
    for i in range(1, pages + 1):
        pg = doc.new_page()
        if i in scanned:
            pg.insert_image(pg.rect, stream=png_bytes(text_image(["Scanned page %d" % i, "Invoice number 4471 total 920 euros"], (1200, 800))))
        else:
            pg.insert_text((72, 100), "Page %d of the quarterly report. Revenue grew by twelve percent." % i, fontsize=12)
            pg.insert_text((72, 130), "Compliance audit finding number %d is closed." % i, fontsize=12)
    if password:
        doc.save(str(path), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password)
    else:
        doc.save(str(path))
    doc.close()

D = work / "files"; D.mkdir()
files.init(work / "data")
files.add_folder(str(D))
files.set_upload_dir(str(work / "uploads"), move=False)      # uploads go to a temporary folder, never to the real upload folder

# ---- text PDF
make_pdf(D / "report.pdf", 5)
i = docreader.info(D / "report.pdf")
check("info: page count and no scanned pages", i["pages"] == 5 and i["scanned"] == [])
r = docreader.read(D / "report.pdf", "", work / "data")
check("a text PDF is read page by page with page markers", r["total"] == 5 and "[Page 1]" in r["text"] and "[Page 5]" in r["text"] and "Revenue grew by twelve percent" in r["text"])
check("no OCR is used on a normal PDF, and no caveat is added", r["ocr_pages"] == 0 and r["note"] == "")
r = docreader.read(D / "report.pdf", "2-3", work / "data")
check("a page range reads only those pages", "[Page 2]" in r["text"] and "[Page 3]" in r["text"] and "[Page 1]" not in r["text"] and "[Page 4]" not in r["text"])
check("and says which pages were read", "Read pages 2–3 of 5" in r["note"])
check("'4-' reads to the end and '5' a single page", "[Page 5]" in docreader.read(D / "report.pdf", "4-", work / "data")["text"] and docreader.read(D / "report.pdf", "5", work / "data")["text"].startswith("[Page 5]"))
check("page specs: whole, ranges, open ends", docreader.parse_pages("", 9) == (1, 9) and docreader.parse_pages("3-", 9) == (3, 9) and docreader.parse_pages("-4", 9) == (1, 4) and docreader.parse_pages("2-99", 9) == (2, 9) and docreader.parse_pages("7", 9) == (7, 7))
check("bad page specs are refused plainly", raises(lambda: docreader.parse_pages("abc", 9), ValueError, "pages should") and raises(lambda: docreader.parse_pages("5-2", 9), ValueError, "after") and raises(lambda: docreader.parse_pages("20-30", 9), ValueError, "only 9"))

# ---- scanned and mixed PDFs: OCR only where needed
make_pdf(D / "scan.pdf", 2, scanned=(1, 2))
check("info finds the scanned pages", docreader.info(D / "scan.pdf")["scanned"] == [1, 2])
r = docreader.read(D / "scan.pdf", "", work / "data")
check("scanned pages are read with OCR", "Invoice number 4471" in r["text"] and "920" in r["text"] and r["ocr_pages"] == 2)
check("the answer carries a caution that OCR can contain mistakes", "text recognition" in r["note"] and "mistakes" in r["note"])
make_pdf(D / "mixed.pdf", 4, scanned=(3,))
r = docreader.read(D / "mixed.pdf", "", work / "data")
check("in a mixed PDF only the scanned page is OCR'd", r["ocr_pages"] == 1 and "Revenue grew" in r["text"] and "Invoice number 4471" in r["text"])
r = docreader.read(D / "mixed.pdf", "1-2", work / "data")
check("choosing only the text pages avoids OCR altogether", r["ocr_pages"] == 0)

# ---- remembering what was read
calls = []
real_run = docreader._run
docreader._run = lambda *a, **k: (calls.append(a[0][0]), real_run(*a, **k))[1]
r1 = docreader.read(D / "scan.pdf", "", work / "data")
check("a second read of the same file does not run the reader again", calls == [] or calls == ["info"])
docreader._run = real_run
check("the page text is remembered in the data folder (so backups carry it)", any((work / "data" / "cache" / "docs").glob("*.json")))
shutil.copy(D / "scan.pdf", D / "scan-copy.pdf")
calls.clear(); docreader._run = lambda *a, **k: (calls.append(a[0][0]), real_run(*a, **k))[1]
docreader.read(D / "scan-copy.pdf", "", work / "data")
docreader._run = real_run
check("the memory is by the file's contents, so a renamed copy reuses it", "read" not in calls)
(D / "scan-copy.pdf").unlink()

# ---- long PDFs are cut, not read to the end
make_pdf(D / "long.pdf", 150)
import re
calls.clear(); docreader._run = lambda *a, **k: (calls.append(a[0][0]), real_run(*a, **k))[1]
r = docreader.read(D / "long.pdf", "", work / "data", max_chars=6000)
docreader._run = real_run
check("a long PDF stops at the length limit and says how to read more", r["cut"] and r["last"] < 150 and "choose another page range" in r["note"] and f"{r['last'] + 1}-" in r["note"])
check("it did not read the whole document", calls.count("read") <= r["last"] // docreader.BATCH + 2 and len(r["text"]) <= 6000)
check("the pages it did read are complete (no page cut in half)", r["text"].rstrip().endswith("is closed."))
make_pdf(D / "bigscan.pdf", 14, scanned=tuple(range(1, 15)))
r = docreader.read(D / "bigscan.pdf", "", work / "data", max_ocr=8)
check("a long scanned PDF stops after the OCR page limit", r["cut"] and r["ocr_pages"] <= 8 + docreader.BATCH and "scanned pages at a time" in r["note"])
r = docreader.read(D / "bigscan.pdf", "9-10", work / "data", max_ocr=8)
check("the next range then reads the following pages", "[Page 9]" in r["text"] and "[Page 10]" in r["text"] and "Scanned page 9" in r["text"])

# ---- bad files
make_pdf(D / "locked.pdf", 1, password="secret")
check("a password-protected PDF is refused plainly", raises(lambda: docreader.read(D / "locked.pdf", "", work / "data"), ValueError, "password"))
(D / "broken.pdf").write_bytes(b"%PDF-1.4 this is not really a pdf at all")
check("a corrupt PDF gives a plain message", raises(lambda: docreader.read(D / "broken.pdf", "", work / "data"), (ValueError, RuntimeError)))

# ---- pictures
(D / "note.png").write_bytes(png_bytes(text_image(["Meeting at nine", "Room 204 bring the contract"])))
r = docreader.read(D / "note.png", "", work / "data")
check("text in a picture is read", "Meeting at nine" in r["text"] and "204" in r["text"] and r["kind"] == "image")
check("the picture's answer carries the OCR caution", "may contain mistakes" in r["note"])
im = text_image(["Rotated photo text here", "Second line of the note"]).rotate(90, expand=True)
exif = Image.Exif(); exif[274] = 6      # "rotate 90° to display": a phone photo
upright = text_image(["Rotated photo text here", "Second line of the note"]).rotate(-90, expand=True)
upright.save(D / "phone.jpg", "JPEG", exif=exif)
r = docreader.read(D / "phone.jpg", "", work / "data")
check("a phone photo stored sideways (EXIF) is turned upright before reading", "Rotated photo text" in r["text"] or "photo text" in r["text"])
big = text_image(["Large camera photo with writing", "Total due 1250"], (4000, 3000)); big.save(D / "big.jpg", "JPEG")
t0 = time.time(); r = docreader.read(D / "big.jpg", "", work / "data"); dt = time.time() - t0
check("a large camera photo is shrunk and read quickly", "writing" in r["text"] and dt < 25)
Image.new("RGB", (600, 300), "white").save(D / "blank.png")
check("a picture with no writing says so plainly", raises(lambda: docreader.read(D / "blank.png", "", work / "data"), ValueError, "no text"))
(D / "fake.png").write_bytes(b"not an image")
check("a file that only claims to be a picture is refused", raises(lambda: docreader.read(D / "fake.png", "", work / "data"), ValueError))

# ---- wiring: files.py
r = files.read_file(str(D / "report.pdf"), "1-2")
check("files.read_file handles PDFs and returns the reading note", r["kind"] == "pdf" and r["read_only"] and "Read pages 1–2 of 5" in r["note"] and "[Page 1]" in r["text"])
check("files.read_file handles pictures", files.read_file(str(D / "note.png"))["kind"] == "image")
check("PDFs and pictures cannot be proposed for change", raises(lambda: files.propose(str(D / "report.pdf"), "make it shorter", lambda m: "x"), ValueError, "not changed") and raises(lambda: files.propose(str(D / "note.png"), "x", lambda m: "x"), ValueError, "not changed"))
outside = work / "outside.pdf"; make_pdf(outside, 1)
check("a PDF outside the allowed folders is refused", raises(lambda: files.read_file(str(outside)), Exception))
check("the file picker lists PDFs and pictures", {"report.pdf", "note.png"} <= {f["name"] for f in files.list_dir(str(D))["files"]})
# uploads
png = png_bytes(text_image(["x"]))
ok1 = files.save_upload("Scan 1.PDF", (D / "report.pdf").read_bytes()); ok2 = files.save_upload("photo.png", png)
check("a real PDF and a real picture can be uploaded", Path(ok1["path"]).exists() and Path(ok2["path"]).exists())
check("a text file renamed .pdf is refused", raises(lambda: files.save_upload("x.pdf", b"hello"), ValueError, "real"))
check("a text file renamed .png/.jpg/.webp is refused", all(raises(lambda n=n: files.save_upload(n, b"hello world"), ValueError, "real") for n in ("a.png", "a.jpg", "a.webp")))
check("a real JPEG is accepted", files.save_upload("p.jpeg", (D / "phone.jpg").read_bytes())["name"] == "p.jpeg")
check("a program renamed .pdf is still refused by content", raises(lambda: files.save_upload("x.pdf", b"MZ\x90\x00" + b"\x00" * 100), ValueError))
check("other types are still refused", raises(lambda: files.save_upload("x.exe", b"MZ"), ValueError) and raises(lambda: files.save_upload("x.html", b"<b>"), ValueError))

# ---- the question path (the model is a stand-in)
seen = []
server.call_ollama = lambda msgs, model, temperature=0.2: (seen.append(msgs), "It grew by twelve percent.")[1]
server.save_topics([{"name": "Work", "label": "local-only", "features": [], "tasks": []}])
a = server.ask_file("Work", None, str(D / "report.pdf"), "How much did revenue grow?", "qwen3-4b-instruct", None, "2-3")
check("a question about a PDF page range reaches the model with only those pages", "[Page 2]" in seen[-1][-1]["content"] and "[Page 4]" not in seen[-1][-1]["content"])
check("the answer ends with what was read", a.startswith("It grew by twelve percent.") and "Read pages 2–3 of 5" in a)
a2 = server.ask_file("Work", None, str(D / "scan.pdf"), "What is the invoice number?", "qwen3-4b-instruct")
check("a scanned PDF's answer carries the OCR caution", "text recognition" in a2)
check("the chat records the question and the answer", any("It grew" in m["content"] for m in server.load_chat("Work")))
from http.server import ThreadingHTTPServer
from nox import web
srv = web.Server(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def get(p):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, p), timeout=120) as r: return json.load(r)
import urllib.parse
j = get("/api/pdf/info?path=" + urllib.parse.quote(str(D / "mixed.pdf")))
check("the app can ask how long a PDF is and which pages are scans", j["pages"] == 4 and j["scanned"] == [3] and j["available"] is True)
check("pictures and other files answer plainly", get("/api/pdf/info?path=" + urllib.parse.quote(str(D / "note.png")))["kind"] == "image" and get("/api/pdf/info?path=" + urllib.parse.quote(str(D / "report.pdf")))["kind"] == "pdf")
v = get("/api/file?path=" + urllib.parse.quote(str(D / "long.pdf")))
check("opening a long PDF in the app shows only its first pages (quick)", "[Page 3]" in v["text"] and "[Page 4]" not in v["text"])
srv.shutdown()

# ---- "look at the picture" with the local vision model (a stand-in Ollama records what it is sent)
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
got = []
class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        out = json.dumps({"message": {"role": "assistant", "content": "A white page with two lines of writing."}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
fake = HTTPServer(("127.0.0.1", 0), FakeOllama)
threading.Thread(target=fake.serve_forever, daemon=True).start()
server.OLLAMA_URL = "http://127.0.0.1:%d" % fake.server_address[1]
rep = server.ask_image("Work", None, str(D / "big.jpg"), "What is in this picture?")
q = got[-1]
check("the question and the picture go to the local vision model", q["model"].startswith("ministral") and q["messages"][-1]["content"] == "What is in this picture?" and len(q["messages"][-1]["images"]) == 1)
jpeg = base64.b64decode(q["messages"][-1]["images"][0])
tw, th = Image.open(__import__("io").BytesIO(jpeg)).size
check("the picture is sent as a smaller JPEG (a 4000-pixel photo is shrunk)", jpeg[:2] == b"\xff\xd8" and max(tw, th) <= 1344 and len(jpeg) < 400000)
check("the model is released after 30 seconds so the chat model gets the card back", q["keep_alive"] == "30s" and q["options"]["num_ctx"] == 8192)
check("the model is told to say only what it sees", "only what you can actually see" in q["messages"][0]["content"])
check("the answer carries a caution and is saved in the chat", rep.startswith("A white page") and "misread details" in rep and any("looked at by the local vision model" in m["content"] for m in server.load_chat("Work")))
check("no temporary picture is left behind", not list((work / "data").glob("awa-vision-*")))
check("only pictures can be looked at", raises(lambda: server.ask_image("Work", None, str(D / "report.pdf"), "x"), ValueError, "isn't a picture"))
check("a picture outside the allowed folders is refused", raises(lambda: server.ask_image("Work", None, str(work / "outside.png"), "x")))
check("a model without vision is refused", raises(lambda: server.call_ollama_vision("x", b"x", "qwen3-4b-instruct"), RuntimeError, "can't look"))
check("only the vision model is marked as able to see", [m["id"] for m in server.MODELS if m.get("vision")] == ["ministral-8b"])
fake.shutdown()

shutil.rmtree(work, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
