"""Case input, source extraction, page labels, bibliographic metadata and task scope.

Everything here is deterministic and runs once in ``prepare``. The agent reads the files written by
``write_reading_files``; ``build`` reloads ``work/doc.json`` to locate quotes.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess

from . import extract
from . import textnorm as tn

MATERIAL_EXT = extract.PDF_EXT | extract.TEXT_EXT | extract.MARKUP_EXT | extract.IMAGE_EXT
SKIP_NAMES = {"case.json", "task.md", "key.json", "README.md"}


# ---------------------------------------------------------------- case files

def read_json_lenient(path):
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8-sig", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        from .draft import loads_lenient
        return loads_lenient(raw)[0]


def load_case(input_dir):
    case_path = os.path.join(input_dir, "case.json")
    case = read_json_lenient(case_path) if os.path.isfile(case_path) else {}
    if not isinstance(case, dict):
        case = {"value": case}
    task = ""
    for name in ("task.md", "TASK.md", "task.txt"):
        p = os.path.join(input_dir, name)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                task = f.read().decode("utf-8-sig", "replace")
            break
    return case, task


def _material_names(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out = []
        for k in ("file", "path", "files", "paths", "pdf", "name", "filename", "url"):
            if k in value:
                out += _material_names(value[k])
        return out
    if isinstance(value, list):
        out = []
        for v in value:
            out += _material_names(v)
        return out
    return []


def find_materials(input_dir, case):
    names = []
    for key in ("material", "materials", "source", "sources", "paper", "papers", "file", "files", "document",
                "documents", "input_files"):
        if key in case:
            names += _material_names(case[key])
    found = []
    for n in names:
        if not isinstance(n, str) or re.match(r"https?://", n):
            continue
        p = n if os.path.isabs(n) else os.path.join(input_dir, n)
        if os.path.isfile(p) and p not in found:
            found.append(p)
    if not found:
        for p in sorted(glob.glob(os.path.join(input_dir, "**", "*"), recursive=True)):
            if (os.path.isfile(p) and os.path.basename(p) not in SKIP_NAMES
                    and os.path.splitext(p)[1].lower() in MATERIAL_EXT):
                found.append(p)
    return found


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- raw page lines (labels, metadata)

def raw_page_lines(path, max_pages=None):
    """First and last lines of every PDF page before header/footer removal, plus full page-1/2 text."""
    pages = []
    try:
        import fitz
        with fitz.open(path) as doc:
            for i, page in enumerate(doc):
                if max_pages and i >= max_pages:
                    break
                label = ""
                try:
                    label = page.get_label() or ""
                except Exception:
                    label = ""
                text = page.get_text("text") or ""
                pages.append({"page": i + 1, "label": label, "text": text})
        return pages
    except Exception:
        pass
    if shutil.which("pdftotext"):
        src, tmp = extract._ascii_copy(path)
        try:
            code, out, _ = extract._run(["pdftotext", "-enc", "UTF-8", src, "-"], 45)
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        if code == 0:
            for i, t in enumerate(out.split("\f")):
                if t.strip():
                    pages.append({"page": i + 1, "label": "", "text": t})
    return pages


def page_labels(raw_pages, page_count):
    """Printed page numbers. Uses embedded PDF labels, else a constant offset between the PDF page index and
    a number that sits alone at the top or bottom of most pages. Returns {pdf_page: label} or {}."""
    labels = {p["page"]: p["label"] for p in raw_pages if p.get("label")}
    if labels and any(str(v) != str(k) for k, v in labels.items()):
        return {k: str(v) for k, v in labels.items()}
    votes = {}
    for p in raw_pages:
        lines = [l.strip() for l in p["text"].splitlines() if l.strip()]
        edge = lines[:3] + lines[-3:]
        seen = set()
        for l in edge:
            for m in re.finditer(r"(?:^|\s|-|·|\|)(\d{1,4})(?:\s*$|\s*[-·|])", l):
                if len(l) > 90 and not l.rstrip().endswith(m.group(1)):
                    continue
                off = int(m.group(1)) - p["page"]
                if off not in seen and -2 <= off <= 3000:
                    votes[off] = votes.get(off, 0) + 1
                    seen.add(off)
    if not votes or len(raw_pages) < 3:
        return {}
    off, n = max(votes.items(), key=lambda kv: kv[1])
    if off == 0 or n < max(3, 0.5 * len(raw_pages)):
        return {}
    return {i: str(i + off) for i in range(1, page_count + 1)}


# ---------------------------------------------------------------- metadata

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>{}|\\^`\]\[]+)", re.I)
ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.I)
MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"


def _clean_doi(d):
    d = d.strip().rstrip(".,;:)")
    d = re.sub(r"(\.g\d{3}|\.t\d{3}|\.s\d{3})$", "", d)  # PLOS figure/table/supplement DOIs
    return d


def _locate_line(doc, needle):
    """First paragraph id whose text contains the needle (normalized)."""
    if not needle:
        return None
    key = tn.compact(needle)
    if not key:
        return None
    for p in doc["paragraphs"]:
        if key in tn.compact(p["text"]):
            return p["pid"]
    return None


def _plausible_title(t):
    if not t or len(t) < 8 or len(t) > 300:
        return False
    if re.match(r"^\s*(keywords?|key words|abstract|摘\s*要|关键词|open\s*\S{0,3}\s*access|citation|received)\b",
                t, re.I):
        return False
    letters = sum(1 for c in t if c.isalpha())
    if letters < 0.6 * len(t.replace(" ", "")) or re.search(r"[\x00-\x08\x0b-\x1f]", t):
        return False
    if re.search(r"第\s*\d+\s*卷|\d+\s*卷\s*第?\s*\d+\s*期|vol\.\s*\d+|volume\s+\d+", t, re.I):
        return False
    if re.search(r"[\u4e00-\u9fff]{2,4}\s*[∗*]?\s*\d(?:,\d)*\s*[,，、]", t):  # a Chinese by-line with affiliations
        return False
    if re.fullmatch(r"(?i)plos\s+\w+|nature|science|cell|molecules|buildings|sensors|sustainability|"
                    r"scientific reports|elife|peerj", t.strip()):
        return False
    if not tn.is_cjk(t) and len(t.split()) < 2:
        return False
    low = t.lower()
    bad = ("microsoft word", ".doc", ".pdf", "untitled", "article", "manuscript", "title", "slide")
    return not any(low.strip() == b or low.startswith(b) for b in bad) and not DOI_RE.search(t)


NAME_TOKEN = re.compile(r"^[A-Z][A-Za-z'\u00C0-\u024F.-]+$")
NOT_NAME = re.compile(r"\b(university|department|institute|school|college|hospital|center|centre|laborator|"
                      r"academic|editor|abbreviation|correspond|e-?mail|received|accepted|published|copyright|"
                      r"funding|competing|citation|journal|vol\.|issue|abstract|keywords|introduction|and the|"
                      r"food|drug|administration|press|inc\.|ltd|foundation|google|research|lab\b|revised|version|"
                      r"preprint|draft|january|february|march|april|june|july|august|september|october|november|"
                      r"december|\bjan\b|\bfeb\b|\bmar\b|\bapr\b|\bjun\b|\bjul\b|\baug\b|\bsep\b|\boct\b|\bnov\b|"
                      r"\bdec\b|berkeley|\buc\b|corporation|microsoft|openai|deepmind|meta ai|collaboration)", re.I)


def _split_authors(line):
    """Author names from a by-line. Strips affiliation markers (digits, *, daggers, letters glued to names)."""
    if not line:
        return []
    s = tn.collapse(line)
    s = re.sub(r"[\*†‡§¶#✉⁎∗]+", " ", s)
    s = re.sub(r"(?<=[a-z\u4e00-\u9fff])\s?\d+(?:\s*,\s*\d+)*", " ", s)  # superscript affiliation numbers
    s = re.sub(r"\(\s*\d+\s*\)", " ", s)
    if tn.is_cjk(s):
        s = re.sub(r"(?<=[\u4e00-\u9fff])[ \u3000]+(?=[\u4e00-\u9fff])", "", s)
        parts = re.split(r"[，,、;；\s]+", s)
        stop = {"作者", "摘要", "关键词", "通讯作者", "单位", "中国", "北京", "上海", "重庆", "大学", "学院", "研究",
                "收稿日期", "基金项目", "引言", "前言"}
        return [p for p in parts if 2 <= len(p) <= 4 and all("\u4e00" <= c <= "\u9fff" for c in p)
                and p not in stop and not p.endswith(("大学", "学院", "研究所", "医院"))
                and not re.search("[第卷期年月日]", p)][:30]
    parts = re.split(r"\s*(?:,|;|\band\b|&)\s*", s)
    out = []
    for p in parts:
        p = re.sub(r"\s+[a-f](?:,[a-f])*$", "", p.strip())  # trailing affiliation letters
        p = re.sub(r"(?<=[a-z\u00e0-\u024f])(?:ID|[IVX]{1,3})$", "", p)  # ORCID icon or roman affiliation mark
        p = p.strip(" .,'’")
        words = p.split()
        if not (2 <= len(words) <= 5) or NOT_NAME.search(p):
            continue
        if any(re.fullmatch(r"[A-Z]{2,}|[IVX]+\.", w) for w in words):
            continue
        if sum(1 for w in words if NAME_TOKEN.match(w) or re.fullmatch(r"[A-Z]\.?", w)) < len(words):
            continue
        out.append(p)
    return out[:40]


def _year_candidates(text):
    out = []
    for pat, why in ((r"(?:published|publication date|available online|online)[^\n]{0,40}?\b((?:19|20)\d{2})\b",
                      "publication date"),
                     (r"\b(?:%s)[a-z]*\.?\s+\d{1,2},?\s+((?:19|20)\d{2})\b" % MONTHS, "dated line"),
                     (r"\b\d{1,2}\s+(?:%s)[a-z]*\.?\s+((?:19|20)\d{2})\b" % MONTHS, "dated line"),
                     (r"\(((?:19|20)\d{2})\)", "citation year"),
                     (r"©\s*((?:19|20)\d{2})", "copyright year"),
                     (r"copyright\s*(?:©)?\s*((?:19|20)\d{2})", "copyright year"),
                     (r"((?:19|20)\d{2})\s*年\s*\d{1,2}\s*月", "dated line"),
                     (r"((?:19|20)\d{2}),\s*\d+\s*\(\d+\)", "volume line")):
        for m in re.finditer(pat, text, re.I):
            out.append((m.group(1), why, m.group(0)))
    return out


def detect_metadata(doc, raw_pages, file_meta, path):
    """Bibliographic metadata with the place each value was found. Values the text does not support stay
    null; the agent can confirm or correct them in the draft's "source" object."""
    md = {"title": None, "authors": [], "year": None, "doi": None, "arxiv_id": None, "venue": None,
          "version": None, "publisher": None, "language": None, "url": None}
    found = {}
    first = "\n".join(p["text"] for p in raw_pages[:2])
    alltext = "\n".join(p["text"] for p in raw_pages)
    paras = doc.get("paragraphs", [])
    p1 = [p for p in paras if p["page"] == 1]

    # DOI: prefer the one repeated in running footers/headers, then page-1 context
    dois = {}
    for p in raw_pages:
        for m in DOI_RE.finditer(p["text"]):
            d = _clean_doi(m.group(1))
            if len(d) > 8:
                dois.setdefault(d.lower(), [d, 0, p["page"]])
                dois[d.lower()][1] += 1 if p["page"] <= 2 else 0.6
    for k in ("doi", "subject", "keywords"):
        v = str((file_meta or {}).get(k) or "")
        m = DOI_RE.search(v)
        if m:
            d = _clean_doi(m.group(1))
            dois.setdefault(d.lower(), [d, 0, 0])
            dois[d.lower()][1] += 2
    if dois:
        ranked = sorted(dois.values(), key=lambda v: (-v[1], v[2] or 99))
        best = ranked[0]
        if best[2] and best[2] <= 2 or best[1] >= 2:
            md["doi"] = best[0]
            found["doi"] = "PDF page %d" % best[2] if best[2] else "PDF metadata"
    m = ARXIV_RE.search(first) or ARXIV_RE.search(" ".join(str(s.get("text")) for s in
                                                          (file_meta or {}).get("side_stamps", [])))
    if m:
        md["arxiv_id"] = m.group(1) + (m.group(2) or "")
        found["arxiv_id"] = "page 1 arXiv stamp"
        md["arxiv_first_submitted"] = "20%s-%s" % (m.group(1)[:2], m.group(1)[2:4])
        if m.group(2):
            md["version"] = "arXiv preprint %s" % m.group(2)
            found["version"] = "arXiv identifier"

    # title: embedded metadata when it also appears on page 1, else the largest-font text on page 1
    mt = tn.collapse(str((file_meta or {}).get("title") or ""))
    if _plausible_title(mt) and tn.compact(mt)[:40] in tn.compact(first):
        md["title"] = mt
        found["title"] = "PDF metadata, matches page 1 [%s]" % (_locate_line(doc, mt[:60]) or "p1")
    else:
        cands = [p for p in p1 if p.get("max_size") and 8 <= len(p["text"]) <= 300
                 and not DOI_RE.search(p["text"]) and not re.search(r"https?://|©|copyright|journal|vol\.|"
                                                                    r"received|issn|open access", p["text"], re.I)]
        sizes = sorted({round(c["max_size"], 1) for c in cands}, reverse=True)
        for top in sizes[:4]:
            big = [c for c in cands if abs(c["max_size"] - top) <= 0.5]
            t = tn.collapse(" ".join(c["text"] for c in big[:2]))
            if not _plausible_title(t) and big:
                t = tn.collapse(big[0]["text"])
            t = re.sub(r"^(?:original\s+)?(?:research\s+)?(?:article|review|communication|letter|"
                       r"brief report)\s+(?=[A-Z])", "", t, flags=re.I)
            if _plausible_title(t):
                if t.upper() == t:
                    t = re.sub(r"\b([A-Z]+)- (?!AND\b|OR\b)([A-Z]+)\b", r"\1\2", t)
                md["title"] = t
                found["title"] = "largest type on page 1 [%s]" % big[0]["pid"]
                break
        if not md["title"] and not any(p.get("max_size") for p in p1):
            # plain text: the first short line that is not a sentence
            for p in p1[:3]:
                t = tn.collapse(p["text"])
                if (8 <= len(t) <= 250 and not t.endswith(".") and not DOI_RE.search(t) and _plausible_title(t)
                        and not ABSTRACT_MARK.match(t) and not extract.HEADING_RE.match(t)):
                    md["title"] = t
                    found["title"] = "first line of the text [%s]" % p["pid"]
                    break
    # authors: embedded metadata if it lists names, else the line under the title
    ma = str((file_meta or {}).get("author") or "")
    names = _split_authors(ma) if ma else []
    if names and all(tn.compact(n.split()[-1]) in tn.compact(first) for n in names[:3]):
        md["authors"] = names
        found["authors"] = "PDF metadata, names appear on page 1"
    else:
        title_pid = None
        if md["title"]:
            title_pid = _locate_line(doc, md["title"][:50])
        order = [p["pid"] for p in p1]
        start = order.index(title_pid) + 1 if title_pid in order else 0
        for p in p1[start:start + 6]:
            cand = [c for c in _split_authors(p["text"])
                    if not (md["title"] and tn.compact(c) in tn.compact(md["title"]))]
            if len(cand) >= 1 and len(" ".join(cand)) >= 0.45 * len(re.sub(r"[\d\s*,†‡§]", "", p["text"])):
                md["authors"] = cand
                found["authors"] = "by-line on page 1 [%s]" % p["pid"]
                break
        if not md["authors"] and raw_pages:
            # one name per line (arXiv/conference style): lines between the title and the abstract
            lines = [l.strip() for l in raw_pages[0]["text"].splitlines() if l.strip()]
            tkey = tn.compact(md["title"] or "")[:30]
            i0 = next((i for i, l in enumerate(lines) if tkey and tkey.startswith(tn.compact(l)[:20]) and
                       len(tn.compact(l)) >= 6), -1)
            names = []
            for l in lines[i0 + 1:i0 + 40]:
                if ABSTRACT_MARK.match(l) or re.match(r"^\s*(abstract|摘\s*要)", l, re.I):
                    break
                for chunk in re.split(r"\s{2,}|\t", l):
                    got = _split_authors(chunk)
                    if got and len(" ".join(got)) >= 0.6 * len(re.sub(r"[\d\s*,†‡§]", "", chunk)):
                        names += [g for g in got if g not in names and not (tkey and tn.compact(g) in
                                                                            tn.compact(md["title"] or ""))]
            if 1 <= len(names) <= 40:
                md["authors"] = names
                found["authors"] = "name lines under the title on page 1"
    # year
    years = _year_candidates(first)
    if md["doi"]:
        m = re.search(r"\.((?:19|20)\d{2})\.", md["doi"])
        if m:
            years.append((m.group(1), "DOI", md["doi"]))
    if years:
        rank = {"publication date": 0, "citation year": 1, "volume line": 1, "dated line": 2, "DOI": 2,
                "copyright year": 3}
        years.sort(key=lambda y: rank.get(y[1], 5))
        md["year"] = int(years[0][0])
        found["year"] = "%s: \"%s\"" % (years[0][1], tn.collapse(years[0][2])[:80])
    elif (file_meta or {}).get("creationDate"):
        m = re.search(r"((?:19|20)\d{2})", str(file_meta["creationDate"]))
        if m:
            md["year"] = int(m.group(1))
            found["year"] = "PDF creation date (weak; not printed in the paper)"
    # venue: citation line or journal header
    m = re.search(r"Citation:\s*(.{20,400}?)(?:\n\n|Received|Academic Editor|$)", first, re.S | re.I)
    if m:
        cit = tn.collapse(m.group(1))
        md["citation"] = cit
        vm = re.search(r"\)\s*[^.]{5,250}\.\s*([A-Z][A-Za-z .&]{2,60}?)\s+(\d+\s*\(\d+\)\s*:\s*[\w.-]+)", cit)
        if vm:
            md["venue"] = "%s %s" % (vm.group(1).strip(), vm.group(2).replace(" ", ""))
            found["venue"] = "citation line on page 1"
    if not md["venue"]:
        for line in [l.strip() for l in first.splitlines()[:14]]:
            vm = re.search(r"([A-Z][A-Za-z &]{3,60}|[\u4e00-\u9fff]{2,20})\s*,?\s*((?:19|20)\d{2})\s*,\s*(\d+)\s*\((\d+)\)", line)
            vm2 = re.search(r"((?:[A-Z][A-Za-z.&-]*\s+(?:(?:of|and|the|for|in|on|&)\s+)?){1,8}[A-Z][A-Za-z.&-]*)\s+"
                            r"(\d{1,4})\s*\((\d{1,3})\)\s*[:,]\s*([A-Za-z]?\d+(?:\s*[-–]\s*\d+)?)", line)
            if vm or vm2:
                md["venue"] = tn.collapse(vm.group(0) if vm else vm2.group(0))[:120]
                found["venue"] = "journal line on page 1"
                break
    if not md["version"]:
        if md["doi"] and md["venue"]:
            md["version"] = "published journal article (version of record); no revision number printed"
            found["version"] = "inferred from DOI and journal citation"
        elif re.search(r"\bpreprint\b|under review|submitted to", first, re.I):
            md["version"] = "preprint"
            found["version"] = "page 1 says preprint/under review"
    if md["doi"]:
        md["url"] = "https://doi.org/" + md["doi"]
    elif md["arxiv_id"]:
        md["url"] = "https://arxiv.org/abs/" + md["arxiv_id"]
    sample = " ".join(p["text"] for p in paras[:40])
    md["language"] = "zh" if len(re.findall("[\u4e00-\u9fff]", sample)) > 0.2 * max(1, len(sample)) else "en"
    return md, found


# ---------------------------------------------------------------- build sources

ABSTRACT_MARK = re.compile(r"^\s*(a\s*b\s*s\s*t\s*r\s*a\s*c\s*t|abstract|summary|摘\s*要)\s*[:：.]?\s*$", re.I)
ABSTRACT_INLINE = re.compile(r"^\s*(abstract|摘\s*要)\s*[:：.—-]", re.I)
ABSTRACT_SUB = re.compile(r"^\s*(background|objectives?|purpose|aims?|methods?(?: and findings)?|findings|results?|"
                          r"conclusions?|interpretation|significance|context|design|setting|participants|"
                          r"main outcome measures?|目的|方法|结果|结论)\s*[:：]?\s*$", re.I)


def label_abstract(doc):
    """Name the abstract region "Abstract" (with its structured sub-heading) instead of the first heading
    that happens to precede it, so a location such as 'Abstract — Conclusions' is accurate."""
    paras = doc.get("paragraphs") or []
    start = next((i for i, p in enumerate(paras) if p["page"] <= 2 and ABSTRACT_MARK.match(p["text"])), None)
    if start is None:
        start = next((i for i, p in enumerate(paras) if p["page"] <= 2 and ABSTRACT_INLINE.match(p["text"])), None)
    if start is None:
        return
    sub = None
    for j, p in enumerate(paras[start:]):
        t = p["text"].strip()
        if p["page"] > 2:
            break
        if j and re.match(r"^\s*(\d+\.?\s*)?(introduction|引言|前言|绪论)\b", t, re.I):
            break
        if j and p["kind"] == "heading" and not ABSTRACT_SUB.match(t) and not ABSTRACT_MARK.match(t):
            break
        if ABSTRACT_SUB.match(t) and p["kind"] in ("heading", "fragment"):
            sub = t.strip(" :：")
            p["kind"] = "heading"
        p["section"] = "Abstract" + (" — " + sub if sub else "")


def build_sources(materials, work_dir):
    sources = []
    for i, path in enumerate(materials, 1):
        sid = "S%d" % i
        doc = extract.build_document(sid, path, work_dir)
        label_abstract(doc)
        number_sections(doc)
        if os.path.splitext(path)[1].lower() == ".pdf":
            raw = raw_page_lines(path)
        else:
            raw = [{"page": p, "label": "", "text": "\n".join(x["text"] for x in doc["paragraphs"] if x["page"] == p)}
                   for p in sorted({x["page"] for x in doc["paragraphs"]})]
        labels = page_labels(raw, doc.get("page_count") or len(raw))
        md, found = detect_metadata(doc, raw, doc.get("file_metadata") or {}, path)
        doc["page_labels"] = labels
        doc["file"] = os.path.basename(path)
        doc["sha256"] = sha256_file(path)
        doc["bytes"] = os.path.getsize(path)
        doc["metadata"] = md
        doc["metadata_found_at"] = found
        sources.append(doc)
    return sources


# ---------------------------------------------------------------- task analysis and scope

QA_WORDS = re.compile(r"\b(questions?|answer|qa)\b|问题|回答|问答", re.I)
VERIFY_WORDS = re.compile(r"\b(verify|verification|verdicts?|fact[- ]check|check (?:each|the) (?:claim|assertion|"
                          r"statement)s?|supported|contradicted)\b|核验|核查|判定|验证", re.I)
SPLIT_WORDS = re.compile(r"\b(decompos\w*|split\w*|atomic|assertions?|claims?|nanopub\w*|extract\w*)\b|拆分|拆解|断言|"
                         r"抽取|提取", re.I)


def items_of(case):
    """Questions or statements supplied by the case: [{'id','text','kind'}]."""
    out = []
    known = [("questions", "question"), ("question", "question"), ("queries", "question"),
             ("assertions_to_check", "statement"), ("assertions_to_verify", "statement"),
             ("claims_to_check", "statement"), ("claims_to_verify", "statement"), ("statements_to_verify", "statement"),
             ("statements_to_check", "statement"), ("assertions", "statement"), ("claims", "statement"),
             ("statements", "statement"), ("items", None), ("问题", "question"), ("待核验断言", "statement"),
             ("断言", "statement"), ("待核验陈述", "statement")]
    for k, v in case.items():  # any other list of {id, text}-like objects
        if (k not in dict(known) and k not in ("output_contract", "material", "materials") and isinstance(v, list)
                and v and isinstance(v[0], dict) and any(x in v[0] for x in ("id", "qid", "claim_id"))):
            kind = "question" if re.search(r"quest|问", k, re.I) else "statement" if re.search(
                r"assert|claim|statement|verif|check|断言|核", k, re.I) else None
            if kind:
                known.append((k, kind))
    for key, kind in known:
        v = case.get(key)
        if not v:
            continue
        if isinstance(v, (str, dict)):
            v = [v]
        if not isinstance(v, list):
            continue
        for j, it in enumerate(v, 1):
            if isinstance(it, str):
                out.append({"id": ("Q%d" if kind == "question" else "C%d") % j, "text": it,
                            "kind": kind or "question"})
            elif isinstance(it, dict):
                iid = next((str(it[k]) for k in ("id", "qid", "question_id", "claim_id", "assertion_id", "编号")
                            if it.get(k) not in (None, "")), ("Q%d" if kind == "question" else "C%d") % j)
                txt = next((str(it[k]) for k in ("question", "text", "assertion", "claim", "statement", "content",
                                                 "问题", "断言", "内容") if it.get(k)), json.dumps(it, ensure_ascii=False))
                k2 = kind
                if k2 is None:
                    k2 = "statement" if any(k in it for k in ("assertion", "claim", "statement")) else "question"
                out.append({"id": iid, "text": txt, "kind": k2})
        if out:
            break
    return out


def task_type(case, task, items):
    t = str(case.get("task_type") or case.get("type") or "").lower()
    if any(k in t for k in ("qa", "question", "问答")):
        return "qa"
    if any(k in t for k in ("verif", "check", "核验", "核查")):
        return "verify"
    if any(k in t for k in ("decompos", "split", "assertion", "claim", "extract", "nanopub", "拆")):
        return "split"
    if items:
        return "verify" if all(i["kind"] == "statement" for i in items) else "qa"
    text = task + " " + json.dumps(case, ensure_ascii=False)[:2000]
    if VERIFY_WORDS.search(text):
        return "verify"
    if QA_WORDS.search(text) and not SPLIT_WORDS.search(task):
        return "qa"
    return "split"


PAGE_RE = re.compile(r"(?:\bpp?\.|\bpages?)\s*(\d{1,4})(?:\s*(?:-|–|—|to|~)\s*(\d{1,4}))?", re.I)
PAGE_ZH = re.compile(r"第\s*(\d{1,4})\s*(?:(?:-|–|—|~|至|到)\s*(\d{1,4})\s*)?页")
KNOWN_SECTIONS = ["abstract", "introduction", "background", "methods", "materials and methods", "results",
                  "discussion", "conclusion", "conclusions", "summary", "limitations", "related work",
                  "experiments", "evaluation", "findings", "摘要", "引言", "前言", "方法", "结果", "讨论", "结论", "总结"]


def scope_text(case, task):
    for k in ("scope", "section", "sections", "pages", "范围", "scope_note"):
        v = case.get(k)
        if v:
            return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    m = re.search(r"(?:in|from|of|within)\s+(the\s+(?:abstract|results?|discussion|conclusions?|introduction|"
                  r"methods?|section|subsection|paragraph|first|second|last).{0,400}?)(?:into|and bind|\.\s|$)",
                  task, re.I | re.S)
    if m:
        return tn.collapse(m.group(1))
    m = re.search(r"((?:摘要|结果|讨论|结论|第\s*\d+\s*页)[^。]{0,200})", task)
    return tn.collapse(m.group(1)) if m else ""


def _label_to_pdf(n, doc):
    labels = doc.get("page_labels") or {}
    count = doc.get("page_count") or 0
    if 1 <= n <= count:
        return n, None
    for k, v in labels.items():
        if str(v) == str(n):
            return int(k), "printed page %s = PDF page %s" % (n, k)
    return None, None


SEC_HEAD = re.compile(r"^\s*(\d{1,2}|[IVX]{1,5}(?=\.))((?:\.\d{1,2})*)\.?\s+([A-Z\u4e00-\u9fff][^\n]{2,})")
SEC_REF = re.compile(r"\b(?:sections?|sect\.|secs?\.|§)\s*((?:(?:\d{1,2}|[IVX]{1,5})(?:\.\d{1,2})*\s*"
                     r"(?:,|and|&|-|–|to)?\s*)+)", re.I)
SEC_ZH = re.compile(r"第\s*([一二三四五六七八九十\d]{1,3})\s*[章节部分]")
ZH_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11,
         "XII": 12}
SYNONYMS = [("abstract", "摘要"), ("introduction", "引言"), ("introduction", "前言"), ("methods", "方法"),
            ("results", "结果"), ("discussion", "讨论"), ("conclusions", "结论"), ("conclusion", "结论")]
TABLE_REF = re.compile(r"\b(table|tab\.|figure|fig\.|tabela|表|图)\s*([A-Z]?\d{1,3})", re.I)


def _num(tok):
    tok = tok.strip().rstrip(".")
    if tok.upper() in ROMAN:
        return str(ROMAN[tok.upper()])
    return tok


def number_sections(doc):
    """Give each paragraph the number of the numbered section it sits in ('4', '4.2'), from headings that
    start with a section number, even when extraction merged the heading with its first sub-heading."""
    cur_top, cur_full = None, None
    for p in doc.get("paragraphs") or []:
        t = p["text"].strip()
        m = SEC_HEAD.match(t)
        top = _num(m.group(1)) if m else None
        if not (m and top.isdigit() and int(top) <= 30 and p["kind"] in ("heading", "fragment", "body")
                and len(t) < 220 and not t.rstrip().endswith((".", "。"))
                and not re.match(r"^\d+\s+(?:department|school|university|college|institute|key lab)", t, re.I)):
            m = None
        if m:
            if cur_top is None or int(top) >= int(cur_top) or m.group(2):
                cur_top, cur_full = top, top + m.group(2)
                if p["kind"] != "heading" and len(t) < 160:
                    p["kind"] = "heading"
        if re.match(r"^\s*(references|bibliography|参考文献|acknowledg)", t, re.I):
            cur_top = cur_full = None
        if cur_top:
            p["secnum"] = cur_top
            p["secpath"] = cur_full


def _section_numbers(part):
    nums = []
    for m in SEC_REF.finditer(part):
        for a, b in re.findall(r"(\d{1,2}|[IVX]{1,5}\b)(?:\.\d+)*(?:\s*(?:-|–|to)\s*(\d{1,2}|[IVX]{1,5}\b))?",
                               m.group(1)):
            a, b = _num(a), _num(b) if b else ""
            if not a.isdigit() or (b and not b.isdigit()):
                continue
            lo, hi = int(a), int(b) if b else int(a)
            nums += [str(n) for n in range(lo, min(hi, lo + 10) + 1)]
    for m in SEC_ZH.finditer(part):
        v = m.group(1)
        nums.append(str(ZH_NUM.get(v, v)) if not v.isdigit() else v)
    return sorted(set(nums), key=int)


def resolve_scope(text, doc):
    """Requested blocks: [{'label','pages':[...],'sections':[...]}] from scope text. Empty list = whole paper."""
    if not text:
        return [], []
    notes = []
    blocks = []
    headings = sorted({p["section"] for p in doc["paragraphs"] if p.get("section")})
    # split the scope sentence into parts ("the Abstract (p. 1), the Results ... (p. 4), and the Discussion (pp. 6-7)")
    starts = r"(?=the\s|\w+\s*\(p|sections?\b|sect?\.|§|第|%s)" % "|".join(
        re.escape(s) for s in KNOWN_SECTIONS if not tn.is_cjk(s))
    parts = re.split(r";|,\s*(?:and\s+)?%s|\band\s+%s|、|；|，(?=\S*(?:第|摘要|结果|讨论))" % (starts, starts), text,
                     flags=re.I)
    for part in parts:
        part = (part or "").strip(" ,.")
        if not part:
            continue
        pages = []
        for m in list(PAGE_RE.finditer(part)) + list(PAGE_ZH.finditer(part)):
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else a
            for n in range(min(a, b), min(max(a, b), min(a, b) + 60) + 1):
                pdf, note = _label_to_pdf(n, doc)
                if pdf and pdf not in pages:
                    pages.append(pdf)
                if note and note not in notes:
                    notes.append(note)
        names = re.findall(r"['\"‘“]([^'\"’”]{3,80})['\"’”]", part)
        names += [n for n in re.findall(r"\(([^()]{6,100})\)", part) if not PAGE_RE.search(n) and
                  not re.fullmatch(r"\s*pp?\.?\s*[\d\s,–-]+", n)]
        low = part.lower()
        for s in KNOWN_SECTIONS:
            if re.search(r"(?<![a-z])" + re.escape(s) + r"(?![a-z])", low) and not any(s in n.lower() for n in names):
                names.append(s)
        for en, zh in SYNONYMS:
            if any(n.lower() == en for n in names) and zh not in names:
                names.append(zh)
            if zh in names and en not in [n.lower() for n in names]:
                names.append(en)
        secnums = _section_numbers(part)
        for kind, num in TABLE_REF.findall(part):
            head = r"(?:table|tab\.|tabela|表)" if kind.lower().startswith(("tab", "表")) else r"(?:figure|fig\.|图)"
            for p in doc["paragraphs"]:
                if re.match(r"^\s*%s\s*%s\b" % (head, re.escape(num)), p["text"], re.I) and p["page"] not in pages:
                    pages.append(p["page"])
                    break
        if not pages and not names and not secnums:
            continue
        blocks.append({"label": tn.collapse(re.sub(r"^(the|and)\s+", "", part, flags=re.I))[:120],
                       "pages": sorted(pages), "sections": names, "secnums": secnums})
    # match section names to headings found in the document
    for b in blocks:
        matched = []
        for name in b["sections"]:
            key = tn.compact(name)
            for h in headings:
                hk = tn.compact(h)
                if key and (key == hk or (len(key) > 4 and key in hk) or (len(hk) > 4 and hk in key)):
                    matched.append(h)
        # a named section that is a numbered heading ("4. Method for ...") gives its number
        for name in b["sections"]:
            key = tn.compact(name)
            if len(key) < 6:
                continue
            for p in doc["paragraphs"]:
                if p.get("secnum") and SEC_HEAD.match(p["text"]) and (key in tn.compact(p["text"]) or
                                                                      tn.compact(p["text"])[:40] in key):
                    if p["secnum"] not in b["secnums"]:
                        b["secnums"].append(p["secnum"])
                    break
        b["matched_sections"] = sorted(set(matched))
        if any(n.lower() in ("abstract", "摘要") for n in b["sections"]):
            # an abstract printed inline ("…发布日期…摘 要本文…") has no heading of its own
            b["extra_pids"] = [p["pid"] for p in doc["paragraphs"] if p["page"] <= 2 and p["kind"] != "reference"
                               and re.search(r"摘\s*要|\babstract\b|\bsummary\b", p["text"][:400], re.I)
                               and len(p["text"]) > 150]
        b["pids"] = block_pids(b, doc)
        b["derived_pages"] = sorted({p["page"] for p in doc["paragraphs"] if p["pid"] in set(b["pids"])})
        if not b["pids"]:
            notes.append("could not map \"%s\" to the text; read paper.md for it" % b["label"][:80])
    return blocks, notes


def block_pids(block, doc):
    """Paragraph ids inside one requested block: its pages, its numbered sections, and paragraphs under its
    named sections (when no pages are given)."""
    pids = []
    pages = set(block.get("pages") or [])
    secs = set(block.get("matched_sections") or [])
    nums = set(block.get("secnums") or [])
    extra = set(block.get("extra_pids") or [])
    for p in doc["paragraphs"]:
        if p["kind"] in ("reference",):
            continue
        if ((pages and p["page"] in pages) or (nums and p.get("secnum") in nums) or p["pid"] in extra
                or (not pages and not nums and p.get("section") in secs)):
            pids.append(p["pid"])
    return pids


# ---------------------------------------------------------------- reading files for the agent

def short_pid(pid, multi):
    return pid if multi else pid.split(":", 1)[-1]


def render_paragraph(p, multi):
    t = p["text"]
    if p["kind"] == "heading":
        t = "## " + t
    elif p["kind"] == "caption":
        t = "(caption) " + t
    elif p["kind"] == "fragment":
        t = "(fragment) " + t
    cont = ""
    if p.get("continues_from"):
        cont = " (continues %s)" % short_pid(p["continues_from"], multi)
    pid = short_pid(p["pid"], multi)
    line = "[%s]%s %s" % (pid, cont, t)
    if len(line) <= 1700:
        return line
    # the reader tool cuts lines at 2000 characters: continue long paragraphs on marked lines
    parts, cur = [], ""
    for s in tn.sentences(t) or [t]:
        while len(s) > 1500:
            parts.append(cur + s[:1500]) if cur else parts.append(s[:1500])
            cur, s = "", s[1500:]
        if len(cur) + len(s) + 1 > 1500 and cur:
            parts.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        parts.append(cur)
    out = ["[%s]%s %s" % (pid, cont, parts[0])]
    out += ["[%s cont.] %s" % (pid, x) for x in parts[1:]]
    return "\n".join(out)


def write_reading_files(sources, blocks_by_source, work_dir):
    """paper.md: full text without references. scope.md: only requested blocks. Returns stats."""
    multi = len(sources) > 1
    full, scope, stats = [], [], {}
    for doc in sources:
        labels = doc.get("page_labels") or {}
        head = "# %s: %s (%s pages; text: %s%s)" % (
            doc["source_id"], doc.get("file"), doc.get("page_count"), (doc.get("extraction") or {}).get("backend"),
            ", OCR" if (doc.get("extraction") or {}).get("ocr") else "")
        full.append(head)
        scope.append(head)
        blocks = blocks_by_source.get(doc["source_id"]) or []
        wanted = set()
        for b in blocks:
            wanted.update(block_pids(b, doc))
        page = None
        spage = None
        n_scope = 0
        for p in doc["paragraphs"]:
            if p["kind"] == "reference":
                continue
            line = render_paragraph(p, multi)
            if p["page"] != page:
                page = p["page"]
                lab = labels.get(page) or labels.get(str(page))
                full.append("\n=== PDF page %d%s ===" % (page, " (printed %s)" % lab if lab else ""))
            full.append(line)
            if wanted and p["pid"] in wanted:
                if p["page"] != spage:
                    spage = p["page"]
                    lab = labels.get(spage) or labels.get(str(spage))
                    scope.append("\n=== PDF page %d%s ===" % (spage, " (printed %s)" % lab if lab else ""))
                scope.append(line)
                n_scope += 1
        stats[doc["source_id"]] = {"scope_paragraphs": n_scope}
    paper = "\n".join(full) + "\n"
    with open(os.path.join(work_dir, "paper.md"), "w", encoding="utf-8") as f:
        f.write(paper)
    has_scope = any(v["scope_paragraphs"] for v in stats.values())
    if has_scope:
        with open(os.path.join(work_dir, "scope.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(scope) + "\n")
    return {"paper_bytes": len(paper.encode("utf-8")), "scope": has_scope,
            "scope_bytes": len(("\n".join(scope)).encode("utf-8")) if has_scope else 0, "per_source": stats}


def page_layout_text(path, page):
    """Layout-preserving text of one PDF page (tables keep their columns)."""
    if shutil.which("pdftotext"):
        src, tmp = extract._ascii_copy(path)
        try:
            code, out, _ = extract._run(["pdftotext", "-layout", "-enc", "UTF-8", "-f", str(page), "-l", str(page),
                                         src, "-"], 30)
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        if code == 0 and out.strip():
            return out
    try:
        import fitz
        with fitz.open(path) as doc:
            pg = doc[page - 1]
            words = pg.get_text("words")
            rows = {}
            for w in words:
                rows.setdefault(round(w[1] / 3), []).append(w)
            lines = []
            for _, ws in sorted(rows.items()):
                ws.sort(key=lambda w: w[0])
                line, x = "", 0
                for w in ws:
                    col = int(w[0] / 4.5)
                    line += " " * max(1, col - x) + w[4]
                    x = col + len(w[4])
                lines.append(line.rstrip())
            return "\n".join(lines)
    except Exception:
        return ""


def render_page_png(path, page, out_path, zoom=1.6):
    try:
        import fitz
        with fitz.open(path) as doc:
            doc[page - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom)).save(out_path)
        return out_path
    except Exception:
        pass
    if shutil.which("pdftoppm"):
        src, tmp = extract._ascii_copy(path)
        try:
            base = os.path.splitext(out_path)[0]
            code, _, _ = extract._run(["pdftoppm", "-r", "110", "-png", "-singlefile", "-f", str(page), "-l",
                                       str(page), src, base], 30)
            if code == 0 and os.path.isfile(base + ".png"):
                return base + ".png"
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
    return None


def tool_versions():
    out = {}
    try:
        import fitz
        out["pymupdf"] = getattr(fitz, "VersionBind", None) or getattr(fitz, "__version__", "")
    except Exception:
        pass
    for exe in ("pdftotext", "tesseract"):
        if shutil.which(exe):
            try:
                r = subprocess.run([exe, "-v"], capture_output=True, timeout=5)
                first = (r.stdout or r.stderr).decode("utf-8", "replace").splitlines()
                out[exe] = first[0].strip()[:60] if first else "present"
            except Exception:
                out[exe] = "present"
    return out
