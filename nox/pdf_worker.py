"""Reads PDFs and pictures for AWA. Runs as a separate program with the libraries in ./pdf/lib2 (PyMuPDF for PDFs, RapidOCR for scans and photos),
so nothing here can affect the main app. Everything happens on this laptop.

  pdf_worker.py info  <pdf>                       -> {"kind":"pdf","pages":N,"scanned":[page numbers with no text],"encrypted":bool}
  pdf_worker.py read  <pdf> <from> <to>           -> one JSON line per page {"page","text","ocr"}, then {"done":true}   (pages are 1-based)
  pdf_worker.py image <picture>                   -> {"kind":"image","text":"...","ocr":true,"width","height"}
  pdf_worker.py thumb <picture> <out.jpg>         -> a smaller, upright JPEG for the vision model: {"ok":true,"width","height"}
Errors are printed as {"error": "..."} and the exit code is 1.
"""
import json, os, sys, warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pdf" / "lib2"))

MIN_TEXT = 25          # a page with fewer characters than this is treated as a scan and read with OCR
OCR_DPI = 200
MAX_SIDE = 2200        # pictures larger than this (phone photos) are shrunk before reading: faster and no less readable
_ocr = None


def out(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def fail(msg):
    out({"error": msg})
    sys.exit(1)


def ocr_engine():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    return _ocr


def lines_from(result):
    """RapidOCR gives boxes with text. Put them back in reading order: top to bottom, left to right within a line."""
    items = []
    for box, text, score in result or []:
        if not text or float(score) < 0.4:
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append({"t": text.strip(), "x": min(xs), "yc": (min(ys) + max(ys)) / 2, "h": max(ys) - min(ys)})
    items.sort(key=lambda i: i["yc"])
    rows = []
    for it in items:
        if rows and abs(it["yc"] - rows[-1]["yc"]) < 0.6 * max(it["h"], rows[-1]["h"]):
            rows[-1]["items"].append(it)
            rows[-1]["yc"] = sum(i["yc"] for i in rows[-1]["items"]) / len(rows[-1]["items"])
            rows[-1]["h"] = max(rows[-1]["h"], it["h"])
        else:
            rows.append({"items": [it], "yc": it["yc"], "h": it["h"]})
    return "\n".join(" ".join(i["t"] for i in sorted(r["items"], key=lambda i: i["x"])) for r in rows)


def ocr_array(img):
    res, _ = ocr_engine()(img)
    return lines_from(res)


def page_image(page):
    import numpy as np
    pix = page.get_pixmap(dpi=OCR_DPI, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)


def open_pdf(path):
    import fitz
    try:
        doc = fitz.open(path)
    except Exception as e:
        fail("This PDF could not be opened (%s)." % str(e)[:80])
    if doc.needs_pass:
        fail("This PDF is password-protected, so it can't be read.")
    return doc


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        fail("usage")
    cmd, path = a[0], a[1]
    if cmd == "info":
        doc = open_pdf(path)
        scanned = [i + 1 for i, p in enumerate(doc) if len(p.get_text("text").strip()) < MIN_TEXT]
        out({"kind": "pdf", "pages": doc.page_count, "scanned": scanned, "title": (doc.metadata or {}).get("title", "")})
    elif cmd == "read":
        doc = open_pdf(path)
        lo, hi = max(1, int(a[2])), min(doc.page_count, int(a[3]))
        for n in range(lo, hi + 1):
            page = doc[n - 1]
            text = page.get_text("text", sort=True).strip()
            ocr = False
            if len(text) < MIN_TEXT:
                text, ocr = ocr_array(page_image(page)), True
            out({"page": n, "text": text, "ocr": ocr})
        out({"done": True})
    elif cmd == "render":      # render <pdf> <outdir> <max pages> <dpi>: page pictures p1.png, p2.png, ...
        doc = open_pdf(path)
        outdir, mx, dpi = a[2], int(a[3]), int(a[4])
        names = []
        for n in range(1, min(doc.page_count, mx) + 1):
            doc[n - 1].get_pixmap(dpi=dpi, alpha=False).save(os.path.join(outdir, "p%d.png" % n))
            names.append("p%d.png" % n)
        out({"pages": doc.page_count, "files": names})
    elif cmd == "thumb":
        from PIL import Image, ImageOps
        try:
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        except Exception as e:
            fail("This picture could not be opened (%s)." % str(e)[:80])
        w, h = im.size
        k = min(1.0, 1344 / max(w, h))
        if k < 1:
            im = im.resize((int(w * k), int(h * k)))
        im.save(a[2], "JPEG", quality=88)
        out({"ok": True, "width": im.size[0], "height": im.size[1]})
    elif cmd == "image":
        from PIL import Image, ImageOps
        import numpy as np
        try:
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        except Exception as e:
            fail("This picture could not be opened (%s)." % str(e)[:80])
        w, h = im.size
        if max(w, h) > MAX_SIDE:
            k = MAX_SIDE / max(w, h)
            im = im.resize((int(w * k), int(h * k)))
        out({"kind": "image", "text": ocr_array(np.array(im)), "ocr": True, "width": w, "height": h})
    else:
        fail("unknown command")


if __name__ == "__main__":
    main()
