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
VERSION_RE = re.compile(
    r"^(version\s*:?\s*\d+(?:\.\d+)*|v\d+(?=\s*\[)|preprint|accepted manuscript|"
    r"author manuscript|version of record|corrected proof|erratum|correction)(?=\s*(?:[.:(\[]|$))", re.I
)
SELF_CITATION_RE = re.compile(r"^(?:citation|cite this article|cite as)\s*:", re.I)
PUBLICATION_HISTORY_RE = re.compile(r"^(?:received|accepted|revised|published(?: online)?|publication date)\s*:", re.I)
PUBLICATION_DATE_RE = re.compile(r"\b(?:published(?: online)?|publication date)\s*:[^:]{0,45}?\b((?:19|20)\d{2})\b", re.I)
CONFERENCE_HEADER_RE = re.compile(
    r"^(?:published|presented)\s+as\s+(?:an?\s+)?(?:conference|workshop|symposium)\s+paper\s+"
    r"at\s+(.{3,100}?)\s+((?:19|20)\d{2})\b", re.I
)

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


def _join_doi(text):
    return re.sub(r"(10\.\d{4,9}/\S*?[./-])\s+(?=[a-z0-9])", r"\1", tn.clean(text))


def _published_version(rec, first_page, embedded_title):
    """Recover publication state only when this source identifies itself and dates publication."""
    doi = rec["doi"]["value"]
    if rec["version"]["value"] is not None or rec["arxiv_id"]["value"] or not doi:
        return
    title = rec["title"]
    independent_title = title["value"] if title["basis"] != "citation line" else embedded_title
    name = tn.compact(independent_title)
    if len(name) < 12:
        return
    front_matter = [(row["pid"], tn.collapse(_join_doi(row["text"])))
                    for row in first_page if row["page"] == 1 and row["kind"] != "reference"]
    dates = {}
    for pid, text in front_matter:
        date = PUBLICATION_DATE_RE.search(text) if PUBLICATION_HISTORY_RE.match(text) else None
        if date:
            dates.setdefault(date[1], pid)
    for pid, text in front_matter:
        if not SELF_CITATION_RE.match(text):
            continue
        cited_doi = DOI_RE.search(text)
        if not cited_doi or cited_doi[1].casefold() != doi.casefold():
            continue
        prefix = text[:cited_doi.start()]
        year = re.search(r"\(((?:19|20)\d{2})\)", prefix)
        if not year or year[1] not in dates:
            continue
        cited_title = prefix[year.end():]
        if any(tn.compact(cited_title[:end.start()]) == name for end in re.finditer(r"\.\s+", cited_title)):
            _set(rec, "version", "Published article (revision not stated)",
                 "%s (matching title and DOI); %s (publication date)" % (pid, dates[year[1]]), "medium")
            return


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
    elif isinstance(obj, list) and len(obj) == 1:
        # The caller must select an entry before reading bibliographic data from a multi-source list.
        return _case_lookup(obj[0], keys, depth + 1)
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
    line = re.sub(r"[\d*†‡§¶∗#☯✉]+(?=\s|,|$)", "", line)
    line = re.sub(r"\s{2,}.*$", "", line) if re.search(r"\S\s{3,}\S", line) else line
    line = re.sub(r"^(email|e-mail|correspondence|edited by|reviewed by)\s*:.*$", "", line, flags=re.I)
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
    names = [re.sub(r"(?<=[a-zà-ɏ])ID$", "", n.strip(" .*")) for n in names if n.strip(" .*")]
    names = [n for n in names if not re.search(r"\b(originally|published|revised|received|accepted|version|"
                                              r"preprint|submitted|draft|copyright|department|university|"
                                              r"going|where|what|how|why|edited|reviewed|framework|full|"
                                              r"author|authors|open|access|review|article|on|in|of|the|for|"
                                              r"group|interaction|technology|january|february|march|april|may|"
                                              r"june|july|august|september|october|november|december)\b",
                                              n, re.I)]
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
    stamps = [{"pid": "%s:p%d.stamp" % (doc.get("source_id", "S1"), st["page"]), "page": st["page"], "kind": "body",
               "text": st["text"]} for st in (meta.get("side_stamps") or [])]
    stamps += [{"pid": "%s:p1.header" % doc.get("source_id", "S1"), "page": 1, "kind": "body", "text": t}
               for t in (meta.get("page1_lines") or [])]
    for p in stamps + front + paras[-40:]:
        t = _join_doi(p["text"])
        m = DOI_RE.search(t)
        if m and p["kind"] != "reference" and (p["page"] <= 2 or not re.search(r"\(\d{4}\)|et al", t)):
            doi = re.sub(r"\.(t|g|s|e)\d{3}$", "", m.group(1).rstrip("."))  # PLOS table/figure DOIs
            _set(rec, "doi", doi, p["pid"], "high" if p["page"] <= 2 else "medium")
        m = ARXIV_RE.search(t) or ARXIV_OLD_RE.search(t)
        if m and p["page"] <= 2:
            _set(rec, "arxiv_id", m.group(1), p["pid"], "high")
            if m.group(m.lastindex) and m.group(m.lastindex).lower().startswith("v"):
                version = "arXiv " + m.group(m.lastindex)
                date = re.match(r"\s*(?:\[[^\]\r\n]+\]\s*)?(\d{1,2} [A-Z][a-z]{2} (?:19|20)\d{2})\b",
                                t[m.end():])
                if date:
                    version += " (" + date[1] + ")"
                _set(rec, "version", version, p["pid"], "high")
            if re.match(r"\d{4}\.", m.group(1)):
                yy = int(m.group(1)[:2])
                _set(rec, "year", 2000 + yy, p["pid"] + " (arXiv id %s: first submitted 20%02d)" % (m.group(1), yy),
                     "medium")
        m = PMID_RE.search(t)
        if m and p["page"] <= 2:
            _set(rec, "pmid", m.group(1), p["pid"], "high")
        m = PMCID_RE.search(t)
        if m and p["page"] <= 2:
            _set(rec, "pmcid", m.group(1), p["pid"], "high")
        m = re.search(r"https?://[^\s]+", t)
        if m and p["page"] == 1 and "doi.org" in m.group(0):
            _set(rec, "url", m.group(0).rstrip(".,)"), p["pid"], "high")
    # 3) "Citation:" line (PLOS, eLife, many OA journals): authors (year) title. venue
    for p in front:
        t = tn.collapse(p["text"])
        m = re.search(r"(?:citation|cite this article|cite as):\s*(.+?)\s*\(((?:19|20)\d{2})\)\.?\s*(.+?)\.\s+"
                      r"([A-Z][A-Za-z .&]{2,60}?)\s+\d", t, re.I)
        if m:
            _set(rec, "year", int(m.group(2)), p["pid"] + " (citation line)", "high")
            _set(rec, "venue", m.group(4).strip(), p["pid"] + " (citation line)", "high")
            rec.setdefault("_citation_title", m.group(3))
            rec.setdefault("_citation_authors", m.group(1))
            break
    # 4) page-1 typography: the title is the block with the largest font; authors sit between it and the abstract
    fp = [p for p in first_page if p.get("max_size")]
    if fp:
        # journal banners ("PLOS CLIMATE", "RESEARCH ARTICLE") are large but are not titles: drop all-caps
        # blocks of 1-3 words and blocks that are only a journal or section name
        banner = re.compile(r"^(plos|nature|science|cell|elife|peerj|frontiers|bmc|mdpi|ieee|acs|research article|"
                            r"original article|review article|letter|essay|perspective|open access)\b[\w ]{0,25}$",
                            re.I)
        cands = [p for p in fp[:25] if 2 <= tn.word_count(p["text"]) <= 40
                 and not re.search(r"(arxiv:|journal|vol\.|issn|doi\.org|open access|received|copyright|"
                                   r"preprint|proceedings|http|provided proper attribution|licen[cs]e)",
                                   p["text"], re.I)
                 and not banner.match(tn.collapse(p["text"]))
                 and not (tn.collapse(p["text"]).isupper() and tn.word_count(p["text"]) <= 3)]
        if cands:
            top = max(cands, key=lambda p: (p["max_size"], -fp.index(p)))
            body_sizes = [p.get("size") for p in fp if p.get("size")]
            common = max(set(body_sizes), key=body_sizes.count) if body_sizes else 0
            if top["max_size"] >= common + 1.5:
                t = re.sub(r"^(research article|original article|article|letter|review|essay)\s+", "",
                           tn.collapse(top["text"]), flags=re.I)
                t = re.sub(r"([A-Za-z])- (?=[A-Za-z])", lambda g: g.group(1), t)
                t = re.sub(r"([A-Z]{2,}) - ([A-Z]{2,})", lambda g: g.group(1) + g.group(2), t)
                _set(rec, "title", t, top["pid"] + " (largest font on page 1)", "high")
                i0 = first_page.index(top)
                names = []
                for p in first_page[i0 + 1: i0 + 16]:
                    flat = re.sub(r"\s+", "", p["text"]).lower()
                    if p["kind"] == "heading" or re.match(r"^\s*(abstract|summary|keywords|introduction|"
                                                          r"摘要)\b", p["text"], re.I) or flat in (
                            "abstract", "summary", "keywords", "introduction"):
                        break
                    if p.get("max_size") and p["max_size"] >= top["max_size"] - 0.1:
                        continue
                    first_line = tn.collapse(p["text"].split("\n")[0] if "\n" in p["text"] else p["text"])
                    got = _clean_author_line(first_line)
                    if got:
                        names += [n for n in got if n not in names]
                    elif names and tn.word_count(p["text"]) > 25:
                        break
                # authors may also sit in side-by-side blocks below the title that come later in reading
                # order (ACL/IEEE two-column first pages): take short blocks between title and abstract by y
                tb = top.get("bbox")
                abs_y = min([p["bbox"][1] for p in first_page if p.get("bbox") and re.match(
                    r"^\s*(abstract|摘\s*要)\b", p["text"], re.I)] or [10 ** 6])
                if tb:
                    for p in first_page:
                        bb = p.get("bbox")
                        if not bb or p is top or bb[1] <= tb[3] - 1 or bb[1] >= abs_y or tn.word_count(p["text"]) > 40:
                            continue
                        raw = tn.collapse(p["text"])
                        # only blocks shaped like an author entry: name + affiliation/email, no sentence prose
                        if not re.search(r"@|universit|institut|department|laborator|school|college|research|"
                                         r"centre|center|\d\s*,|\*|∗|†", raw, re.I):
                            continue
                        if re.search(r"[a-z]{3,}\s+[a-z]{3,}\s+[a-z]{3,}\s+[a-z]{3,}", raw.split("@")[0]) and \
                                not re.search(r"universit|institut|department", raw, re.I):
                            continue
                        got = _clean_author_line(tn.collapse(p["text"].split("\n")[0]))
                        names += [n for n in got if n not in names]
                if names:
                    _set(rec, "authors", names, "%s..%s (blocks after title)" % (top["pid"], first_page[
                        min(len(first_page) - 1, i0 + 1)]["pid"]), "medium")
    if rec.get("_citation_authors") and not rec["authors"]["value"]:
        ma0 = re.sub(r"#_#x([0-9A-Fa-f]{4});?", lambda m: chr(int(m.group(1), 16)), (meta.get("author") or "").strip())
        full = [a for a in _norm_authors(ma0) if len(a) > 1] if ma0 and not re.search(r"\d", ma0) else []
        cit = [a.strip() for a in re.split(r",\s*", rec["_citation_authors"]) if a.strip() and a.strip() != "et al."]
        # the citation line abbreviates and truncates ("et al."): prefer full names from the PDF metadata
        # when their surnames match the citation line's
        if full and cit and all(any(c.split()[0].lower() in f.lower() for f in full) for c in cit):
            _set(rec, "authors", full, "pdf_metadata (surnames confirmed by citation line)", "high")
        else:
            _set(rec, "authors", cit, "citation line (abbreviated names%s)" % (
                "; list truncated with et al." if "et al" in rec["_citation_authors"] else ""), "medium")
    if rec.get("_citation_title") and not rec["title"]["value"]:
        _set(rec, "title", rec["_citation_title"], "citation line", "medium")
    rec.pop("_citation_title", None)
    rec.pop("_citation_authors", None)
    # 5) embedded PDF metadata, only if it looks like a real title / real person names
    mt = re.sub(r"#_#x([0-9A-Fa-f]{4});?", lambda m: chr(int(m.group(1), 16)), (meta.get("title") or "").strip())
    embedded_title = None
    if len(mt) > 10 and (" " in mt or tn.is_cjk(mt)) and not re.search(
            r"(untitled|microsoft word|\.(docx?|pdf|indd|qxd|tex|dvi|ps)$|^doi|^\S+_\S+$)", mt, re.I):
        title = embedded_title = tn.collapse(mt)
        corroboration = next((p["pid"] for p in stamps + first_page[:15]
                              if p["page"] == 1 and tn.compact(p["text"]) == tn.compact(title)), None)
        guessed_title = rec["title"]["value"]
        repairs_word_boundaries = (
            guessed_title and tn.compact(guessed_title) == tn.compact(title)
            and tn.word_count(title) > tn.word_count(guessed_title)
        )
        if (corroboration and (tn.is_cjk(title) or repairs_word_boundaries)
                and not str(rec["title"]["basis"]).startswith("case.json")):
            rec["title"] = {"value": title, "basis": "pdf_metadata (confirmed at %s)" % corroboration,
                            "confidence": "high"}
        else:
            _set(rec, "title", title, "pdf_metadata", "medium")
    ma = re.sub(r"#_#x([0-9A-Fa-f]{4});?", lambda m: chr(int(m.group(1), 16)), (meta.get("author") or "").strip())
    ma = re.sub(r"&#x([0-9A-Fa-f]+);", lambda m: chr(int(m.group(1), 16)), ma)
    if ma and len(ma) > 3 and re.search(r"[A-Za-z]+\s+[A-Za-z]", ma) and not re.search(r"\d", ma):
        embedded = [a for a in _norm_authors(ma) if len(a) > 1]
        guessed = rec["authors"]["value"] or []
        if (guessed and embedded != guessed and len(embedded) >= len(guessed)
                and not str(rec["authors"]["basis"]).startswith("case.json")
                and all(any(a == name or name.startswith(a + " ") for name in embedded) for a in guessed)):
            first_lines = [tn.collapse(p["text"]) for p in stamps + first_page[:20] if p["page"] == 1]
            if all(any(re.search(r"(?<!\w)" + re.escape(tn.collapse(author)) + r"(?!\w)", line, re.I)
                       for line in first_lines) for author in embedded):
                rec["authors"] = {"value": embedded, "basis": "pdf_metadata (full names confirmed on page 1)",
                                  "confidence": "high"}
        _set(rec, "authors", embedded, "pdf_metadata", "medium")
    # 6) older first-page heuristic for non-PDF material: first long non-banner line, authors follow it
    if first_page and not fp:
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
    for p in stamps:
        conference = CONFERENCE_HEADER_RE.match(tn.collapse(p["text"]))
        if conference:
            _set(rec, "venue", "%s %s" % conference.groups(), p["pid"] + " (page-1 header)", "high")
            _set(rec, "year", int(conference[2]), p["pid"] + " (page-1 header)", "high")
        m = re.search(r"(proceedings of [^,]{5,160}?|conference|workshop|symposium)[^.]{0,200}?\b((?:19|20)\d{2})\b",
                      p["text"], re.I) or re.search(r"(©|\(c\)|c⃝|copyright)\s*((?:19|20)\d{2})", p["text"], re.I)
        if m:
            _set(rec, "year", int(m.group(2)), p["pid"] + " (page-1 header)", "high")
            vm = re.search(r"proceedings of (the )?(.{5,140}?)(,| pages|\d{4})", p["text"], re.I)
            if vm:
                _set(rec, "venue", tn.collapse(vm.group(2)).strip(" ,"), p["pid"] + " (page-1 header)", "medium")
            break
    for p in front:
        # cues must head a short front-matter line ("Published: ...", "© 2019 ..."), not occur in body prose
        if p.get("kind") == "body" and tn.word_count(p["text"]) > 40:
            continue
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
    for p in stamps + first_page:
        if p["page"] != 1 or p["kind"] == "reference":
            continue
        m = VERSION_RE.match(tn.collapse(p["text"]))
        if m:
            _set(rec, "version", m.group(0), p["pid"], "medium")
            break
    _published_version(rec, first_page + stamps, embedded_title)
    for p in front:
        m = re.search(r"(creative commons|CC[- ]BY[- A-Z0-9.]*)", p["text"], re.I)
        if m:
            _set(rec, "license", tn.collapse(m.group(0)), p["pid"], "medium")
    if rec["doi"]["value"] and not rec["url"]["value"]:
        _set(rec, "url", "https://doi.org/" + rec["doi"]["value"], "derived_from_doi", "high")
    if rec["arxiv_id"]["value"] and not rec["url"]["value"]:
        v = str(rec["version"]["value"] or "")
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
