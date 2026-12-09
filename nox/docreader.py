"""AWA: reading PDFs and pictures (on this laptop; nothing is sent anywhere).

* Normal PDFs: the text is taken straight from the pages.
* Scanned PDFs and photos: text recognition (OCR) is used, and ONLY on the pages that need it and that you asked for.
* Long PDFs: you choose a page range ("1-40"); pages are read in batches and reading stops once the length limit is reached, so a 300-page
  PDF is never read or OCR'd end to end by accident. Each page's text is remembered (by the file's contents), so asking again is instant.
Reading is done by pdf_worker.py in a separate process.
"""
import hashlib, json, os, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the project folder (nox/ lives inside it)
LIB = HERE / "pdf" / "lib2"
PDF_EXT = {".pdf"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
BATCH = 8                    # pages read per worker call
MAX_OCR_PAGES = 60           # scanned pages read in one request (about 1 to 3 seconds each on the processor)
CACHE_VERSION = 1


def available():
    return LIB.exists() and (LIB / "rapidocr_onnxruntime").exists() and (LIB / "fitz").exists()


def is_pdf(path):
    return Path(path).suffix.lower() in PDF_EXT


def is_image(path):
    return Path(path).suffix.lower() in IMG_EXT


def _run(args, timeout=900, on_line=None):
    if not available():
        raise RuntimeError("PDF and picture reading isn't installed on the laptop yet.")
    p = subprocess.Popen([sys.executable, str(HERE / "nox" / "pdf_worker.py")] + [str(x) for x in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    lines = []
    t0 = time.time()
    try:
        for line in p.stdout:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if "error" in o:
                raise ValueError(o["error"])
            lines.append(o)
            if on_line:
                on_line(o)
            if time.time() - t0 > timeout:
                raise RuntimeError("Reading took too long and was stopped.")
        p.wait(timeout=30)
    finally:
        if p.poll() is None:
            p.kill()
    if p.returncode not in (0, None) and not lines:
        raise RuntimeError("The reader failed: " + (p.stderr.read() or "")[-200:])
    return lines


def info(path):
    """Quick facts about a file without reading it all: pages, and which pages are scans."""
    if is_image(path):
        return {"kind": "image"}
    o = _run(["info", path], timeout=300)[0]
    return o


def render(pdf, outdir, max_pages=8, dpi=100):
    """Pictures of the first pages of a PDF (p1.png...) in outdir. Returns {pages, files}."""
    return _run(["render", pdf, outdir, max_pages, dpi], timeout=300)[0]


def thumbnail(path, out):
    """A smaller, upright JPEG of a picture (what the vision model is sent). Returns its size."""
    return _run(["thumb", path, out], timeout=120)[0]


def parse_pages(spec, total):
    """'1-40', '5', '10-', '-20' -> (first, last), 1-based and clamped. Empty means everything."""
    spec = (spec or "").strip()
    if not spec:
        return 1, total
    m = re.fullmatch(r"(\d*)\s*[-–]\s*(\d*)", spec) or re.fullmatch(r"(\d+)()", spec)
    if not m or not (m.group(1) or m.group(2)):
        raise ValueError("Pages should look like 1-40, 5 or 10-.")
    a = int(m.group(1)) if m.group(1) else 1
    b = int(m.group(2)) if m.group(2) else (total if "-" in spec or "–" in spec else a)
    if a > b:
        raise ValueError("The first page is after the last page.")
    if a > total:
        raise ValueError("This PDF has only %d page%s." % (total, "" if total == 1 else "s"))
    return max(1, a), min(total, b)


def _cache_path(data_dir, digest):
    d = Path(data_dir) / "cache" / "docs"
    d.mkdir(parents=True, exist_ok=True)
    return d / (digest + ".json")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _load(cp):
    try:
        c = json.loads(cp.read_text(encoding="utf-8"))
        return c if c.get("v") == CACHE_VERSION else {"v": CACHE_VERSION, "pages": {}}
    except (OSError, ValueError):
        return {"v": CACHE_VERSION, "pages": {}}


def read(path, pages="", data_dir=None, max_chars=60000, max_ocr=MAX_OCR_PAGES):
    """Returns {"text", "note", "kind", "total", "first", "last", "ocr_pages", "cut"}."""
    path = Path(path)
    digest = _sha(path)
    cp = _cache_path(data_dir or HERE, digest)
    cache = _load(cp)
    if is_image(path):
        hit = cache["pages"].get("image")
        if hit is None:
            o = _run(["image", path], timeout=300)[0]
            hit = {"t": o["text"], "o": True}
            cache["pages"]["image"] = hit
            cp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        text = hit["t"].strip()
        if not text:
            raise ValueError("No text was found in this picture. (Pictures without writing can't be read this way.)")
        return {"text": text[:max_chars], "kind": "image", "total": 1, "first": 1, "last": 1, "ocr_pages": 1, "cut": len(text) > max_chars,
                "note": "The text was read from the picture with text recognition, so it may contain mistakes."}
    total = _run(["info", path], timeout=300)[0]["pages"]
    first, last = parse_pages(pages, total)
    got, text, ocr_used, cut, stop = first - 1, "", 0, False, None
    n = first
    while n <= last:
        need = [i for i in range(n, min(last, n + BATCH - 1) + 1) if str(i) not in cache["pages"]]
        if need:
            budget = max_ocr - ocr_used
            lo, hi = need[0], need[-1]
            new_ocr = 0

            def keep(o):
                nonlocal new_ocr
                if "page" in o:
                    cache["pages"][str(o["page"])] = {"t": o["text"], "o": o["ocr"]}
                    new_ocr += 1 if o["ocr"] else 0
            _run(["read", path, lo, hi], timeout=900, on_line=keep)
            cp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        for i in range(n, min(last, n + BATCH - 1) + 1):
            pg = cache["pages"].get(str(i))
            if pg is None:
                continue
            piece = "[Page %d]\n%s\n\n" % (i, pg["t"].strip() or "(no text found on this page)")
            if len(text) + len(piece) > max_chars:
                cut, stop = True, i
                break
            text += piece
            got = i
            ocr_used += 1 if pg["o"] else 0
        if cut:
            break
        if ocr_used >= max_ocr and n + BATCH <= last:
            stop = n + BATCH
            cut = True
            break
        n += BATCH
    notes = []
    last_read = got
    if last_read < first:
        raise ValueError("Nothing could be read from the pages you chose.")
    if last_read < last or (pages and (first, last) != (1, total)):
        notes.append("Read pages %d–%d of %d." % (first, last_read, total))
    if cut:
        why = "the length limit" if ocr_used < max_ocr else "the limit of %d scanned pages at a time" % max_ocr
        notes.append("Reading stopped at %s: choose another page range (for example %d-%d) to read more." % (why, last_read + 1, min(total, last_read + 40)))
    if ocr_used:
        notes.append("%d scanned page%s read with text recognition, which can contain mistakes." % (ocr_used, "" if ocr_used == 1 else "s"))
    return {"text": text.strip(), "kind": "pdf", "total": total, "first": first, "last": last_read, "ocr_pages": ocr_used, "cut": cut, "note": " ".join(notes)}
