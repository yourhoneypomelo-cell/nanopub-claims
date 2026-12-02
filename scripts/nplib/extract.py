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
import time
from collections import Counter
from contextlib import closing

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


def _run(cmd, timeout=120, *, data=None, stdin=None, cwd=None):
    """Keep diagnostics separate from source text, including when a command times out."""
    try:
        p = subprocess.run(cmd, input=data, stdin=stdin, cwd=cwd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, "", "%s timed out after %.1f seconds" % (os.path.basename(cmd[0]), timeout)
    except OSError as e:
        return -1, "", str(e)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


# ---------------------------------------------------------------- PDF backends

def _split_paragraphs(block, texts):
    """Split one PDF text block into paragraphs.

    A new paragraph starts at a line indented by 4-40 pt from the block's left edge whose previous line
    ends a sentence, or after a line that ends a sentence well short of the right edge. Blocks of
    fewer than 6 lines are kept whole (captions, headings, short notes)."""
    lines = [ln for ln in block.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.9]
    bb = [round(x, 1) for x in block["bbox"]]
    if len(lines) < 6 or len(lines) != len(texts):
        return [("\n".join(texts), bb)]
    left = min(ln["bbox"][0] for ln in lines)
    right = max(ln["bbox"][2] for ln in lines)
    width = max(1.0, right - left)
    groups, cur = [], [0]
    for i in range(1, len(lines)):
        prev_t = texts[i - 1].rstrip()
        ends = prev_t.endswith((".", "?", "!", ":", "。", ")")) or prev_t.endswith(".\"")
        indent = lines[i]["bbox"][0] - left
        short_prev = (right - lines[i - 1]["bbox"][2]) > 0.15 * width
        starts_upper = texts[i].lstrip()[:1].isupper()
        if ends and starts_upper and (4 <= indent <= 40 or short_prev):
            groups.append(cur)
            cur = []
        cur.append(i)
    groups.append(cur)
    out = []
    for g in groups:
        x0 = min(lines[i]["bbox"][0] for i in g)
        y0 = min(lines[i]["bbox"][1] for i in g)
        x1 = max(lines[i]["bbox"][2] for i in g)
        y1 = max(lines[i]["bbox"][3] for i in g)
        out.append(("\n".join(texts[i] for i in g), [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]))
    return out


def _column_order(blocks, page_width):
    """Reading order for 1-3 column pages: full-width blocks cut the page into bands;
    inside a band, columns (clustered by x0) are read left to right, each top to bottom."""
    if not blocks:
        return blocks
    # only reorder when long text blocks really sit in separate columns; otherwise top-to-bottom
    longs = [b for b in blocks if len(b["text"]) > 200]
    narrow = [b for b in longs if (b["bbox"][2] - b["bbox"][0]) < page_width * 0.45]
    if len(narrow) < 2 or len(narrow) < 0.5 * len(longs):
        return sorted(blocks, key=lambda b: (round(b["bbox"][1] / 3), b["bbox"][0]))
    mid_tol = page_width * 0.08
    full = lambda b: (b["bbox"][2] - b["bbox"][0]) > page_width * 0.55
    ordered, band = [], []

    def flush():
        if not band:
            return
        xs = sorted(b["bbox"][0] for b in band)
        cols, cur = [], [xs[0]]
        for x in xs[1:]:
            if x - cur[-1] > mid_tol:
                cols.append(cur); cur = [x]
            else:
                cur.append(x)
        cols.append(cur)
        starts = [min(c) for c in cols]

        def col_of(b):
            return max(i for i, s in enumerate(starts) if b["bbox"][0] >= s - mid_tol / 2) if any(
                b["bbox"][0] >= s - mid_tol / 2 for s in starts) else 0
        ordered.extend(sorted(band, key=lambda b: (col_of(b), b["bbox"][1], b["bbox"][0])))
        band.clear()

    for b in sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0])):
        if full(b):
            flush()
            ordered.append(b)
        else:
            band.append(b)
    flush()
    return ordered


def _pdf_pages_fitz(path):
    import fitz  # PyMuPDF
    doc = fitz.open(path)
    pages, meta = [], dict(doc.metadata or {})
    side_stamps = []
    for pno, page in enumerate(doc, 1):
        figure_rects = []
        try:
            figure_rects = [r for r in page.get_image_rects_all() if r.width * r.height > 2000] \
                if hasattr(page, "get_image_rects_all") else []
        except Exception:
            figure_rects = []
        if not figure_rects:
            try:
                for img in page.get_images(full=True):
                    for r in page.get_image_rects(img[0]):
                        if r.width * r.height > 2000:
                            figure_rects.append(r)
            except Exception:
                pass
        blocks = []
        d = page.get_text("dict")
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            lines, sizes, rotated = [], [], False
            for ln in b.get("lines", []):
                if abs(ln.get("dir", (1, 0))[0]) < 0.9:
                    rotated = True
                    continue
                parts = []
                for sp in ln.get("spans", []):
                    if sp.get("text"):
                        parts.append(sp["text"])
                        if sp["text"].strip():
                            sizes.append((round(sp.get("size", 0), 1), len(sp["text"].strip()),
                                          bool(sp.get("flags", 0) & 1)))
                lines.append("".join(parts))
            text = "\n".join(lines)
            if rotated and not text.strip():
                rt = " ".join(sp.get("text", "") for ln in b.get("lines", []) for sp in ln.get("spans", []))
                if rt.strip() and len(rt.strip()) > 12:
                    side_stamps.append({"page": pno, "text": rt.strip()})
                continue
            if not text.strip():
                continue
            bbox = fitz.Rect(b["bbox"])
            if figure_rects and any(fr.contains(bbox) or (fr & bbox).get_area() > 0.8 * bbox.get_area()
                                    for fr in figure_rects):
                continue
            main = [s for s in sizes if not s[2]] or sizes
            size = max(main, key=lambda s: s[1])[0] if main else 0
            mx = max((s[0] for s in sizes), default=0)
            for chunk_text, chunk_bbox in _split_paragraphs(b, lines):
                blocks.append({"text": chunk_text, "bbox": chunk_bbox, "size": size, "max_size": mx})
        # many tiny blocks clustered together are figure labels (axis ticks, token grids)
        tiny = [bl for bl in blocks if len(bl["text"].split()) <= 2 and len(bl["text"]) < 25]
        if len(tiny) >= 25 and len(tiny) > 0.6 * len(blocks):
            blocks = [bl for bl in blocks if bl not in tiny]
            meta.setdefault("figure_label_pages", []).append(pno)
        blocks = _column_order(blocks, page.rect.width)
        pages.append({"page": pno, "blocks": blocks, "height": page.rect.height, "width": page.rect.width})
    meta["page_count"] = len(doc)
    if side_stamps:
        meta["side_stamps"] = side_stamps[:5]
    return pages, meta, "pymupdf"


def _ascii_copy(path):
    """External tools on some systems cannot open non-ASCII paths: give them an ASCII temp copy."""
    try:
        path.encode("ascii")
        return path, None
    except UnicodeEncodeError:
        d = tempfile.mkdtemp(prefix="npx")
        dst = os.path.join(d, "material" + os.path.splitext(path)[1].lower())
        shutil.copyfile(path, dst)
        return dst, d


def _pdf_pages_poppler_bbox(path):
    """Poppler `pdftotext -bbox-layout`: blocks with boxes and line heights (font size proxy).

    Gives the layout features PyMuPDF gives (block boxes, sizes for title detection, column order,
    paragraph split at indents) when PyMuPDF is missing. Older xpdf builds lack the option and raise."""
    import html as _html
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext not installed")
    src, tmpdir = _ascii_copy(path)
    own = tmpdir or tempfile.mkdtemp(prefix="npx")
    out_html = os.path.join(own, "layout.html")
    try:
        code, _, msg = _run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", src, out_html], 45)
        if code != 0 or not os.path.isfile(out_html):
            raise RuntimeError("pdftotext -bbox-layout unsupported or failed: %s" % msg[:120])
        with open(out_html, encoding="utf-8", errors="replace") as f:
            h = f.read()
        info = _run(["pdfinfo", src], 10)[1] if shutil.which("pdfinfo") else ""
    finally:
        shutil.rmtree(own, ignore_errors=True)
    num = r'"(-?[\d.]+)"'
    pages, meta = [], {}
    for pno, pm in enumerate(re.finditer(r'<page width=%s height=%s>(.*?)</page>' % (num, num), h, re.S), 1):
        width, height, body = float(pm.group(1)), float(pm.group(2)), pm.group(3)
        blocks = []
        for bm in re.finditer(r'<block xMin=%s yMin=%s xMax=%s yMax=%s>(.*?)</block>' % (num, num, num, num),
                              body, re.S):
            lines, texts = [], []
            for lm in re.finditer(r'<line xMin=%s yMin=%s xMax=%s yMax=%s>(.*?)</line>' % (num, num, num, num),
                                  bm.group(5), re.S):
                words = [_html.unescape(w) for w in re.findall(r"<word[^>]*>(.*?)</word>", lm.group(5), re.S)]
                if not words:
                    continue
                box = [float(lm.group(i)) for i in range(1, 5)]
                lines.append({"bbox": box, "dir": (1, 0)})
                line = " ".join(words)
                # small caps come out as "L O RA: L OW -R ANK": glue a capital to the capitals that follow it
                if re.search(r"\b[A-Z] [A-Z]{2,}\b", line) and line.upper() == line:
                    line = re.sub(r"\b([A-Z]) (?=[A-Z]{1,}\b)", lambda g: g.group(1), line)
                    line = re.sub(r"(\w) ?- ?(?=[A-Z])", lambda g: g.group(1) + "-", line)
                texts.append(line)
            if not lines:
                continue
            hts = sorted(l["bbox"][3] - l["bbox"][1] for l in lines)
            size = round(hts[len(hts) // 2] * 0.92, 1)
            if size > 60:  # rotated side stamp (one tall "line")
                meta.setdefault("side_stamps", []).append({"page": pno, "text": " ".join(texts)})
                continue
            fake = {"lines": lines, "bbox": [float(bm.group(i)) for i in range(1, 5)]}
            for chunk_text, chunk_bbox in _split_paragraphs(fake, texts):
                blocks.append({"text": chunk_text, "bbox": chunk_bbox, "size": size,
                               "max_size": round(hts[-1] * 0.92, 1)})
        blocks = _column_order(blocks, width)
        pages.append({"page": pno, "blocks": blocks, "height": height, "width": width})
    if not pages:
        raise RuntimeError("pdftotext -bbox-layout produced no pages")
    for line in (info or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip()
    meta["page_count"] = len(pages)
    return pages, meta, "poppler-bbox"


def _pdf_pages_pdftotext(path):
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext not installed")
    src, tmpdir = _ascii_copy(path)
    try:
        code, out, err = _run(["pdftotext", "-enc", "UTF-8", src, "-"], 45)
        info = _run(["pdfinfo", src], 10)[1] if shutil.which("pdfinfo") else ""
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    if code != 0:
        raise RuntimeError("pdftotext failed (exit %s): %s" % (code, err[:200]))
    pages = []
    for pno, ptxt in enumerate(out.split("\f"), 1):
        if not ptxt.strip() and pno > 1 and pno == len(out.split("\f")):
            continue
        ptxt = ptxt.replace("\r", "")
        blocks = [{"text": b} for b in re.split(r"\n\s*\n", ptxt) if b.strip()]
        pages.append({"page": pno, "blocks": blocks})
    meta = {}
    for line in (info or "").splitlines():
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


def _ocr_settings():
    command = shutil.which("tesseract")
    if not command:
        raise RuntimeError("tesseract is not installed")
    code, out, err = _run([command, "--list-langs"], 10)
    if code != 0:
        raise RuntimeError("cannot list tesseract languages (exit %s): %s" % (code, err.strip()[:200]))
    available = set(out.splitlines())
    langs = "+".join(lang for lang in ("eng", "chi_sim") if lang in available)
    if not langs:
        raise RuntimeError("no English or Simplified Chinese tesseract language data installed")
    return command, langs


def _ocr_page(command, image, langs, pno, timeout):
    # Windows builds of Tesseract may open paths through a narrow-character API.
    # The application only sees the ASCII words stdin and stdout.
    code, out, err = _run([command, "stdin", "stdout", "-l", langs], timeout, data=image)
    if code != 0:
        return [], "OCR page %d (exit %s): %s" % (pno, code, tn.collapse(err)[:200] or "no diagnostic")
    out = out.replace("\r", "").strip()
    if not out:
        return [], "OCR page %d: no readable text" % pno
    return [{"text": block} for block in re.split(r"\n\s*\n", out) if block.strip()], None


def _render_ocr_pages(path, workdir, max_pages, deadline):
    try:
        import fitz
    except ImportError:
        if not shutil.which("pdftoppm"):
            raise RuntimeError("cannot render pages for OCR")
        with tempfile.TemporaryDirectory(dir=workdir) as tmp, open(path, "rb") as pdf:
            timeout = min(30, deadline - time.monotonic())
            if timeout <= 0:
                raise RuntimeError("OCR time budget exhausted before page rendering")
            code, _, err = _run(["pdftoppm", "-r", "200", "-png", "-l", str(max_pages), "-", "p"],
                                timeout, stdin=pdf, cwd=tmp)
            names = sorted(x for x in os.listdir(tmp) if re.fullmatch(r"p-\d+\.png", x))
            if code != 0 or not names:
                raise RuntimeError("cannot render PDF pages (exit %s): %s" % (code, err.strip()[:200]))
            for name in names:
                with open(os.path.join(tmp, name), "rb") as image:
                    yield int(name[2:-4]), image.read()
        return
    with fitz.open(path) as doc:
        for index in range(min(max_pages, len(doc))):
            yield index + 1, doc[index].get_pixmap(dpi=200).tobytes("png")


def _ocr_pdf(path, workdir, max_pages=30):
    """OCR up to thirty scanned pages within a bounded per-document time budget."""
    deadline = time.monotonic() + 90
    command, langs = _ocr_settings()
    pages, errors = [], []
    try:
        with closing(_render_ocr_pages(path, workdir, max_pages, deadline)) as images:
            for pno, image in images:
                timeout = min(25, deadline - time.monotonic())
                if timeout <= 0:
                    errors.append("OCR time budget exhausted before page %d" % pno)
                    break
                blocks, error = _ocr_page(command, image, langs, pno, timeout)
                pages.append({"page": pno, "blocks": blocks})
                if error:
                    errors.append(error)
    except (OSError, RuntimeError) as e:
        if not pages:
            raise
        errors.append("OCR page rendering stopped after page %d: %s" % (pages[-1]["page"], e))
    return pages, {}, "tesseract-ocr(" + langs + ")", errors


def _strip_running(pages):
    """Drop running headers/footers/page numbers that repeat on many pages.

    Whole repeated blocks are dropped. Repeated first or last *lines* are cut off as well, because some
    backends (pdftotext) glue the running header to the first line of body text in one block."""
    cnt, line_cnt = Counter(), Counter()
    for p in pages:
        seen, seen_l = set(), set()
        for b in p["blocks"][:3] + p["blocks"][-3:]:
            key = re.sub(r"\d+", "#", tn.collapse(b["text"]).lower())
            if len(key) < 120 and key not in seen:
                cnt[key] += 1; seen.add(key)
            lines = [l for l in b["text"].split("\n") if l.strip()]
            for l in lines[:1] + lines[-1:]:
                lk = re.sub(r"\d+", "#", tn.collapse(l).lower())
                if 8 <= len(lk) < 120 and lk not in seen_l:
                    line_cnt[lk] += 1; seen_l.add(lk)
    limit = max(3, len(pages) // 2)
    rep = {k for k, v in cnt.items() if v >= limit}
    rep_lines = {k for k, v in line_cnt.items() if v >= limit}
    removed = 0
    for p in pages:
        keep = []
        for b in p["blocks"]:
            t = tn.collapse(b["text"])
            key = re.sub(r"\d+", "#", t.lower())
            if key in rep or re.fullmatch(r"(page\s*)?\d{1,4}(\s*(of|/)\s*\d+)?", t.lower()):
                removed += 1
                continue
            lines = b["text"].split("\n")
            while len(lines) > 1 and re.sub(r"\d+", "#", tn.collapse(lines[0]).lower()) in rep_lines:
                lines.pop(0); removed += 1
            while len(lines) > 1 and re.sub(r"\d+", "#", tn.collapse(lines[-1]).lower()) in rep_lines:
                lines.pop(); removed += 1
            if len(lines) != len(b["text"].split("\n")):
                b = dict(b, text="\n".join(lines))
            keep.append(b)
        p["blocks"] = keep
    return removed


def _merge_blocks(blocks):
    """Merge a block into the previous one when the previous clearly did not end a paragraph.
    Captions in between are skipped over (a paragraph may continue after a figure), and a one-letter
    drop cap is glued to the word it starts."""
    out = []
    for b in blocks:
        t = tn.dehyphenate(b["text"])
        if not t:
            continue
        if out and re.fullmatch(r"[A-Z]", out[-1]["text"]) and t[:1].islower():
            out[-1]["text"] = out[-1]["text"] + t
            out[-1]["drop_cap"] = True
            continue
        if out and t[:1].islower() and CAPTION_RE.match(out[-1]["text"]):
            body = next((o for o in reversed(out[:-1]) if not CAPTION_RE.match(o["text"]) and len(o["text"]) > 25
                         and not o["text"].rstrip().endswith((".", "?", "!", ":", ";"))), None)
            if body is not None:
                body["text"] = (body["text"][:-1] if body["text"].endswith("-") else body["text"] + " ") + t
                continue
        if out:
            prev = out[-1]["text"]
            cjk_next = bool(re.match("[一-鿿]", t))
            cjk_prev_open = bool(re.match("[一-鿿]", prev[-1:])) and not prev.endswith(
                (".", "?", "!", ":", "。", "；", ";"))
            cont = ((not prev.endswith((".", "?", "!", ":", "。", "；", ";")) and t[:1].islower())
                    or (cjk_next and cjk_prev_open)) and not CAPTION_RE.match(t) and not CAPTION_RE.match(prev) \
                and len(prev) > 25
            if cont:
                sep = "" if re.match("[一-鿿]", t) else (" " if not prev.endswith("-") else "")
                out[-1]["text"] = (prev[:-1] if prev.endswith("-") else prev + sep) + t
                continue
        nb = dict(b); nb["text"] = t
        out.append(nb)
    return out


def _link_across_pages(pages):
    """Link probable continuations while preserving each block's physical text and coordinates."""
    for i in range(1, len(pages)):
        prev, cur = pages[i - 1]["blocks"], pages[i]["blocks"]
        if not prev or not cur or pages[i]["page"] != pages[i - 1]["page"] + 1:
            continue
        first = cur[0]["text"]
        cjk_first = bool(re.match("[一-鿿]", first))
        if not first[:1].islower() and not cjk_first:
            continue
        sizes = [bl.get("size") for bl in prev if bl.get("size")]
        body_size = max(set(sizes), key=sizes.count) if sizes else None
        target = None
        for bl in reversed(prev):
            t = bl["text"].rstrip()
            if CAPTION_RE.match(t) or len(t) < 25:
                continue
            if body_size and bl.get("size") and bl["size"] < body_size - 0.6:
                continue
            target = bl
            break
        if target is None or target["text"].rstrip().endswith((".", "?", "!", "。")):
            continue
        target["continues_to_next_page"] = True
        cur[0]["continues_from_previous_page"] = True


def load_pdf(path, workdir):
    errors, pages, meta, backend = [], None, {}, None
    page_count = 0
    for fn in (_pdf_pages_fitz, _pdf_pages_poppler_bbox, _pdf_pages_pdftotext, _pdf_pages_pdfplumber,
               _pdf_pages_pypdf):
        try:
            pages, meta, backend = fn(path)
            page_count = max(page_count, len(pages))
            chars = sum(len(b["text"].strip()) for p in pages for b in p["blocks"])
            if chars >= 40 * max(1, len(pages)) * 0.25:
                break
            errors.append("%s: almost no text layer (%d chars)" % (backend, chars))
            pages = None
        except Exception as e:
            errors.append("%s: %s" % (fn.__name__, str(e)[:160]))
    ocr, ocr_errors = False, []
    if pages is None:
        try:
            pages, meta2, backend, ocr_errors = _ocr_pdf(path, workdir)
            meta.update(meta2); ocr = True
            if page_count > len(pages):
                ocr_errors.append("OCR processed %d of %d PDF pages" % (len(pages), page_count))
        except Exception as e:
            ocr_errors = ["OCR: %s" % str(e)[:200]]
            return None, meta, {"backend": None, "errors": errors + ocr_errors, "ocr": False,
                                "ocr_errors": ocr_errors, "page_count": page_count}
    # page-1 header/footer lines often carry the DOI, journal and year; keep them for metadata before the
    # running-header pass removes them from the text
    if pages:
        meta["page1_lines"] = [tn.collapse(b["text"])[:300] for b in pages[0]["blocks"][:4] + pages[0]["blocks"][-4:]]
    removed = _strip_running(pages)
    for p in pages:
        p["blocks"] = _merge_blocks(p["blocks"])
    _link_across_pages(pages)
    return pages, meta, {"backend": backend, "errors": errors + ocr_errors, "ocr": ocr,
                         "ocr_errors": ocr_errors, "page_count": max(page_count, len(pages)),
                         "running_lines_removed": removed}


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
        blocks = []
        for bi, b in enumerate(re.split(r"\n\s*\n", chunk)):
            if not b.strip():
                continue
            lines = [l.strip() for l in b.splitlines() if l.strip()]
            if pno == 1 and not blocks and all(len(l) < 200 for l in lines) and len(lines) <= 8:
                # front matter: title, by-line, journal line stay separate
                blocks.extend({"text": l, "line_heading": True} for l in lines)
                continue
            # heading lines and one-paragraph-per-line text become their own blocks
            cur = []
            for l in lines:
                head = len(l) < 100 and not l.endswith((".", ",", ";", ":", "。", "，")) and (
                    HEADING_RE.match(l) or re.match(r"^\d+(\.\d+)*\.?\s+\S", l) or CAPTION_RE.match(l)
                    or re.match(r"^#{1,6}\s", l))
                if head or (cur and len(cur[-1]) > 150 and cur[-1].endswith((".", "。", "?", "!"))):
                    if cur:
                        blocks.append({"text": "\n".join(cur)})
                    cur = []
                    if head:
                        blocks.append({"text": re.sub(r"^#{1,6}\s+", "", l), "line_heading": True})
                        continue
                cur.append(l)
            if cur:
                blocks.append({"text": "\n".join(cur)})
        if len(blocks) <= 1 and chunk.count("\n") > 20:
            blocks = _lines_to_blocks(chunk)
        merged = []
        for b in blocks:
            if b.get("line_heading"):
                merged.append({"text": tn.dehyphenate(b["text"])})
            else:
                merged.extend(_merge_blocks([b]))
        pages.append({"page": pno, "blocks": merged})
    return pages, {}, {"backend": "text" if kind == "text" else "markup-strip", "errors": [], "ocr": False,
                       "paged": form_feed}


def load_image(path, workdir):
    try:
        command, langs = _ocr_settings()
        with open(path, "rb") as image:
            blocks, error = _ocr_page(command, image.read(), langs, 1, 25)
    except (OSError, RuntimeError) as e:
        return None, {}, {"backend": None, "errors": ["OCR page 1: %s" % e], "ocr": False}
    errors = [error] if error else []
    return [{"page": 1, "blocks": _merge_blocks(blocks)}], {}, {
        "backend": "tesseract-ocr(" + langs + ")", "errors": errors, "ocr": True}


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
           "paragraphs": [], "page_count": info.get("page_count", len(pages or []))}
    if not pages:
        return doc
    alltext = " ".join(b["text"] for p in pages for b in p["blocks"])
    splits = len(re.findall(r"[a-z](?:fi|fl) [a-z]{1,}|\b(?:fi|fl) [a-z]{3,}", alltext))
    if splits >= 5:
        for p in pages:
            for b in p["blocks"]:
                b["text"] = tn.fix_ligature_splits(b["text"])
        doc["extraction"]["ligature_splits_fixed"] = splits
    # body font size = the size covering most characters; a short line set larger is a heading
    size_chars = Counter()
    for p in pages:
        for b in p["blocks"]:
            if b.get("size"):
                size_chars[b["size"]] += len(b["text"])
    body_size = size_chars.most_common(1)[0][0] if size_chars else None
    section, in_refs = None, False
    continuing = None
    front_matter = re.compile(r"^\s*(citation:|editor:|received:|accepted:|published:|copyright:|open access|"
                              r"a111+|research article|plos)", re.I)
    for p in pages:
        n = 0
        for b in p["blocks"]:
            text = b["text"].strip()
            if not text:
                continue
            kind = classify(text)
            if front_matter.match(text) and kind == "body":
                kind = "fragment"   # front-matter line, not part of the Abstract's conclusions
            if (kind != "heading" and body_size and b.get("size") and b["size"] >= body_size + 0.9
                    and len(text) <= 90 and tn.word_count(text) <= 12 and not text.rstrip().endswith((".", ","))
                    and not CAPTION_RE.match(text) and p["page"] > 1 and "\n" not in text.strip()):
                kind = "heading"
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
                    "section": section or "front matter", "text": text}
            if b.get("bbox"):
                para["bbox"] = b["bbox"]
            if b.get("size"):
                para["size"], para["max_size"] = b["size"], b.get("max_size", b["size"])
            if b.get("continues_from_previous_page") and continuing and continuing["page"] == p["page"] - 1:
                para["continues_from"] = continuing["pid"]
                continuing["continues_to"] = para["pid"]
            if b.get("continues_to_next_page"):
                continuing = para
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
        continuation = " [continues %s]" % p["continues_from"] if p.get("continues_from") else ""
        out.append("[%s]%s%s %s" % (p["pid"], tag, continuation, t))
    return "\n\n".join(out)


def dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
