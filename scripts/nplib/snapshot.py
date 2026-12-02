"""Evidence screenshots: highlight each located evidence span on its PDF page and save a PNG crop.

Needs PyMuPDF; without it nothing is written and the reason is returned. Only exact matches get an
image (a fuzzy match is the source's words, but its rectangle could be wrong). The rectangles are found
by matching the alphanumeric skeleton of the span against the page's words, which survives hyphenation,
ligature splits and line breaks.
"""
import os

from . import textnorm as tn

MAX_IMAGES = 30


def _word_skeleton(words):
    comp, owner = [], []
    for i, w in enumerate(words):
        c = tn.compact(w[4])
        comp.append(c)
        owner.extend([i] * len(c))
    return "".join(comp), owner


def find_rects(page, span):
    import fitz
    words = page.get_text("words")
    if not words:
        return []
    skel, owner = _word_skeleton(words)
    q = tn.compact(span)
    if len(q) < 6:
        return []
    k = skel.find(q)
    if k < 0:
        return []
    idx = sorted(set(owner[k:k + len(q)]))
    return [fitz.Rect(words[i][:4]) for i in idx]


def render(claims, sources, output_dir, dpi=110, text_of=None):
    """Write evidence/<evidence_id>.png for exact matches on PDF pages; verify quotes without a page image.

    text_of(source_id) -> full extracted text of that source, for sources whose page cannot be searched
    (scanned PDF without a text layer, OCR text, HTML): the quote is checked against that text instead and
    marked page_verified=False with a note. Returns (written, skipped_reason)."""
    try:
        import fitz
    except ImportError:
        return [], "PyMuPDF not installed; no evidence screenshots"
    pdfs = {s["source_id"]: s for s in sources if s.get("format") == "pdf" and os.path.isfile(s.get("file") or "")}
    texts = {s["source_id"]: (s.get("text") or "") for s in sources} if text_of is None else {}
    if text_of is not None:
        texts = {s["source_id"]: text_of(s["source_id"]) or "" for s in sources if s.get("format") != "pdf"}
    if not pdfs and not texts:
        return [], "no source to check"
    out_dir = os.path.join(output_dir, "evidence")
    os.makedirs(out_dir, exist_ok=True)
    docs, written = {}, []
    for c in claims:
        for e in c.get("evidence") or []:
            sid = e.get("source_id")
            # a scanned PDF has no searchable page text: fall back to the OCR text of that source
            if sid in pdfs and e.get("match") in ("exact", "fuzzy") and e.get("page"):
                if sid not in docs:
                    docs[sid] = fitz.open(pdfs[sid]["file"])
                doc = docs[sid]
                pages = [e["page"], e["page"] + 1, e["page"] - 1]
                page_has_text = any(1 <= pg <= len(doc) and doc[pg - 1].get_text().strip() for pg in pages)
                if not page_has_text:
                    body = tn.compact(text_of(sid) if text_of else texts.get(sid, ""))
                    if tn.compact(e.get("span") or "") and tn.compact(e["span"]) in body:
                        e["page_verified"] = False
                        e["screenshot_note"] = ("scanned PDF: quote verified against the OCR text; no page image")
                    else:
                        e["screenshot_note"] = "quote not found in the OCR text of this scan"
                    continue
            if e.get("source_id") in texts and not texts[e["source_id"]]:
                continue
            if e.get("source_id") in texts and e.get("span"):
                if tn.compact(e["span"]) and tn.compact(e["span"]) in tn.compact(texts[e["source_id"]]):
                    e["page_verified"] = False
                    e["screenshot"] = None
                    e["screenshot_note"] = ("source is not a PDF page (OCR/HTML/text): the quote was checked "
                                            "against the extracted text, not a page image")
                else:
                    e["screenshot_note"] = "quote not found in the extracted text of this source"
                continue
            if e.get("match") not in ("exact", "fuzzy") or e.get("source_id") not in pdfs or not e.get("page"):
                continue
            sid = e["source_id"]
            if sid not in docs:
                docs[sid] = fitz.open(pdfs[sid]["file"])
            doc = docs[sid]
            pages = [e["page"], e["page"] + 1, e["page"] - 1]
            rects, pno = [], None
            for pg in pages:
                if 1 <= pg <= len(doc):
                    r = find_rects(doc[pg - 1], e["span"])
                    if r:
                        rects, pno = r, pg
                        break
            if not rects:
                # span may start on one page and end on the next: locate its first half
                half = (e.get("span") or "")[: max(20, len(e.get("span") or "") // 2)]
                for pg in pages:
                    if 1 <= pg <= len(doc) and find_rects(doc[pg - 1], half):
                        pno = pg
                        break
                if pno and pno != e["page"]:
                    e["page_paragraph_starts"] = e["page"]
                    e["page"] = pno
                e["screenshot"] = None
                e["screenshot_note"] = "span not found as one run of words on one page (it may cross a page)"
                continue
            if pno != e["page"]:
                e["page_paragraph_starts"] = e["page"]
                e["page"] = pno
            e["page_verified"] = True
            e["highlight_rects"] = [[round(x, 1) for x in r] for r in rects]
            if e.get("match") != "exact" or len(written) >= MAX_IMAGES:
                continue
            page = doc[pno - 1]
            annot = page.add_highlight_annot(rects)
            clip = rects[0]
            for r in rects[1:]:
                clip |= r
            clip = (clip + (-160, -60, 160, 60)) & page.rect
            pix = page.get_pixmap(dpi=dpi, clip=clip, annots=True)
            name = "%s.png" % e["evidence_id"]
            pix.save(os.path.join(out_dir, name))
            page.delete_annot(annot)
            e["screenshot"] = "evidence/" + name
            written.append(e["screenshot"])
    return written, ("screenshots capped at %d" % MAX_IMAGES) if len(written) >= MAX_IMAGES else None
