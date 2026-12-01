"""Step 3: verify the agent's draft against the source text and write every output file.

The draft (``/app/work/draft.json``) is what the agent wrote after reading. Nothing in it is trusted:
quotes are re-located in the extracted text, numbers are re-checked, relations are checked against the
vocabulary, and support status and confidence are computed here, not copied from the draft.
"""
import datetime
import json
import os
import re

from . import align, caseio, export, quality, textnorm as tn

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_vocab():
    with open(os.path.join(HERE, "resources", "vocab.json"), encoding="utf-8") as f:
        return json.load(f)


def _norm_enum(v, allowed, default):
    if v is None:
        return default
    s = re.sub(r"[\s\-]+", "_", str(v).strip().lower())
    if s in allowed:
        return s
    for a in allowed:
        if s.startswith(a) or a.startswith(s):
            return a
    return default


def _as_list(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def normalise_claim(raw, i, vocab):
    c = {"claim_id": str(raw.get("claim_id") or raw.get("id") or "C%02d" % i)}
    c["statement"] = tn.collapse(raw.get("statement") or raw.get("claim") or raw.get("assertion") or "")
    c["subject"] = tn.collapse(raw.get("subject") or "")
    c["subject_type"] = _norm_enum(raw.get("subject_type"), vocab["entity_types"], "other")
    rel = raw.get("relation") or raw.get("predicate") or ""
    c["relation"] = _norm_enum(rel, list(vocab["relation_types"].keys()), "other") if rel else ""
    c["relation_text"] = tn.collapse(raw.get("relation_text") or (rel if c["relation"] == "other" else "") or "")
    c["object"] = tn.collapse(raw.get("object") or "")
    c["object_type"] = _norm_enum(raw.get("object_type"), vocab["entity_types"], "other")
    c["claim_type"] = _norm_enum(raw.get("claim_type") or raw.get("type"), list(vocab["claim_types"].keys()),
                                 "finding")
    c["certainty"] = _norm_enum(raw.get("certainty"), list(vocab["certainty"].keys()), "asserted")
    quals = []
    for q in _as_list(raw.get("qualifiers") or raw.get("conditions")):
        if isinstance(q, dict):
            quals.append({"type": str(q.get("type") or q.get("name") or "condition"),
                          "value": tn.collapse(str(q.get("value") or q.get("text") or ""))})
        elif q:
            quals.append({"type": "condition", "value": tn.collapse(str(q))})
    c["qualifiers"] = [q for q in quals if q["value"]]
    c["qualifiers_text"] = "; ".join(q["value"] for q in c["qualifiers"])
    c["parent_passage_pid"] = raw.get("parent_passage_pid") or raw.get("passage_pid")
    c["evidence_raw"] = _as_list(raw.get("evidence"))
    if not c["evidence_raw"] and (raw.get("quote") or raw.get("evidence_quote")):
        c["evidence_raw"] = [{"quote": raw.get("quote") or raw.get("evidence_quote"), "pid": raw.get("pid")}]
    if raw.get("notes"):
        c["notes"] = str(raw.get("notes"))
    return c


def bind_evidence(c, index, vocab):
    out = []
    for j, e in enumerate(c.pop("evidence_raw"), 1):
        if isinstance(e, str):
            e = {"quote": e}
        quote = tn.collapse(e.get("quote") or e.get("text") or e.get("span") or "")
        hint = e.get("pid") or e.get("paragraph_id") or e.get("location")
        loc = index.locate(quote, hint_pid=hint) if quote else {"match": "not_found", "reason": "empty quote"}
        p = index.get(loc.get("pid")) if loc.get("pid") else None
        ev = {"evidence_id": "%s-E%d" % (c["claim_id"], j), "quote_submitted": quote, "span": loc.get("span"),
              "match": loc.get("match"), "similarity": loc.get("similarity"), "pid": loc.get("pid"),
              "pids": loc.get("pids") or [], "page": loc.get("page"),
              "source_id": (loc.get("pid") or "").split(":")[0] or None,
              "section": p.get("section") if p else None, "kind": p.get("kind") if p else None,
              "evidence_type": _norm_enum(e.get("evidence_type") or e.get("type"),
                                          list(vocab["evidence_types"].keys()), "direct_statement"),
              "stance": _norm_enum(e.get("stance"), ["supports", "contradicts"], "supports"),
              "inference_note": e.get("inference_note")}
        if loc.get("pid") and loc.get("span"):
            ev["sentence"] = index.sentence_of(loc["pid"], loc["span"])
        if loc.get("char_start") is not None:
            ev["char_start"], ev["char_end"] = loc["char_start"], loc["char_end"]
        if loc.get("cross_boundary"):
            ev["cross_boundary"] = True
        if hint and loc.get("pid") and hint != loc.get("pid"):
            ev["pid_hint_given"] = hint
        if loc.get("match") == "not_found":
            ev["not_found_reason"] = loc.get("reason") or "closest similarity %.2f below %.2f" % (
                loc.get("similarity") or 0, align.FUZZY_MIN)
            if loc.get("closest_pid"):
                ev["closest_pid"] = loc["closest_pid"]
        if p and p.get("bbox"):
            ev["bbox"] = p["bbox"]
        out.append(ev)
    c["evidence"] = out


def _contract_value(name, desc, result, items):
    """Map a contract field name to the matching part of our result (by name, then by description)."""
    key = (name + " " + (desc or "")).lower()
    claims = result["claims"]
    keys = caseio.item_keys(items)

    def shaped(cl):
        if not keys:
            return cl
        rows = []
        for c in cl:
            flat = dict(c)
            e0 = next((e for e in c.get("evidence", []) if e.get("match") in ("exact", "fuzzy")), {}) or {}
            flat.update({"evidence_text": e0.get("span"), "evidence_quote": e0.get("span"), "quote": e0.get("span"),
                         "page": e0.get("page"), "paragraph_id": e0.get("pid"), "location": e0.get("pid"),
                         "evidence_location": {"page": e0.get("page"), "paragraph_id": e0.get("pid")},
                         "assertion": c["statement"], "claim": c["statement"], "predicate": c["relation"],
                         "id": c["claim_id"], "source": e0.get("source_id"), "status": c.get("support_status")})
            row = {k: flat.get(k) for k in keys}
            row["claim_id"] = c["claim_id"]
            rows.append(row)
        return rows

    if re.search(r"case.?id", key):
        return result["case_id"]
    if re.search(r"(claim|assertion|statement|断言|nanopub)", key) and not re.search(r"(count|number|数量)", key):
        return shaped(claims)
    if re.search(r"(evidence|证据)", key):
        return [dict(e, claim_id=c["claim_id"]) for c in claims for e in c.get("evidence", [])]
    if re.search(r"(source|provenance|metadata|citation|bibliograph|来源|元数据)", key):
        return result["sources"]
    if re.search(r"(status|状态)", key):
        return result["run_status"]
    if re.search(r"(uncertain|unknown|不确定|无法判断)", key):
        return result["uncertainties"]
    if re.search(r"(limit|限制)", key):
        return result["limitations"]
    if re.search(r"(quality|check|issue|质量)", key):
        return result["quality_summary"]
    if re.search(r"(answer|回答|问答|question)", key):
        return result.get("answers") or None
    if re.search(r"(change|修改|record|log)", key):
        return result["change_log"]
    if re.search(r"(trig|rdf|serializ|export|导出)", key):
        return result["exports"]
    return None


def run(work, output, draft_path=None):
    vocab = load_vocab()
    with open(os.path.join(work, "pack.json"), encoding="utf-8") as f:
        pack = json.load(f)
    docs = []
    for s in pack["sources"]:
        with open(os.path.join(work, "doc_%s.json" % s["source_id"]), encoding="utf-8") as f:
            docs.append(json.load(f))
    index = align.Index(docs)
    draft_path = draft_path or os.path.join(work, "draft.json")
    change_log, draft = [], {}
    if os.path.isfile(draft_path):
        with open(draft_path, encoding="utf-8-sig") as f:
            draft = json.load(f)
    else:
        change_log.append("no draft.json found; result contains no claims")
    raw_claims = draft.get("claims") if isinstance(draft, dict) else draft
    claims = []
    for i, raw in enumerate(raw_claims or [], 1):
        if not isinstance(raw, dict):
            change_log.append("draft claim %d is not an object; skipped" % i)
            continue
        c = normalise_claim(raw, i, vocab)
        bind_evidence(c, index, vocab)
        for e in c["evidence"]:
            if e["match"] == "fuzzy":
                change_log.append("%s: quote replaced by source span (similarity %.3f) at %s" % (
                    e["evidence_id"], e["similarity"], e["pid"]))
            if e.get("pid_hint_given"):
                change_log.append("%s: located at %s, not at the given %s" % (e["evidence_id"], e["pid"],
                                                                             e["pid_hint_given"]))
        claims.append(c)
    ids = [c["claim_id"] for c in claims]
    if len(set(ids)) != len(ids):
        for k, c in enumerate(claims, 1):
            c["claim_id"] = "C%02d" % k
        change_log.append("duplicate claim ids in draft; renumbered C01..")
    para_text = lambda pid: (index.get(pid) or {}).get("text")
    for c in claims:
        c["quality_issues"] = quality.check_claim(c, vocab, para_text)
    quality.dedupe(claims)
    src_missing = [s["source_id"] for s in pack["sources"] if s.get("metadata_missing")]
    for c in claims:
        if src_missing and any(e.get("source_id") in src_missing for e in c["evidence"]):
            c["quality_issues"].append({"code": "Q19_SOURCE_INCOMPLETE", "severity": "warn",
                                        "message": quality.RULES["Q19_SOURCE_INCOMPLETE"][1],
                                        "detail": src_missing})
        c["support_status"] = quality.support_status(c)
        c["confidence"], c["confidence_basis"] = quality.confidence(c)
        rel = vocab["relation_types"].get(c["relation"]) or {}
        c["relation_iri"] = rel.get("iri")
        c["triple"] = [c["subject"], c["relation"], c["object"]]
    # answers to explicit questions, if the draft has them
    answers = []
    for i, a in enumerate(draft.get("answers") or [] if isinstance(draft, dict) else [], 1):
        if not isinstance(a, dict):
            continue
        ans = {"question_id": str(a.get("question_id") or a.get("id") or "A%02d" % i),
               "question": a.get("question"), "answer": a.get("answer"),
               "status": _norm_enum(a.get("status"), list(vocab["support_status"].keys()), "supported"),
               "claim_ids": _as_list(a.get("claim_ids"))}
        tmp = {"claim_id": ans["question_id"], "evidence_raw": _as_list(a.get("evidence"))}
        bind_evidence(tmp, index, vocab)
        ans["evidence"] = tmp["evidence"]
        located = [e for e in ans["evidence"] if e["match"] in ("exact", "fuzzy")]
        if ans["status"] == "supported" and not located and not ans["claim_ids"]:
            ans["status"] = "cannot_determine"
            ans["status_note"] = "answer had no locatable evidence; downgraded from supported"
            change_log.append("%s downgraded: no locatable evidence" % ans["question_id"])
        answers.append(ans)
    n = len(claims)
    by_status = {}
    for c in claims:
        by_status[c["support_status"]] = by_status.get(c["support_status"], 0) + 1
    issue_counts = {}
    for c in claims:
        for i in c["quality_issues"]:
            issue_counts[i["code"]] = issue_counts.get(i["code"], 0) + 1
    problems = list(pack.get("problems") or [])
    uncertainties = problems + [u for u in _as_list(draft.get("uncertainties") if isinstance(draft, dict) else None)]
    for c in claims:
        if c["support_status"] in ("not_supported", "contradicted"):
            uncertainties.append("%s %s: %s" % (c["claim_id"], c["support_status"], c["statement"][:120]))
        elif c["certainty"] in ("hedged", "speculative"):
            uncertainties.append("%s is %s in the source: %s" % (c["claim_id"], c["certainty"], c["statement"][:120]))
    for a in answers:
        if a["status"] in ("not_reported", "cannot_determine"):
            uncertainties.append("%s %s: %s" % (a["question_id"], a["status"], (a.get("question") or "")[:120]))
    supported = by_status.get("supported", 0) + by_status.get("partially_supported", 0)
    if not pack["sources"] or all(s["paragraph_count"] == 0 for s in pack["sources"]):
        run_status, reason = "cannot_determine", "no readable source text: " + "; ".join(problems)
    elif n == 0:
        run_status, reason = "partial", "no claims were extracted"
    elif supported == n and not problems:
        run_status, reason = "success", "%d claims, all with located evidence" % n
    else:
        run_status = "partial"
        reason = "%d of %d claims supported or partially supported" % (supported, n)
        if problems:
            reason += "; material problems: " + " | ".join(problems)
    if isinstance(draft, dict) and draft.get("run_status") in ("refused", "failed"):
        run_status, reason = draft["run_status"], draft.get("status_reason") or reason
    created = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    result = {
        "case_id": pack["case_id"], "run_status": run_status, "status_reason": reason,
        "task_summary": draft.get("task_summary") if isinstance(draft, dict) else None,
        "sources": [{k: v for k, v in s.items()} for s in pack["sources"]],
        "claims": claims, "answers": answers,
        "quality_summary": {"claims": n, "by_support_status": by_status, "issue_counts": issue_counts,
                            "rules": {k: {"severity": v[0], "test": v[1]} for k, v in quality.RULES.items()},
                            "evidence_located": sum(1 for c in claims for e in c["evidence"]
                                                    if e["match"] in ("exact", "fuzzy")),
                            "evidence_total": sum(len(c["evidence"]) for c in claims)},
        "uncertainties": uncertainties,
        "limitations": _as_list(draft.get("limitations") if isinstance(draft, dict) else None) + [
            "claims are machine extracted and unreviewed; confidence is a rule score, not a probability",
            "evidence locations refer to paragraph ids of this skill's extraction (see sources[].extraction)"],
        "change_log": change_log,
        "exports": {"claims_json": "claims.json", "nanopubs_trig": "nanopubs.trig", "jsonld": "nanopubs.jsonld",
                    "csv": "claims.csv", "report": "report.md"},
        "generated_at": created,
        "skill": {"name": "nanopub-claims", "version": "1.0.0", "vocab_version": vocab["version"]},
    }
    for fdef in pack.get("contract_fields") or []:
        name = fdef["name"]
        if name in result and result[name] not in (None, [], {}):
            continue
        v = _contract_value(name, fdef.get("description"), result, fdef.get("items"))
        if isinstance(draft, dict) and name in draft and v in (None, [], {}):
            v = draft[name]
        result[name] = v
        if v is None:
            result["uncertainties"].append("contract field '%s' has no value: not produced by this run" % name)
    write_all(result, vocab, output, created)
    return result


def write_all(result, vocab, output, created):
    os.makedirs(output, exist_ok=True)

    def w(name, text):
        with open(os.path.join(output, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    w("result.json", json.dumps(result, ensure_ascii=False, indent=2))
    w("claims.json", json.dumps({"case_id": result["case_id"], "claims": result["claims"],
                                 "sources": result["sources"]}, ensure_ascii=False, indent=2))
    w("claims.jsonl", "\n".join(json.dumps(c, ensure_ascii=False) for c in result["claims"]) + "\n")
    trig = export.trig(result, vocab, created)
    w("nanopubs.trig", trig)
    w("nanopubs.jsonld", json.dumps(export.jsonld(result, vocab), ensure_ascii=False, indent=2))
    w("claims.csv", export.csv_text(result))
    probs, triples = export.parse_check_trig(trig)
    result["exports"]["trig_check"] = {"problems": probs, "rdflib_triples": triples}
    w("result.json", json.dumps(result, ensure_ascii=False, indent=2))
    w("report.md", report(result))


def report(r):
    L = ["# Nanopublication claims: case %s" % r["case_id"], "",
         "Status: **%s**. %s" % (r["run_status"], r["status_reason"]), ""]
    for s in r["sources"]:
        md = s.get("metadata") or {}
        L.append("Source %s: %s (%s), %s. Identifier: %s. File sha256 %s..., %s pages, extracted with %s." % (
            s["source_id"], md.get("title") or "title unknown", md.get("year") or "year unknown",
            ", ".join((md.get("authors") or [])[:3]) + (" et al." if len(md.get("authors") or []) > 3 else ""),
            s.get("iri"), (s.get("sha256") or "")[:12], s.get("page_count"),
            (s.get("extraction") or {}).get("backend")))
        if s.get("metadata_missing"):
            L.append("Missing source metadata: %s." % ", ".join(s["metadata_missing"]))
    L += ["", "| id | claim | relation | status | conf | evidence (page, paragraph) |", "|-|-|-|-|-|-|"]
    for c in r["claims"]:
        e = next((e for e in c["evidence"] if e["match"] in ("exact", "fuzzy")), None)
        loc = "p.%s %s (%s)" % (e["page"], e["pid"], e["match"]) if e else "not located"
        L.append("| %s | %s | %s | %s | %.2f | %s |" % (c["claim_id"], c["statement"].replace("|", "/"),
                                                        c["relation"], c["support_status"], c["confidence"], loc))
    L += ["", "## Evidence", ""]
    for c in r["claims"]:
        L.append("**%s** %s" % (c["claim_id"], c["statement"]))
        for e in c["evidence"]:
            L.append("- %s, page %s, %s, %s: \"%s\"" % (e["evidence_type"], e.get("page"), e.get("pid"), e["match"],
                                                       (e.get("span") or e.get("quote_submitted") or "")[:400]))
        bad = [i for i in c["quality_issues"]]
        if bad:
            L.append("- checks: " + "; ".join("%s(%s)" % (i["code"], i["severity"]) for i in bad))
        L.append("")
    if r.get("answers"):
        L += ["## Answers", ""]
        for a in r["answers"]:
            L.append("- %s %s -> %s [%s]" % (a["question_id"], a.get("question"), a.get("answer"), a["status"]))
    L += ["", "## Uncertainties", ""] + ["- " + u for u in r["uncertainties"] or ["none"]]
    L += ["", "## Change log", ""] + ["- " + u for u in r["change_log"] or ["none"]]
    return "\n".join(L) + "\n"
