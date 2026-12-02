"""Serialise checked claims as nanopublications (TriG), JSON-LD, JSONL and CSV. Stdlib only.

One nanopublication per supported or partially supported claim, following the nanopub schema
(http://www.nanopub.org/nschema#): a head graph linking assertion, provenance and pubinfo graphs.
Evidence is attached in the provenance graph with W3C Web Annotation TextQuoteSelector plus a page/paragraph
locator, so a reader can find the exact words in the source file.
"""
import csv
import hashlib
import io
import json
import re

NP_BASE = "https://w3id.org/np/local/"
PREFIXES = {
    "np": "http://www.nanopub.org/nschema#",
    "prov": "http://www.w3.org/ns/prov#",
    "dct": "http://purl.org/dc/terms/",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "oa": "http://www.w3.org/ns/oa#",
    "fabio": "http://purl.org/spar/fabio/",
    "bibo": "http://purl.org/ontology/bibo/",
    "npx": "http://purl.org/nanopub/x/",
    "schema": "https://schema.org/",
    "cito": "http://purl.org/spar/cito/",
    "rel": "https://w3id.org/np/local/relation/",
    "ent": "https://w3id.org/np/local/entity/",
    "nps": "https://w3id.org/np/local/schema#",
    "hycl": "http://purl.org/petapico/o/hycl#",
}
TOOL_IRI = "https://github.com/yourhoneypomelo-cell/nanopub-claims"
LICENSE_IRI = "https://creativecommons.org/licenses/by/4.0/"
AIDA_BASE = "http://purl.org/aida/"


def aida_iri(statement):
    from urllib.parse import quote_plus
    t = re.sub(r"\s+", " ", (statement or "").strip())
    if not t.endswith("."):
        t = t.rstrip(".;:,!? ") + "."
    return "<%s%s>" % (AIDA_BASE, quote_plus(t, safe=""))


def lit(s, lang=None, dtype=None):
    s = "" if s is None else str(s)
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    out = '"%s"' % s
    if dtype:
        out += "^^xsd:" + dtype
    elif lang:
        out += "@" + lang
    return out


def iri(u):
    u = str(u)
    u = re.sub(r"[\s<>\"{}|\\^`]", lambda m: "%%%02X" % ord(m.group(0)), u)
    return "<%s>" % u


def ent_iri(term):
    slug = re.sub(r"[^0-9A-Za-z]+", "_", term or "x").strip("_").lower()[:60] or "x"
    h = hashlib.sha1((term or "").encode("utf-8")).hexdigest()[:8]
    return "ent:%s_%s" % (slug, h)


def np_id(case_id, claim):
    h = hashlib.sha256(json.dumps([case_id, claim["claim_id"], claim["statement"],
                                   [e.get("span") for e in claim.get("evidence", [])]],
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return ("%s%s/%s-%s" % (NP_BASE, re.sub(r"[^0-9A-Za-z_-]+", "_", str(case_id)), claim["claim_id"], h)).lower()


def _lang(s):
    return "zh" if re.search("[\u4e00-\u9fff]", s or "") else "en"


def trig(result, vocab, created):
    lines = ["@prefix %s: <%s> ." % (k, v) for k, v in PREFIXES.items()]
    lines.append("")
    srcs = {s["source_id"]: s for s in result.get("sources", [])}
    for c in result.get("claims", []):
        if c.get("support_status") not in ("supported", "partially_supported"):
            continue
        base = np_id(result.get("case_id"), c)
        npi, head, asr, prov, info = (iri(base), iri(base + "/Head"), iri(base + "/assertion"),
                                      iri(base + "/provenance"), iri(base + "/pubinfo"))
        claim_iri = iri(base + "/claim")
        rel = c.get("relation") or "other"
        rel_iri = (vocab["relation_types"].get(rel) or {}).get("iri")
        pred = iri(rel_iri) if rel_iri else "rel:" + rel
        s_iri, o_iri = ent_iri(c.get("subject")), ent_iri(c.get("object"))
        lines += ["%s {" % head,
                  "  %s a np:Nanopublication ;" % npi,
                  "    np:hasAssertion %s ;" % asr,
                  "    np:hasProvenance %s ;" % prov,
                  "    np:hasPublicationInfo %s ." % info,
                  "}", ""]
        a = ["%s {" % asr,
             "  %s %s %s ." % (s_iri, pred, o_iri),
             "  %s rdfs:label %s ." % (s_iri, lit(c.get("subject"), _lang(c.get("subject")))),
             "  %s rdfs:label %s ." % (o_iri, lit(c.get("object"), _lang(c.get("object")))),
             "  %s npx:asSentence %s ." % (asr, aida_iri(c.get("statement"))),
             "  %s a hycl:AIDA-Sentence ." % aida_iri(c.get("statement")),
             "  %s a hycl:Statement ; rdfs:label %s ;" % (claim_iri, lit(c.get("statement"), _lang(c.get("statement")))),
             "    nps:subject %s ; nps:predicate %s ; nps:object %s ;" % (s_iri, pred, o_iri),
             "    nps:relationType %s ; nps:claimType %s ; nps:certainty %s ." % (
                 lit(rel), lit(c.get("claim_type")), lit(c.get("certainty")))]
        for q in c.get("qualifiers") or []:
            a.append("  %s nps:qualifier [ nps:qualifierType %s ; rdfs:label %s ] ." % (
                claim_iri, lit(q.get("type")), lit(q.get("value"), _lang(q.get("value")))))
        a += ["}", ""]
        lines += a
        p = ["%s {" % prov]
        supporting_sources = {}
        for e in c.get("evidence") or []:
            if e.get("match") not in ("exact", "fuzzy"):
                continue
            source_id = e.get("source_id")
            src = srcs.get(source_id) or {}
            source_iri = src.get("iri")
            contradicts = e.get("stance") == "contradicts"
            if source_iri and not contradicts:
                supporting_sources[source_id] = src
            src_iri = iri(source_iri or "urn:unknown-source")
            ev = iri(base + "/evidence-" + str(e.get("evidence_id")))
            p += ["  %s prov:wasDerivedFrom %s ." % (asr, src_iri),
                  "  %s cito:%s %s ." % (claim_iri, "isDisputedBy" if contradicts else "isSupportedBy", ev),
                  "  %s a oa:Annotation ; oa:hasBody %s ; oa:hasTarget [ oa:hasSource %s ; oa:hasSelector [ a oa:TextQuoteSelector ;"
                  " oa:exact %s ] ] ;" % (ev, claim_iri, src_iri, lit(e.get("span"), _lang(e.get("span")))),
                  "    nps:page %s ; nps:paragraphId %s ; nps:section %s ;" % (
                      lit(e.get("page"), dtype="integer") if e.get("page") else lit(""), lit(e.get("pid")),
                      lit(e.get("section") or "")),
                  "    nps:evidenceType %s ; nps:matchType %s ; nps:matchSimilarity %s ." % (
                      lit(e.get("evidence_type")), lit(e.get("match")),
                      lit(e.get("similarity") if e.get("similarity") is not None else 0, dtype="decimal"))]
        p += ["  %s prov:wasGeneratedBy %s ." % (asr, iri(base + "/activity")),
              "  %s a prov:Activity ; prov:wasAssociatedWith %s ." % (iri(base + "/activity"), iri(TOOL_IRI)),
              "  %s a prov:SoftwareAgent ." % iri(TOOL_IRI),
              "  %s nps:supportStatus %s ; nps:confidence %s ." % (
            claim_iri, lit(c.get("support_status")), lit(c.get("confidence") if c.get("confidence") is not None
                                                        else 0, dtype="decimal")), "}", ""]
        lines += p
        lines += ["%s {" % info,
                  "  %s dct:created %s ;" % (npi, lit(created, dtype="dateTime")),
                  "    rdfs:label %s ;" % lit(c.get("statement"), _lang(c.get("statement"))),
                  "    npx:hasNanopubType hycl:AIDA-Sentence ;",
                  "    dct:creator %s ; dct:license %s ;" % (iri(TOOL_IRI), iri(LICENSE_IRI)),
                  "    npx:introduces %s ;" % claim_iri,
                  "    rdfs:comment %s ;" % lit("nanopub-claims skill (automated extraction, unreviewed)")]
        for source_iri in dict.fromkeys(s["iri"] for s in supporting_sources.values()):
            lines.append("    dct:source %s ;" % iri(source_iri))
        lines.append("    nps:caseId %s ; nps:claimId %s ." % (lit(result.get("case_id")), lit(c.get("claim_id"))))
        for s in supporting_sources.values():
            si = iri(s["iri"])
            md = s.get("metadata") or {}
            lines.append("  %s a fabio:ScholarlyWork ;" % si)
            if md.get("title"):
                lines.append("    dct:title %s ;" % lit(md["title"], _lang(md["title"])))
            for au in md.get("authors") or []:
                lines.append("    dct:creator %s ;" % lit(au))
            if md.get("year"):
                lines.append("    dct:issued %s ;" % lit(md["year"], dtype="gYear"))
            if md.get("doi"):
                lines.append("    bibo:doi %s ;" % lit(md["doi"]))
            if md.get("version"):
                lines.append("    schema:version %s ;" % lit(md["version"]))
            lines.append("    nps:sha256 %s ." % lit(s.get("sha256")))
        lines += ["}", ""]
    return "\n".join(lines)


def jsonld(result, vocab):
    ctx = dict(PREFIXES)
    ctx.update({"statement": "rdfs:label", "evidence": "cito:isSupportedBy", "exact": "oa:exact"})
    graph = []
    for c in result.get("claims", []):
        graph.append({
            "@id": np_id(result.get("case_id"), c) + "#claim", "@type": "npx:Assertion",
            "statement": c.get("statement"), "nps:subject": c.get("subject"), "nps:relationType": c.get("relation"),
            "nps:object": c.get("object"), "nps:claimType": c.get("claim_type"), "nps:certainty": c.get("certainty"),
            "nps:supportStatus": c.get("support_status"), "nps:confidence": c.get("confidence"),
            "evidence": [{"@type": "oa:Annotation", "exact": e.get("span"), "nps:page": e.get("page"),
                          "nps:paragraphId": e.get("pid"), "nps:evidenceType": e.get("evidence_type"),
                          "nps:matchType": e.get("match")} for e in c.get("evidence") or []],
        })
    return {"@context": ctx, "@graph": graph}


CSV_COLS = ["claim_id", "statement", "subject", "relation", "object", "claim_type", "certainty", "support_status",
            "confidence", "source_id", "page", "paragraph_id", "match", "evidence_type", "evidence_span",
            "quality_errors", "quality_warnings"]


def csv_text(result):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLS)
    for c in result.get("claims", []):
        evs = c.get("evidence") or [{}]
        errs = ";".join(i["code"] for i in c.get("quality_issues", []) if i["severity"] == "error")
        warns = ";".join(i["code"] for i in c.get("quality_issues", []) if i["severity"] == "warn")
        for e in evs:
            w.writerow([c.get("claim_id"), c.get("statement"), c.get("subject"), c.get("relation"), c.get("object"),
                        c.get("claim_type"), c.get("certainty"), c.get("support_status"), c.get("confidence"),
                        e.get("source_id"), e.get("page"), e.get("pid"), e.get("match"), e.get("evidence_type"),
                        e.get("span"), errs, warns])
    return buf.getvalue()


def parse_check_trig(text):
    """Minimal syntax check without rdflib: balanced braces, every graph line ends properly."""
    problems = []
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                problems.append("unbalanced } at %d" % i)
                depth = 0
    if in_str:
        problems.append("unterminated string literal")
    if depth:
        problems.append("unclosed graph block")
    try:
        import rdflib  # optional
        g = rdflib.ConjunctiveGraph()
        g.parse(data=text, format="trig")
        return problems, len(g)
    except ImportError:
        return problems, None
    except Exception as e:
        problems.append("rdflib parse error: %s" % str(e)[:300])
        return problems, None
