"""Exports built from one quad model: nanopublication TriG, JSON-LD, CSV, a Markdown report and
highlighted evidence pages.

Each nanopublication has the four standard graphs (http://www.nanopub.org/nschema#): Head, assertion
(a subject-predicate-object triple plus the AIDA sentence), provenance (W3C Web Annotation quote and page
selectors pointing at the source file or DOI) and pubinfo (creation, creator, license, confidence).
"""
import csv
import hashlib
import io
import json
import os
import re
from urllib.parse import quote as urlquote

NS = {
    "np": "http://www.nanopub.org/nschema#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "prov": "http://www.w3.org/ns/prov#",
    "dct": "http://purl.org/dc/terms/",
    "oa": "http://www.w3.org/ns/oa#",
    "npx": "http://purl.org/nanopub/x/",
    "hycl": "http://purl.org/petapico/o/hycl#",
    "fabio": "http://purl.org/spar/fabio/",
    "bibo": "http://purl.org/ontology/bibo/",
    "cito": "http://purl.org/spar/cito/",
    "schema": "https://schema.org/",
    "npc": "https://w3id.org/nanopub-claims/schema#",
}
BASE = "https://w3id.org/nanopub-claims/"
TOOL = "https://github.com/yourhoneypomelo-cell/nanopub-claims"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"


def slug(s, n=48):
    t = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", str(s or "")).strip("-").lower()
    return (t[:n].strip("-") or "x")


def np_iri(case_id, a):
    h = hashlib.sha256(json.dumps([case_id, a["id"], a["text"], [e["quote"] for e in a["evidence"]]],
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    return "%s%s/%s-%s" % (BASE, slug(case_id, 60), a["id"], h)


def entity_iri(case_id, label):
    h = hashlib.sha1((label or "").encode("utf-8")).hexdigest()[:8]
    return "%s%s/entity/%s-%s" % (BASE, slug(case_id, 60), slug(label, 40), h)


def source_iri(src):
    if src.get("doi"):
        return "https://doi.org/" + src["doi"]
    if src.get("arxiv_id"):
        return "https://arxiv.org/abs/" + src["arxiv_id"]
    return "urn:sha256:" + (src.get("sha256") or "unknown")


def lang_of(s):
    return "zh" if re.search("[\u4e00-\u9fff]", s or "") else "en"


# ---------------------------------------------------------------- quad model

def I(u):
    return ("iri", u)


def L(v, lang=None, dt=None):
    return ("lit", "" if v is None else str(v), lang, dt)


def info_graph(npi):
    return npi + "/pubinfo"


def nanopub_quads(result, a, created, vocab):
    case = result["case_id"]
    npi = a["np_id"]
    head, asr, prov, info = npi + "/Head", npi + "/assertion", npi + "/provenance", npi + "/pubinfo"
    src = result["sources_by_id"].get(a["evidence"][0]["source_id"]) if a["evidence"] else None
    src = src or (result["sources"][0] if result["sources"] else {})
    siri = source_iri(src)
    pdef = (vocab.get("predicates") or {}).get(a["predicate"]) or {}
    pred = pdef.get("iri") or (vocab.get("base_iri", BASE + "predicate/") + a["predicate"])
    s_iri, o_iri = entity_iri(case, a["subject"]), entity_iri(case, a["object"])
    stmt = npi + "/statement"
    q = []
    q += [(head, npi, NS["rdf"] + "type", I(NS["np"] + "Nanopublication")),
          (head, npi, NS["np"] + "hasAssertion", I(asr)),
          (head, npi, NS["np"] + "hasProvenance", I(prov)),
          (head, npi, NS["np"] + "hasPublicationInfo", I(info))]
    lg = lang_of(a["text"])
    q += [(asr, s_iri, pred, I(o_iri)),
          (asr, s_iri, NS["rdfs"] + "label", L(a["subject"], lang_of(a["subject"]))),
          (asr, o_iri, NS["rdfs"] + "label", L(a["object"], lang_of(a["object"]))),
          (asr, stmt, NS["rdf"] + "type", I(NS["hycl"] + "AIDA-Sentence")),
          (asr, stmt, NS["rdfs"] + "label", L(a["text"], lg)),
          (asr, stmt, NS["rdf"] + "subject", I(s_iri)),
          (asr, stmt, NS["rdf"] + "predicate", I(pred)),
          (asr, stmt, NS["rdf"] + "object", I(o_iri))]
    if a.get("relation_text"):
        q.append((asr, stmt, NS["npc"] + "relationText", L(a["relation_text"], lang_of(a["relation_text"]))))
    for other in a.get("same_as") or []:
        q.append((info_graph(npi), npi, NS["npc"] + "sameFindingAs", L(other)))
    for k, v in (a.get("qualifiers") or {}).items():
        q.append((asr, stmt, NS["npc"] + "qualifier", L("%s: %s" % (k, v), lang_of(str(v)))))
    q += [(prov, asr, NS["prov"] + "wasDerivedFrom", I(siri)),
          (prov, asr, NS["prov"] + "wasGeneratedBy", I(npi + "/activity")),
          (prov, npi + "/activity", NS["rdf"] + "type", I(NS["prov"] + "Activity")),
          (prov, npi + "/activity", NS["prov"] + "wasAssociatedWith", I(TOOL)),
          (prov, npi + "/activity", NS["prov"] + "used", I("urn:sha256:" + (src.get("sha256") or "unknown"))),
          (prov, asr, NS["npc"] + "evidenceType", L(a["evidence_type"])),
          (prov, asr, NS["npc"] + "assertionKind", L(a["kind"]))]
    for j, e in enumerate(a["evidence"], 1):
        ann = "%s/evidence-%d" % (npi, j)
        tgt, sel, frag = ann + "/target", ann + "/quote", ann + "/page"
        q += [(prov, ann, NS["rdf"] + "type", I(NS["oa"] + "Annotation")),
              (prov, ann, NS["oa"] + "hasBody", I(asr)),
              (prov, ann, NS["oa"] + "motivatedBy", I(NS["oa"] + "describing")),
              (prov, ann, NS["oa"] + "hasTarget", I(tgt)),
              (prov, tgt, NS["oa"] + "hasSource", I(siri)),
              (prov, tgt, NS["oa"] + "hasSelector", I(sel)),
              (prov, tgt, NS["oa"] + "hasSelector", I(frag)),
              (prov, sel, NS["rdf"] + "type", I(NS["oa"] + "TextQuoteSelector")),
              (prov, sel, NS["oa"] + "exact", L(e["quote"], lang_of(e["quote"])))]
        if e.get("prefix"):
            q.append((prov, sel, NS["oa"] + "prefix", L(e["prefix"], lang_of(e["prefix"]))))
        if e.get("suffix"):
            q.append((prov, sel, NS["oa"] + "suffix", L(e["suffix"], lang_of(e["suffix"]))))
        q += [(prov, frag, NS["rdf"] + "type", I(NS["oa"] + "FragmentSelector")),
              (prov, frag, NS["dct"] + "conformsTo", I("http://tools.ietf.org/rfc/rfc3778")),
              (prov, frag, NS["rdf"] + "value", L("page=%d" % e["page"])),
              (prov, ann, NS["npc"] + "paragraphId", L(e["pid"])),
              (prov, ann, NS["npc"] + "page", L(e["page"], dt=NS["xsd"] + "integer")),
              (prov, ann, NS["npc"] + "matchType", L(e["match"]))]
        if e.get("page_label"):
            q.append((prov, ann, NS["npc"] + "printedPage", L(e["page_label"])))
        if e.get("section"):
            q.append((prov, ann, NS["npc"] + "section", L(e["section"], lang_of(e["section"]))))
    q += _source_quads(prov, src)
    q += [(info, npi, NS["dct"] + "created", L(created, dt=NS["xsd"] + "dateTime")),
          (info, npi, NS["dct"] + "creator", I(TOOL)),
          (info, npi, NS["dct"] + "license", I(LICENSE)),
          (info, npi, NS["rdfs"] + "label", L(a["text"], lg)),
          (info, npi, NS["npx"] + "introduces", I(stmt)),
          (info, npi, NS["npx"] + "hasNanopubType", I(NS["hycl"] + "AIDA-Sentence")),
          (info, npi, NS["npc"] + "confidence", L(a["confidence"], dt=NS["xsd"] + "decimal")),
          (info, npi, NS["npc"] + "confidenceBasis", L(a["confidence_basis"])),
          (info, npi, NS["npc"] + "caseId", L(case)),
          (info, npi, NS["npc"] + "localId", L(a["id"])),
          (info, npi, NS["rdfs"] + "comment", L("Generated by the nanopub-claims Skill from the quoted source; "
                                               "not yet reviewed or published to a nanopublication server."))]
    return q


def _source_quads(g, src):
    siri = source_iri(src)
    q = [(g, siri, NS["rdf"] + "type", I(NS["fabio"] + ("JournalArticle" if src.get("doi") else "Work")))]
    if src.get("title"):
        q.append((g, siri, NS["dct"] + "title", L(src["title"], lang_of(src["title"]))))
    for au in src.get("authors") or []:
        q.append((g, siri, NS["dct"] + "creator", L(au, lang_of(au))))
    if src.get("year"):
        q.append((g, siri, NS["dct"] + "issued", L(src["year"], dt=NS["xsd"] + "gYear")))
    if src.get("doi"):
        q.append((g, siri, NS["bibo"] + "doi", L(src["doi"])))
    if src.get("venue"):
        q.append((g, siri, NS["dct"] + "isPartOf", L(src["venue"], lang_of(src["venue"]))))
    if src.get("version"):
        q.append((g, siri, NS["schema"] + "version", L(src["version"])))
    if src.get("sha256"):
        q.append((g, siri, NS["npc"] + "fileSha256", L(src["sha256"])))
    return q


def _term(t):
    if t[0] == "iri":
        return "<%s>" % re.sub(r"[\s<>\"{}|\\^`]", lambda m: "%%%02X" % ord(m.group(0)), t[1])
    v = t[1].replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    out = '"%s"' % v
    if t[3]:
        out += "^^<%s>" % t[3]
    elif t[2]:
        out += "@" + t[2]
    return out


def _short(u):
    for p, ns in NS.items():
        if u.startswith(ns) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", u[len(ns):]):
            return "%s:%s" % (p, u[len(ns):])
    return _term(I(u))


def trig(quads):
    out = ["@prefix %s: <%s> ." % (p, ns) for p, ns in NS.items()] + [""]
    graphs = {}
    for g, s, p, o in quads:
        graphs.setdefault(g, []).append((s, p, o))
    for g, triples in graphs.items():
        out.append("%s {" % _term(I(g)))
        for s, p, o in triples:
            obj = _short(o[1]) if o[0] == "iri" else _term(o)
            out.append("  %s %s %s ." % (_short(s), "a" if p == NS["rdf"] + "type" else _short(p), obj))
        out.append("}")
        out.append("")
    return "\n".join(out)


def jsonld(quads):
    graphs = {}
    for g, s, p, o in quads:
        node = graphs.setdefault(g, {}).setdefault(s, {"@id": s})
        if p == NS["rdf"] + "type":
            node.setdefault("@type", []).append(o[1])
            continue
        if o[0] == "iri":
            val = {"@id": o[1]}
        else:
            val = {"@value": o[1]}
            if o[3]:
                val["@type"] = o[3]
            elif o[2]:
                val["@language"] = o[2]
        node.setdefault(p, []).append(val)
    return [{"@id": g, "@graph": list(nodes.values())} for g, nodes in graphs.items()]


def check_trig(text):
    """Parse with rdflib when it is installed; otherwise a structural check. Returns (ok, detail)."""
    try:
        import rdflib
    except ImportError:
        depth, ok = 0, True
        for line in text.splitlines():
            if line.endswith("{"):
                depth += 1
            elif line == "}":
                depth -= 1
            ok = ok and depth >= 0
        return ok and depth == 0, "structural check only (rdflib not installed)"
    try:
        ds = rdflib.Dataset() if hasattr(rdflib, "Dataset") else rdflib.ConjunctiveGraph()
        ds.parse(data=text, format="trig")
        n = sum(1 for _ in ds.quads((None, None, None, None)))
        return True, "rdflib %s parsed %d quads" % (rdflib.__version__, n)
    except Exception as e:
        return False, "rdflib parse error: %s" % str(e)[:300]


# ---------------------------------------------------------------- CSV and report

CSV_COLS = ["id", "np_id", "assertion", "subject", "predicate", "object", "qualifiers", "kind", "certainty",
            "evidence_type", "evidence_quote", "source_id", "page", "page_label", "section", "paragraph", "start",
            "end", "match", "confidence", "check_status", "issues"]


def csv_text(assertions):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLS)
    for a in assertions:
        for e in a["evidence"] or [{}]:
            w.writerow([a["id"], a.get("np_id"), a["text"], a["subject"], a["predicate"], a["object"],
                        "; ".join("%s: %s" % kv for kv in (a.get("qualifiers") or {}).items()), a["kind"],
                        a["certainty"], a["evidence_type"], e.get("quote"), e.get("source_id"), e.get("page"),
                        e.get("page_label"), e.get("section"), e.get("pid"), e.get("start"), e.get("end"),
                        e.get("match"), a["confidence"], a["check_status"],
                        "; ".join(i["code"] for i in a["issues"])])
    return buf.getvalue()


def _md(s, n=None):
    s = re.sub(r"\s+", " ", str(s if s is not None else "")).replace("|", "\\|")
    return s if not n or len(s) <= n else s[:n - 1] + "…"


def _loc(e):
    if not e:
        return ""
    lab = " (printed %s)" % e["page_label"] if e.get("page_label") else ""
    return "p.%s%s, %s, %s" % (e["page"], lab, _md(e.get("section") or "", 40), e["pid"].split(":")[-1])


def report_md(res):
    src = res["sources"][0] if res["sources"] else {}
    L_ = ["# %s — evidence-bound result" % res["case_id"], "",
          "Status: **%s** — %s" % (res["status"], res.get("status_reason") or ""), "",
          "## Source", ""]
    for s in res["sources"]:
        L_.append("- **%s** %s" % (s["source_id"], _md(s.get("title") or s.get("file"))))
        L_.append("  - authors: %s" % _md("; ".join(s.get("authors") or []) or "not detected"))
        L_.append("  - year: %s · DOI: %s · venue: %s · version: %s" % (
            s.get("year"), s.get("doi") or "—", _md(s.get("venue") or "—", 80), _md(s.get("version") or "—", 80)))
        L_.append("  - file: %s · %s pages · sha256 `%s`" % (s.get("file"), s.get("pages"), (s.get("sha256") or "")[:16]))
        if s.get("found_at"):
            L_.append("  - metadata found at: " + "; ".join("%s ← %s" % (k, _md(v, 70)) for k, v in s["found_at"].items()))
    cov = res.get("coverage") or []
    if cov:
        L_ += ["", "## Requested scope coverage", "", "| Block | Pages | Assertions with evidence there |", "|-|-|-|"]
        for c in cov:
            L_.append("| %s | %s | %d %s |" % (_md(c["label"], 60), ",".join(map(str, c["pages"])) or "—", c["count"],
                                               "" if c["count"] else "**(gap)**"))
    if res["assertions"]:
        L_ += ["", "## Assertions (%d)" % len(res["assertions"]), "",
               "| ID | Assertion | Subject — predicate — object | Evidence (verbatim) | Location | Conf. |",
               "|-|-|-|-|-|-|"]
        for a in res["assertions"]:
            e = a["evidence"][0] if a["evidence"] else None
            L_.append("| %s | %s | %s — *%s* — %s | %s | %s | %s |" % (
                a["id"], _md(a["text"], 220), _md(a["subject"], 50), a["predicate"], _md(a["object"], 60),
                _md(e["quote"] if e else "(not located)", 200), _loc(e), a["confidence"]))
    if res["answers"]:
        L_ += ["", "## Answers (%d)" % len(res["answers"]), "", "| ID | Question | Answer | Status | Evidence | Location |",
               "|-|-|-|-|-|-|"]
        for r in res["answers"]:
            e = r["evidence"][0] if r["evidence"] else None
            L_.append("| %s | %s | %s | %s | %s | %s |" % (r["id"], _md(r.get("question"), 80), _md(r["answer"], 160),
                                                           r["status"], _md(e["quote"] if e else "—", 160), _loc(e)))
    if res["verdicts"]:
        L_ += ["", "## Verdicts (%d)" % len(res["verdicts"]), "", "| ID | Statement | Verdict | Explanation | Evidence | Location |",
               "|-|-|-|-|-|-|"]
        for r in res["verdicts"]:
            e = r["evidence"][0] if r["evidence"] else None
            L_.append("| %s | %s | %s | %s | %s | %s |" % (r["id"], _md(r.get("statement"), 100), r["verdict"],
                                                           _md(r.get("explanation"), 140), _md(e["quote"] if e else "—", 140),
                                                           _loc(e)))
    if res["uncertain"]:
        L_ += ["", "## Not reported, uncertain or unresolved", ""]
        L_ += ["- %s%s" % ("**%s** " % u["item"] if u.get("item") else "", _md(u["text"], 300)) for u in res["uncertain"]]
    qs = res.get("quality")
    if qs:
        L_ += ["", "## Quality checks by category", "",
               "%d items, %d verified without warnings, %d blocked; %d evidence spans (median %d words; match types %s); "
               "predicates in vocabulary %s; same-finding links %d." % (
                   qs["items"], qs["verified"], qs["blocked"], qs["evidence_spans"], qs["evidence_words_median"],
                   ", ".join("%s %d" % kv for kv in sorted(qs["evidence_match"].items())),
                   qs["predicates_in_vocabulary"], qs["same_finding_links"]), "",
               "| Category | 类别 | Items |", "|-|-|-|"]
        for k, v in qs["categories"].items():
            L_.append("| %s | %s | %s |" % (k, v["label_zh"], _md(", ".join(map(str, v["items"][:30])) or "none", 300)))
    issues = [(x["id"], i) for x in res["assertions"] + res["answers"] + res["verdicts"] for i in x["issues"]]
    if issues:
        L_ += ["", "## Quality-check findings", "", "| Item | Code | Severity | Message |", "|-|-|-|-|"]
        L_ += ["| %s | %s | %s | %s |" % (iid, i["code"], i["severity"], _md(i["message"], 200)) for iid, i in issues[:120]]
    if res.get("limitations"):
        L_ += ["", "## Limitations", ""] + ["- " + _md(x, 300) for x in res["limitations"]]
    L_ += ["", "## Files", ""] + ["- `%s`: %s" % (k, v) for k, v in (res.get("exports") or {}).items()]
    L_ += ["", "_Generated by nanopub-claims %s; quotes and page numbers are machine-located in the source "
                "file, assertions are the reading agent's._" % res.get("version", "")]
    return "\n".join(L_) + "\n"


# ---------------------------------------------------------------- highlighted pages

def highlight_pages(sources_by_id, items, out_dir, max_pages=12):
    """Draw every located quote on its PDF page and save PNGs. Adds 'highlight' and 'rects' to evidence."""
    try:
        import fitz
    except ImportError:
        return [], "PyMuPDF not installed; no page images"
    by_page = {}
    for it in items:
        for e in it["evidence"]:
            by_page.setdefault((e["source_id"], e["page"]), []).append((it["id"], e))
    written = []
    os.makedirs(out_dir, exist_ok=True)
    for old in os.listdir(out_dir):
        if old.endswith(".png"):
            try:
                os.remove(os.path.join(out_dir, old))
            except OSError:
                pass
    for (sid, page), evs in sorted(by_page.items())[:max_pages]:
        src = sources_by_id.get(sid) or {}
        path = src.get("path")
        if not path or not path.lower().endswith(".pdf") or not os.path.isfile(path):
            continue
        try:
            doc = fitz.open(path)
            pg = doc[page - 1]
            for iid, e in evs:
                rects = _search(pg, e["quote"])
                if not rects:
                    continue
                for r in rects:
                    an = pg.add_highlight_annot(r)
                    an.set_colors(stroke=(1, 0.85, 0.1))
                    an.update()
                r0 = rects[0]
                pg.insert_text(fitz.Point(max(2, r0.x0 - 1), max(8, r0.y0 - 1.5)), iid, fontsize=6.5,
                               color=(0.8, 0, 0))
                e["rects"] = [[round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)] for r in rects[:12]]
            name = "%s-page-%03d.png" % (sid, page)
            pg.get_pixmap(matrix=fitz.Matrix(1.35, 1.35), annots=True).save(os.path.join(out_dir, name))
            doc.close()
            for iid, e in evs:
                e["highlight"] = "evidence/" + name
            written.append(name)
        except Exception as ex:  # rendering is optional
            written.append("error p%d: %s" % (page, str(ex)[:80]))
    return written, None


def _compact(s):
    return re.sub(r"[^0-9a-z\u3400-\u9fff]+", "", s.lower())


def _word_rects(pg, quote):
    """Align the quote with the page's words (letters and digits only, hyphenated line ends joined) and
    return one rectangle per line of the matched words."""
    import fitz
    words = pg.get_text("words")
    if not words:
        return []
    comp, owner = [], []
    for i, w in enumerate(words):
        c = _compact(w[4])
        comp.append(c)
        owner += [i] * len(c)
    text = "".join(comp)
    q = _compact(quote)
    if len(q) < 4:
        return []
    spans = []
    pos = text.find(q)
    if pos >= 0:
        spans.append((owner[pos], owner[pos + len(q) - 1]))
    else:
        # the quote may jump a column or carry different dashes: align it in chunks of a few words
        toks = [t for t in quote.split() if _compact(t)]
        size = 5 if not re.search("[\u4e00-\u9fff]", quote) else 1
        if size == 1:
            toks = [q[i:i + 12] for i in range(0, len(q), 12)]
        start = 0
        for i in range(0, len(toks), size):
            c = _compact(" ".join(toks[i:i + size]))
            if len(c) < 4:
                continue
            p = text.find(c, start)
            if p < 0:
                p = text.find(c)
            if p >= 0:
                spans.append((owner[p], owner[p + len(c) - 1]))
                start = p + len(c)
        covered = sum(len(_compact(" ".join(toks[i:i + size]))) for i in range(0, len(toks), size))
        if not spans or covered == 0:
            return []
    lines = {}
    for a, b in spans:
        for w in words[a:b + 1]:
            key = (w[5], w[6])
            r = fitz.Rect(w[:4])
            lines[key] = lines[key] | r if key in lines else r
    return list(lines.values())


def _search(pg, quote):
    q = re.sub(r"\s+", " ", quote).strip()
    if not q:
        return []
    try:
        rects = _word_rects(pg, q)
        if rects:
            return rects[:20]
    except Exception:
        pass
    tries = [q] if len(q) <= 160 else []
    words = q.split(" ")
    if len(words) > 6:
        tries += [" ".join(words[:8]), " ".join(words[-6:])]
    else:
        tries.append(q[:60])
    out = []
    for t in tries:
        try:
            hits = pg.search_for(t)
        except Exception:
            hits = []
        if hits:
            out += hits
            if t == q:
                break
    if len(tries) > 1 and out and not any(t == q for t in tries[:1] if len(q) <= 160):
        # first and last words found: cover the lines between them
        ys = sorted(out, key=lambda r: (r.y0, r.x0))
        out = ys
    return out[:20]
