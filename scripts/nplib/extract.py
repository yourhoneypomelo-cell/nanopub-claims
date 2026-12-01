"""Turn case materials into a located document: pages -> paragraphs with stable ids.

Paragraph id format: ``<source_id>:p<page>.<n>`` (page is 1-based; non-paged text uses p1).
Every paragraph keeps the text exactly as extracted (after de-hyphenation), so a quote found in it
can be checked by anyone who re-runs extraction on the same file.
"""
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter

from . import textnorm as tn

TEXT_EXT = {".txt", ".md", ".markdown", ".tex", ".csv", ".tsv"}
MARKUP_EXT = {".html", ".htm", ".xml", ".nxml", ".jats"}
PDF_EXT = {".pdf"}
JSON_EXT = {".json", ".jsonl"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}

CAPTION_RE = re.compile(r"^\s*(fig\.?|figure|table|tab\.|scheme|chart|supplementary (figure|table)|图|表)\s*[S]?\d+",
                        re.I)
HEADING_RE = re.compile(
    r"^\s*((\d+(\.\d+)*\.?)\s+)?(abstract|introduction|background|results?( and discussion)?|discussion|"
    r"conclusions?|methods?|materials and methods|experimental( section)?|references|acknowledg(e)?ments?|"
    r"summary|significance|limitations|supplementary|摘要|引言|结果|讨论|结论|方法|参考文献)\b[\s.:]*$", re.I)


APPENDIX_RE = re.compile(r"^\s*(appendix\b|[A-H](\.\d+)*\s+[A-Z][A-Za-z -]{3,80}$|supplementary)", re.I)


def _run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except Exception as e:  # missing binary, timeout
        return -1, str(e)


# ---------------------------------------------------------------- PDF backends

def _pdf_pages_fitz(path):
    import fitz  # PyMuPDF
    doc = fitz.open(path)
    pages, meta = [], dict(doc.metadata or {})
    for pno, page in enumerate(doc, 1):
        blocks = []
        for b in page.get_text("blocks", sort=True):
            if len(b) >= 7 and b[6] != 0:  # image block
                continue
            t = b[4]
            if t and t.strip():
                blocks.append({"text": t, "bbox": [round(x, 1) for x in b[:4]]})
        pages.append({"page": pno, "blocks": blocks, "height": page.rect.height})
    meta["page_count"] = len(doc)
    return pages, meta, "pymupdf"


def _pdf_pages_pdftotext(path):
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext not installed")
    code, out = _run(["pdftotext", "-enc", "UTF-8", path, "-"])
    if code != 0:
        raise RuntimeError("pdftotext failed: " + out[:200])
    pages = []
    for pno, ptxt in enumerate(out.split("\f"), 1):
        if not ptxt.strip() and pno > 1 and pno == len(out.split("\f")):
            continue
        blocks = [{"text": b} for b in re.split(r"\n\s*\n", ptxt) if b.strip()]
        pages.append({"page": pno, "blocks": blocks})
    meta = {}
    if shutil.which("pdfinfo"):
        code, info = _run(["pdfinfo", path])
        for line in info.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip()
    return pages, meta, "pdftotext"


def _pdf_pages_pdfplumber(path):
    import pdfplumber
    pages = []
    with pdfplumber.open(path) as pdf:
        meta = dict(pdf.metadata or {})
        for pno, page in enumerate(pdf.pages, 1):
            txt = page.extract_text() or ""
            pages.append({"page": pno, "blocks": _lines_to_blocks(txt)})
    return pages, meta, "pdfplumber"


def _pdf_pages_pypdf(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    r = PdfReader(path)
    meta = {k.strip("/").lower(): str(v) for k, v in (r.metadata or {}).items()}
    pages = []
    for pno, page in enumerate(r.pages, 1):
        pages.append({"page": pno, "blocks": _lines_to_blocks(page.extract_text() or "")})
    return pages, meta, "pypdf"


def _lines_to_blocks(txt):
    """Group raw lines into paragraphs when the backend gives no block structure."""
    lines = [l.rstrip() for l in txt.splitlines()]
    blocks, cur = [], []
    for i, line in enumerate(lines):
        if not line.strip():
            if cur:
                blocks.append(cur); cur = []
            continue
        cur.append(line)
        ends = line.rstrip().endswith((".", ":", "?", "!", "。"))
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if ends and nxt[:1].isupper() and len(line) < 0.7 * max(len(l) for l in lines[max(0, i - 3):i + 1]):
            blocks.append(cur); cur = []
    if cur:
        blocks.append(cur)
    return [{"text": "\n".join(b)} for b in blocks]


def _ocr_pdf(path, workdir, max_pages=30):
    """OCR a scanned PDF page by page; needs PyMuPDF (or pdftoppm) and tesseract."""
    if not shutil.which("tesseract"):
        raise RuntimeError("no text layer and tesseract is not installed")
    tmp = tempfile.mkdtemp(dir=workdir)
    images = []
    try:
        import fitz
        doc = fitz.open(path)
        for pno, page in enumerate(doc, 1):
            if pno > max_pages:
                break
            f = os.path.join(tmp, "p%03d.png" % pno)
            page.get_pixmap(dpi=200).save(f)
            images.append((pno, f))
    except ImportError:
        if not shutil.which("pdftoppm"):
            raise RuntimeError("cannot render pages for OCR")
        _run(["pdftoppm", "-r", "200", "-png", "-l", str(max_pages), path, os.path.join(tmp, "p")], 300)
        for i, f in enumerate(sorted(x for x in os.listdir(tmp) if x.endswith(".png")), 1):
            images.append((i, os.path.join(tmp, f)))
    pages = []
    langs = "eng+chi_sim" if "chi_sim" in _run(["tesseract", "--list-langs"])[1] else "eng"
    for pno, f in images:
        code, out = _run(["tesseract", f, "-", "-l", langs], 120)
        pages.append({"page": pno, "blocks": [{"text": b} for b in re.split(r"\n\s*\n", out) if b.strip()]})
    return pages, {}, "tesseract-ocr(" + langs + ")"


def _strip_running(pages):
    """Drop running headers/footers/page numbers that repeat on many pages."""
    cnt = Counter()
    for p in pages:
        seen = set()
        for b in p["blocks"][:3] + p["blocks"][-3:]:
            key = re.sub(r"\d+", "#", tn.collapse(b["text"]).lower())
            if len(key) < 120 and key not in seen:
                cnt[key] += 1; seen.add(key)
    limit = max(3, len(pages) // 2)
    rep = {k for k, v in cnt.items() if v >= limit}
    removed = 0
    for p in pages:
        keep = []
        for b in p["blocks"]:
            t = tn.collapse(b["text"])
            key = re.sub(r"\d+", "#", t.lower())
            if key in rep or re.fullmatch(r"(page\s*)?\d{1,4}(\s*(of|/)\s*\d+)?", t.lower()):
                removed += 1
                continue
            keep.append(b)
        p["blocks"] = keep
    return removed


def _merge_blocks(blocks):
    """Merge a block into the previous one when the previous clearly did not end a paragraph."""
    out = []
    for b in blocks:
        t = tn.dehyphenate(b["text"])
        if not t:
            continue
        if out:
            prev = out[-1]["text"]
            cont = (not prev.endswith((".", "?", "!", ":", "。", "；", ";")) and t[:1].islower()
                    and not CAPTION_RE.match(t) and len(prev) > 40)
            if cont:
                out[-1]["text"] = (prev[:-1] if prev.endswith("-") else prev + " ") + t
                continue
        nb = dict(b); nb["text"] = t
        out.append(nb)
    return out


def load_pdf(path, workdir):
    errors, pages, meta, backend = [], None, {}, None
    for fn in (_pdf_pages_fitz, _pdf_pages_pdftotext, _pdf_pages_pdfplumber, _pdf_pages_pypdf):
        try:
            pages, meta, backend = fn(path)
            chars = sum(len(b["text"].strip()) for p in pages for b in p["blocks"])
            if chars >= 40 * max(1, len(pages)) * 0.25:
                break
            errors.append("%s: almost no text layer (%d chars)" % (backend, chars))
            pages = None
        except Exception as e:
            errors.append("%s: %s" % (fn.__name__, str(e)[:160]))
    ocr = False
    if pages is None:
        try:
            pages, meta2, backend = _ocr_pdf(path, workdir)
            meta.update(meta2); ocr = True
        except Exception as e:
            errors.append("ocr: %s" % str(e)[:200])
            return None, meta, {"backend": None, "errors": errors, "ocr": False}
    removed = _strip_running(pages)
    for p in pages:
        p["blocks"] = _merge_blocks(p["blocks"])
    return pages, meta, {"backend": backend, "errors": errors, "ocr": ocr, "running_lines_removed": removed}


# ---------------------------------------------------------------- other formats

def _markup_to_text(raw):
    raw = re.sub(r"(?is)<(script|style|ref-list|back)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<(p|div|sec|title|caption|h\d|li|tr|br|abstract|fig|table-wrap)\b[^>]*>", "\n\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return html.unescape(raw)


def load_textlike(path, kind):
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8", "replace")
    if kind == "markup":
        raw = _markup_to_text(raw)
    pages, form_feed = [], "\f" in raw
    chunks = raw.split("\f") if form_feed else [raw]
    for pno, chunk in enumerate(chunks, 1):
        blocks = [{"text": b} for b in re.split(r"\n\s*\n", chunk) if b.strip()]
        if len(blocks) <= 1 and chunk.count("\n") > 20:
            blocks = _lines_to_blocks(chunk)
        pages.append({"page": pno, "blocks": _merge_blocks(blocks)})
    return pages, {}, {"backend": "text" if kind == "text" else "markup-strip", "errors": [], "ocr": False,
                       "paged": form_feed}


def load_image(path, workdir):
    if not shutil.which("tesseract"):
        return None, {}, {"backend": None, "errors": ["image material and no tesseract"], "ocr": False}
    code, out = _run(["tesseract", path, "-"])
    blocks = [{"text": b} for b in re.split(r"\n\s*\n", out) if b.strip()]
    return [{"page": 1, "blocks": _merge_blocks(blocks)}], {}, {"backend": "tesseract-ocr", "errors": [],
                                                                "ocr": True}


# ---------------------------------------------------------------- document assembly

def classify(text):
    if CAPTION_RE.match(text):
        return "caption"
    if HEADING_RE.match(text) or (len(text) < 80 and re.match(r"^\d+(\.\d+)*\.?\s+[A-Z]", text)
                                  and not text.rstrip().endswith(".")):
        return "heading"
    if re.match(r"^\s*(\[\d+\]|\d+\.\s+[A-Z][a-z]+,? [A-Z])", text) and re.search(r"\(\d{4}\)|\b(19|20)\d{2}\b",
                                                                                  text):
        return "reference"
    return "body"


def build_document(source_id, path, workdir):
    ext = os.path.splitext(path)[1].lower()
    if ext in PDF_EXT:
        pages, meta, info = load_pdf(path, workdir)
        fmt = "pdf"
    elif ext in MARKUP_EXT:
        pages, meta, info = load_textlike(path, "markup"); fmt = "markup"
    elif ext in IMAGE_EXT:
        pages, meta, info = load_image(path, workdir); fmt = "image"
    else:
        pages, meta, info = load_textlike(path, "text"); fmt = "text"
    doc = {"source_id": source_id, "path": path, "format": fmt, "extraction": info, "file_metadata": meta,
           "paragraphs": [], "page_count": len(pages or [])}
    if not pages:
        return doc
    section, in_refs = None, False
    for p in pages:
        n = 0
        for b in p["blocks"]:
            text = b["text"].strip()
            if not text:
                continue
            kind = classify(text)
            looks_ref = bool(re.search(r"\b(19|20)\d{2}[a-z]?\b", text)) and (
                "et al" in text or re.search(r"[A-Z][a-z]+,\s*[A-Z]\.", text) or re.match(r"^\s*\[\d+\]", text)
                or "doi" in text.lower() or "arxiv" in text.lower() or "proceedings" in text.lower())
            if in_refs and kind != "heading" and APPENDIX_RE.match(text) and not looks_ref:
                kind = "heading"
            if kind == "heading":
                section = text.strip(" .:")
                in_refs = bool(re.search(r"references|bibliography|参考文献", section, re.I))
            elif in_refs:
                kind = "reference" if (looks_ref or tn.word_count(text) < 6) else "body"
            if kind == "body" and tn.word_count(text) < 4 and not re.search(r"[.。]$", text):
                kind = "fragment"
            n += 1
            para = {"pid": "%s:p%d.%d" % (source_id, p["page"], n), "page": p["page"], "n": n, "kind": kind,
                    "section": section, "text": text}
            if b.get("bbox"):
                para["bbox"] = b["bbox"]
            doc["paragraphs"].append(para)
    return doc


def table_of_paragraphs(doc, max_chars=None, include_refs=False):
    """Markdown listing an agent can read: one paragraph per line with its id."""
    out = []
    for p in doc["paragraphs"]:
        if (p["kind"] == "reference" and not include_refs) or p["kind"] == "fragment":
            continue
        t = p["text"] if not max_chars else p["text"][:max_chars]
        tag = "" if p["kind"] == "body" else " [%s]" % p["kind"]
        out.append("[%s]%s %s" % (p["pid"], tag, t))
    return "\n\n".join(out)


def dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
