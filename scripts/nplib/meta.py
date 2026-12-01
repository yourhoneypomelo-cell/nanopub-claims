"""Source metadata (title, authors, year, identifiers, version) with a recorded basis for every field.

Offline by design: values come from case.json, the file's embedded metadata or the first pages of the
material. Each field records where it was found (``case.json``, ``pdf_metadata`` or a paragraph id), so a
reviewer can check it. Fields that cannot be found stay null and are listed in ``missing``.
"""
import hashlib
import re

from . import textnorm as tn

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>,;]+[^\s\"'<>,;.)\]])", re.I)
ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.I)
ARXIV_OLD_RE = re.compile(r"arXiv:\s*([a-z\-]+(\.[A-Z]{2})?/\d{7})(v\d+)?", re.I)
PMID_RE = re.compile(r"\bPMID:?\s*(\d{6,9})\b")
PMCID_RE = re.compile(r"\b(PMC\d{5,9})\b")
ISBN_RE = re.compile(r"\bISBN[:\s]*([\d\-Xx]{10,17})")
YEAR_CUES = re.compile(r"(published( online)?|accepted|received|copyright|©|\(c\)|citation:|cite this|"
                       r"publication date|发表|出版)[^\n]{0,80}?\b((19|20)\d{2})\b", re.I)
VERSION_RE = re.compile(r"\b(version\s*(\d+(\.\d+)*)|v(\d+)\b(?=\s*\[)|preprint|accepted manuscript|"
                        r"author manuscript|version of record|corrected proof|erratum|correction)", re.I)

FIELDS = ["title", "authors", "year", "doi", "arxiv_id", "pmid", "pmcid", "venue", "version", "url", "publisher",
          "license"]

CASE_KEYS = {
    "title": ["title", "paper_title", "article_title", "source_title", "name"],
    "authors": ["authors", "author", "creators", "author_list"],
    "year": ["year", "publication_year", "date", "published", "pub_date", "publication_date"],
    "doi": ["doi", "DOI"],
    "arxiv_id": ["arxiv", "arxiv_id", "arXiv"],
    "pmid": ["pmid", "PMID"],
    "pmcid": ["pmcid", "PMCID"],
    "venue": ["journal", "venue", "container_title", "booktitle", "conference"],
    "version": ["version", "source_version", "paper_version"],
    "url": ["url", "link", "source_url", "landing_page"],
    "publisher": ["publisher"],
    "license": ["license", "licence"],
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _set(rec, field, value, basis, conf):
    if value in (None, "", [], {}):
        return
    if rec[field]["value"] in (None, "", []):
        rec[field] = {"value": value, "basis": basis, "confidence": conf}


def _case_lookup(obj, keys, depth=0):
    if depth > 4:
        return None
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and isinstance(obj[k], (str, int, list)) and obj[k] not in ("", []):
                return obj[k]
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and k.lower() in ("source", "paper", "article", "metadata", "material",
                                                               "materials", "bibliographic", "citation", "inputs",
                                                               "input", "document", "documents"):
                r = _case_lookup(v, keys, depth + 1)
                if r is not None:
                    return r
    elif isinstance(obj, list):
        for v in obj[:5]:
            r = _case_lookup(v, keys, depth + 1)
            if r is not None:
                return r
    return None


def _norm_authors(v):
    if isinstance(v, list):
        out = []
        for a in v:
            if isinstance(a, dict):
                name = a.get("name") or " ".join(x for x in [a.get("given"), a.get("family")] if x)
                if name:
                    out.append(name)
            elif a:
                out.append(str(a))
        return out
    parts = re.split(r";|\band\b|，|、|,(?=\s*[A-Z][a-z]+\s)", str(v))
    return [p.strip(" ,*") for p in parts if p.strip(" ,*")]


def _clean_author_line(line):
    line = re.sub(r"\{[^}]*\}@\S+|\S+@\S+|\(version \d+\)", " ", line, flags=re.I)
    line = re.sub(r"\b(microsoft|google|meta|university|institute|department|laboratory|college|school|"
                  r"corporation|inc\.?|ltd\.?|research)\b.*$", "", line, flags=re.I)
    line = re.sub(r"[\d*†‡§¶∗#]+(?=\s|,|$)", "", line)
    line = re.sub(r"\s*(\(|\[)?\s*(corresponding|equal contribution).*$", "", line, flags=re.I)
    if "," in line or " and " in line or ";" in line:
        names = re.split(r",\s*|\s+and\s+|;\s*", line)
    else:
        words = line.split()
        names, cur = [], []
        for w in words:
            cur.append(w)
            if len(cur) >= 2 and not re.match(r"^([A-Z]\.|[A-Z]\.-?[A-Z]\.|van|von|de|der|da|di|le|la)$", w):
                names.append(" ".join(cur)); cur = []
        if cur:
            names.append(" ".join(cur))
    names = [n.strip(" .*") for n in names if n.strip(" .*")]
    good = [n for n in names if 1 < len(n.split()) <= 5 and re.match(r"^[A-ZÀ-ɏ]", n)
            and not re.search(r"(univ|institut|depart|laborator|college|school|@|\bthe\b|http|github)", n, re.I)]
    return good


def guess(doc, case=None, case_entry=None):
    rec = {f: {"value": None, "basis": None, "confidence": None} for f in FIELDS}
    # 1) case.json supplied metadata wins: it is the organiser's statement about the material.
    for src, label in ((case_entry, "case.json(material)"), (case, "case.json")):
        if not src:
            continue
        for field, keys in CASE_KEYS.items():
            v = _case_lookup(src, keys)
            if v is None:
                continue
            if field == "authors":
                v = _norm_authors(v)
            if field == "year":
                m = re.search(r"(19|20)\d{2}", str(v))
                v = int(m.group(0)) if m else None
            if field == "title" and (not isinstance(v, str) or len(v) < (4 if tn.is_cjk(v) else 8)):
                continue
            _set(rec, field, v, label, "high")
    meta = doc.get("file_metadata") or {}
    paras = doc.get("paragraphs") or []
    front = [p for p in paras if p["page"] <= 2][:60]
    first_page = [p for p in paras if p["page"] == 1]
    # 2) identifiers in the text of the first pages
    for p in front + paras[-40:]:
        t = re.sub(r"(10\.\d{4,9}/\S*?[./-])\s+(?=[a-z0-9])", lambda g: g.group(1), tn.clean(p["text"]))
        m = DOI_RE.search(t)
        if m and p["kind"] != "reference" and (p["page"] <= 2 or not re.search(r"\(\d{4}\)|et al", t)):
            _set(rec, "doi", m.group(1).rstrip("."), p["pid"], "high" if p["page"] <= 2 else "medium")
        m = ARXIV_RE.search(t) or ARXIV_OLD_RE.search(t)
        if m and p["page"] <= 2:
            _set(rec, "arxiv_id", m.group(1), p["pid"], "high")
            if m.group(m.lastindex) and m.group(m.lastindex).lower().startswith("v"):
                _set(rec, "version", "arXiv " + m.group(m.lastindex), p["pid"], "high")
            ym = re.search(r"\b\d{1,2} [A-Z][a-z]{2} ((19|20)\d{2})\b", t)
            if ym:
                _set(rec, "year", int(ym.group(1)), p["pid"] + " (arXiv stamp date)", "medium")
        m = PMID_RE.search(t)
        if m and p["page"] <= 2:
            _set(rec, "pmid", m.group(1), p["pid"], "high")
        m = PMCID_RE.search(t)
        if m and p["page"] <= 2:
            _set(rec, "pmcid", m.group(1), p["pid"], "high")
        m = re.search(r"https?://[^\s]+", t)
        if m and p["page"] == 1 and "doi.org" in m.group(0):
            _set(rec, "url", m.group(0).rstrip(".,)"), p["pid"], "high")
    # 3) embedded PDF metadata
    mt = re.sub(r"#_#x([0-9A-Fa-f]{4});?", lambda m: chr(int(m.group(1), 16)), (meta.get("title") or "").strip())
    if mt and len(mt) > 10 and not re.search(r"(untitled|microsoft word|\.docx?$|\.pdf$|^doi)", mt, re.I):
        _set(rec, "title", tn.collapse(mt), "pdf_metadata", "medium")
    ma = re.sub(r"#_#x([0-9A-Fa-f]{4});?", lambda m: chr(int(m.group(1), 16)), (meta.get("author") or "").strip())
    ma = re.sub(r"&#x([0-9A-Fa-f]+);", lambda m: chr(int(m.group(1), 16)), ma)
    if ma and len(ma) > 3:
        _set(rec, "authors", [a for a in _norm_authors(ma) if len(a) > 1], "pdf_metadata", "medium")
    # 4) first-page heuristics: title is the first long non-banner line, authors follow it
    if first_page:
        cands = [p for p in first_page[:8] if p["kind"] in ("body", "heading", "fragment")
                 and 4 <= tn.word_count(p["text"]) <= 40
                 and not re.search(r"(arxiv|journal|vol\.|issn|doi|open access|research article|received|"
                                   r"citation|copyright|preprint|conference|proceedings|http)", p["text"], re.I)]
        if cands:
            t = re.sub(r"^(research article|original article|article|letter|review)\s+", "",
                       tn.collapse(cands[0]["text"]), flags=re.I)
            t = re.sub(r"([A-Za-z])- (?=[A-Za-z])", lambda g: g.group(1), t)
            _set(rec, "title", t, cands[0]["pid"], "low")
            idx = first_page.index(cands[0])
            for p in first_page[idx + 1: idx + 4]:
                if p["kind"] == "heading":
                    break
                names = _clean_author_line(tn.collapse(p["text"]))
                if len(names) >= 1:
                    _set(rec, "authors", names, p["pid"], "low")
                    break
    for p in front:
        m = YEAR_CUES.search(tn.clean(p["text"]))
        if m:
            _set(rec, "year", int(m.group(3)), p["pid"], "medium")
            break
        m = re.search(r"citation:.*?\(((19|20)\d{2})\)", p["text"], re.I)
        if m:
            _set(rec, "year", int(m.group(1)), p["pid"], "high")
            break
    for p in front:
        m = re.search(r"citation:\s*(.+?)\.\s*(\(?(19|20)\d{2}\)?)\s*(.+?)\.\s*([A-Z][^.]{2,80})\s+\d", p["text"],
                      re.I)
        if m:
            _set(rec, "venue", m.group(5).strip(), p["pid"], "medium")
            break
    for p in front:
        m = VERSION_RE.search(p["text"])
        if m:
            _set(rec, "version", tn.collapse(m.group(0)), p["pid"], "medium")
            break
        m = re.search(r"(creative commons|CC[- ]BY[- A-Z0-9.]*)", p["text"], re.I)
        if m:
            _set(rec, "license", tn.collapse(m.group(0)), p["pid"], "medium")
    if rec["doi"]["value"] and not rec["url"]["value"]:
        _set(rec, "url", "https://doi.org/" + rec["doi"]["value"], "derived_from_doi", "high")
    if rec["arxiv_id"]["value"] and not rec["url"]["value"]:
        v = rec["version"]["value"] or ""
        vm = re.search(r"v\d+", v)
        _set(rec, "url", "https://arxiv.org/abs/" + rec["arxiv_id"]["value"] + (vm.group(0) if vm else ""),
             "derived_from_arxiv_id", "high")
    return rec


def flatten(rec):
    return {k: v["value"] for k, v in rec.items()}


def missing(rec, required=("title", "authors", "year")):
    out = [f for f in required if not rec[f]["value"]]
    if not any(rec[f]["value"] for f in ("doi", "arxiv_id", "pmid", "pmcid", "url")):
        out.append("identifier(doi/arxiv/pmid/url)")
    return out


def source_iri(rec, sha):
    v = flatten(rec)
    if v.get("doi"):
        return "https://doi.org/" + v["doi"]
    if v.get("arxiv_id"):
        return "https://arxiv.org/abs/" + v["arxiv_id"]
    if v.get("pmid"):
        return "https://pubmed.ncbi.nlm.nih.gov/" + v["pmid"]
    if v.get("url"):
        return v["url"]
    return "urn:sha256:" + sha
