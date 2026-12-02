"""Step 3: verify the agent's draft against the source text and write every output file.

The draft (``/app/work/draft.json``) is what the agent wrote after reading. Nothing in it is trusted:
quotes are re-located in the extracted text, numbers are re-checked, relations are checked against the
vocabulary, and support status and confidence are computed here, not copied from the draft.
"""
import datetime
import hashlib
import json
import os
import re
import tempfile

from . import align, caseio, draftio, export, meta, quality, shape, snapshot, textnorm as tn
from .scope import _scope_coverage

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_vocab():
    with open(os.path.join(HERE, "resources", "vocab.json"), encoding="utf-8") as f:
        return json.load(f)


def _norm_enum(v, allowed, default):
    if v is None:
        return default
    s = re.sub(r"[\s\-]+", "_", str(v).strip().lower())
    if not s:
        return default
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


AFFIRMATIVE_ATTRIBUTION = re.compile(
    r"(?:(?:this|the) (?:[\w-]+ ){0,5}(?:analysis|authors|experiment|paper|researchers|study|survey)|we) "
    r"(?:confirm(?:ed|s)?|found|observed|report(?:ed|s)?|show(?:ed|s)?) that\s+"
)
NAMED_VERSION = re.compile(r"(?<![\w.-])([A-Za-z][A-Za-z0-9_-]{1,31})\s+v?(\d+(?:\.\d+)+)(?!\w|\.\d)")


def _repeats_assertion(quote, assertion):
    """Recognize a complete restatement and a simple affirmative reporting frame."""
    target = tn.collapse(assertion).casefold().strip(" .!?。！？\"'")
    if not target:
        return False
    for sentence in tn.sentences(quote):
        actual = tn.collapse(sentence).casefold().strip(" .!?。！？\"'")
        if actual == target:
            return True
        if actual.endswith(target):
            lead = actual[:-len(target)]
            if (AFFIRMATIVE_ATTRIBUTION.fullmatch(lead) and not tn.has_any(lead, tn.NEGATIONS + tn.HEDGES)
                    and not re.search(r"\b(earlier|previous|older|preliminary|incorrect|disputed)\b", lead)):
                return True
    return False


def _without_stated_versions(text, question):
    """Set aside dotted versions attached to the same mixed-case name in the question."""
    stated = {
        m.groups() for m in NAMED_VERSION.finditer(question or "")
        if re.search(r"\B[A-Z]", m[1]) and re.search(r"[a-z]", m[1])
    }
    return NAMED_VERSION.sub(lambda m: " " if m.groups() in stated else m[0], text)


NEGATED_REL = re.compile(r"\b(cannot|can not|does not|do not|did not|not|no|never|without)\b|regardless|irrespective")


def map_relation_text(text, vocab):
    """Map a free relation phrase ('considerably exceeds', 'were largely comprised of') to a vocab relation.
    Returns None when no cue matches; negated phrases map only to not_associated_with."""
    t = tn.clean(text).lower()
    if NEGATED_REL.search(t):
        return "not_associated_with" if re.search(r"explain|affect|associat|relat|depend|regardless|"
                                                 r"irrespective|effect|influence", t) else None
    best, best_len = None, 0
    for name, spec in vocab["relation_types"].items():
        if name == "other":
            continue
        for cue in spec.get("cues") or []:
            cue_l = cue.lower()
            if len(cue_l) < 3 and cue_l not in ("is", "has"):
                continue
            if re.search(r"(?<![a-z])" + re.escape(cue_l), t) and len(cue_l) > best_len:
                best, best_len = name, len(cue_l)
    if best in ("has_property", "is_a") and best_len <= 3:
        return None
    return best


def normalise_claim(raw, i, vocab):
    c = {"claim_id": str(raw.get("claim_id") or raw.get("id") or "C%02d" % i)}
    c["statement"] = tn.collapse(raw.get("statement") or raw.get("claim") or raw.get("assertion") or "")
    c["subject"] = tn.collapse(raw.get("subject") or "")
    c["subject_type"] = _norm_enum(raw.get("subject_type"), vocab["entity_types"], "other")
    rel = raw.get("relation") or raw.get("predicate") or ""
    c["relation"] = _norm_enum(rel, list(vocab["relation_types"].keys()), "other") if rel else ""
    c["relation_text"] = tn.collapse(raw.get("relation_text") or (rel if c["relation"] == "other" else "") or "")
    if c["relation"] in ("other", "") and c["relation_text"]:
        mapped = map_relation_text(c["relation_text"], vocab)
        c["relation"] = mapped or "other"
        if mapped:
            c["relation_mapped_from"] = c["relation_text"]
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
    ref = raw.get("from")
    if not c["evidence_raw"] and isinstance(ref, str) and ref.strip():
        ref = ref.strip()
        selector = "table_ref" if ref.endswith("#row") else "clause"
        c["evidence_raw"] = [{selector: ref, "evidence_type": raw.get("evidence_type"),
                              "source_id": raw.get("source_id"), "stance": raw.get("stance"),
                              "inference_note": raw.get("inference_note")}]
    if raw.get("notes"):
        c["notes"] = str(raw.get("notes"))
    return c


def bind_evidence(c, index, vocab):
    out = []
    for j, e in enumerate(c.pop("evidence_raw"), 1):
        if isinstance(e, str):
            e = {"quote": e}
        if not isinstance(e, dict):
            continue
        quote = tn.collapse(e.get("quote") or e.get("text") or e.get("span") or "")
        hint = e.get("pid") or e.get("paragraph_id") or e.get("location")
        location = hint if isinstance(hint, dict) else {}
        if location:
            hint = location.get("pid") or location.get("paragraph_id")
        hint = hint if isinstance(hint, str) else None
        source_id = e.get("source_id") or location.get("source_id")
        source_id = source_id if isinstance(source_id, str) else None
        tref = e.get("table_ref")
        if tref:
            tpid, _, _ = str(tref).partition("#")
            tp = index.get(tpid.strip())
            if tp:
                quote, hint = tn.collapse(tp["text"]), tpid.strip()
        ref = e.get("clause") or e.get("ref") or e.get("sentence_ref")
        exact_at_hint = False
        if ref and "#" in str(ref):
            rpid, rpart = str(ref).split("#", 1)
            rp = index.get(rpid.strip())
            rtext = tn.clause_ref_text(rp["text"], rpart) if rp else None
            if rtext:
                quote, hint = tn.collapse(rtext), rpid.strip()
                exact_at_hint = len(tn.compact(quote)) < 6
            else:
                e = dict(e, _bad_ref=str(ref))
        loc = (index.locate(quote, hint_pid=hint, source_id=source_id, exact_at_hint=exact_at_hint) if quote else
               {"match": "not_found", "reason": "empty quote"})
        p = index.get(loc.get("pid")) if loc.get("pid") else None
        ev = {"evidence_id": "%s-E%d" % (c["claim_id"], j), "quote_submitted": quote, "span": loc.get("span"),
              "match": loc.get("match"), "similarity": loc.get("similarity"), "pid": loc.get("pid"),
              "pids": loc.get("pids") or [], "page": loc.get("page"),
              "source_id": (loc.get("pid") or "").split(":")[0] or None,
              "section": (p.get("section") if p and p.get("section") else "front matter") if p else None,
              "kind": p.get("kind") if p else None,
              "evidence_type": _norm_enum(e.get("evidence_type") or e.get("type"),
                                          list(vocab["evidence_types"].keys()), "direct_statement"),
              "stance": _norm_enum(e.get("stance"), ["supports", "contradicts"], c.get("default_stance", "supports")),
              "inference_note": e.get("inference_note")}
        if loc.get("pid") and loc.get("span"):
            # a span that stops in the middle of a phrase (Chinese clauses with no punctuation, a cut
            # before a number) does not support its claim on its own: extend it to the sentence end
            p = index.get(loc["pid"])
            sp = loc["span"]
            if p and sp and sp[-1] not in ".!?%。！？;；:：":
                nxt = re.search(re.escape(sp) + r"(\S)", p["text"])
                if nxt and (nxt.group(1).isalnum() or re.match("[一-鿿]", nxt.group(1))):
                    for s in tn.sentences(p["text"]):
                        if sp in s:
                            loc["span"] = s.strip()
                            loc["span_extended"] = True
                            ev["span"] = loc["span"]
                            loc["char_start"] = p["text"].find(loc["span"])
                            loc["char_end"] = loc["char_start"] + len(loc["span"])
                            break
            ev["sentence"] = index.sentence_of(loc["pid"], loc["span"])
        if loc.get("char_start") is not None:
            ev["char_start"], ev["char_end"] = loc["char_start"], loc["char_end"]
        if loc.get("cross_boundary"):
            ev["cross_boundary"] = True
        if loc.get("pages"):
            ev["pages"] = loc["pages"]
        if loc.get("location_uncertainty"):
            ev["location_uncertainty"] = loc["location_uncertainty"]
        if hint and loc.get("pid") and hint != loc.get("pid"):
            ev["pid_hint_given"] = hint
        if e.get("_bad_ref"):
            ev["not_found_reason"] = ("clause reference %s does not exist; run np.py show <pid> and use a listed "
                                      "number such as 5 or 5b" % e["_bad_ref"])
        elif loc.get("match") == "not_found":
            ev["not_found_reason"] = loc.get("reason") or "closest similarity %.2f below %.2f" % (
                loc.get("similarity") or 0, align.FUZZY_MIN)
            if loc.get("closest_pid"):
                ev["closest_pid"] = loc["closest_pid"]
        if p and loc.get("page") is not None and p.get("bbox"):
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


def run(work, output, draft_path=None, *, canonical=False, checkpoint=False, guarded=False):
    vocab = load_vocab()
    with open(os.path.join(work, "pack.json"), encoding="utf-8") as f:
        pack = json.load(f)
    docs = []
    for s in pack["sources"]:
        with open(os.path.join(work, "doc_%s.json" % s["source_id"]), encoding="utf-8") as f:
            docs.append(json.load(f))
    index = align.Index(docs)
    change_log = []
    draft, part_files, draft_problems = draftio.load(work, draft_path)
    if not part_files:
        change_log.append("no draft file found (draft.json or draft_*.json); result contains no claims")
    else:
        change_log.append("draft read from: %s" % ", ".join(part_files))
    for p in draft_problems:
        change_log.append(p)
    raw_claims = draft.get("claims")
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
    para_text = index.text_fn()
    for c in claims:
        if quality.own_result_vs_citation(c):
            c["claim_type_given"] = c["claim_type"]
            c["claim_type"] = "comparison"
            change_log.append("%s: claim_type background -> comparison (own result compared with cited work)"
                              % c["claim_id"])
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
    # answers to explicit questions / verdicts on given assertions
    items = pack.get("task_items") or []
    item_ids = {it["item_id"] for it in items}
    by_text = {tn.compact(it["text"]): it for it in items}
    answers, used = [], set()
    status_keys = list(vocab["support_status"].keys())
    for i, a in enumerate(draft.get("answers") or [] if isinstance(draft, dict) else [], 1):
        if not isinstance(a, dict):
            continue
        qid = str(a.get("question_id") or a.get("item_id") or a.get("id") or "")
        q = a.get("question") or a.get("assertion") or a.get("text")
        item = None
        if qid in item_ids:
            item = next(it for it in items if it["item_id"] == qid)
        elif q and tn.compact(q) in by_text:
            item = by_text[tn.compact(q)]
        elif q and items:
            qt = set(tn.tokens(q))
            best = max(items, key=lambda it: len(qt & set(tn.tokens(it["text"]))) / max(1, len(qt | set(
                tn.tokens(it["text"])))))
            if len(qt & set(tn.tokens(best["text"]))) / max(1, len(qt | set(tn.tokens(best["text"])))) > 0.6:
                item = best
        if item is not None and item["item_id"] in used:
            item = None
        if item is not None:
            if qid and qid != item["item_id"]:
                change_log.append("answer id %s mapped to case item %s" % (qid, item["item_id"]))
            qid, q = item["item_id"], item["text"]
            used.add(qid)
        qid = qid or "A%02d" % i
        verdict = a.get("verdict") or (a.get("answer") if str(a.get("answer") or "").strip().lower() in status_keys
                                       else None)
        raw_decision = verdict or a.get("status")
        status = _norm_enum(raw_decision, status_keys, "cannot_determine" if raw_decision else "supported")
        ans = {"question_id": qid, "kind": item["kind"] if item else ("assertion" if verdict else "question"),
               "question": q, "answer": a.get("answer"), "status": status, "claim_ids": _as_list(a.get("claim_ids"))}
        if verdict:
            ans["verdict"] = status
        if a.get("reasoning") or a.get("explanation"):
            ans["reasoning"] = a.get("reasoning") or a.get("explanation")
        default_stance = "contradicts" if ans["kind"] == "assertion" and status == "contradicted" else "supports"
        tmp = {"claim_id": qid, "evidence_raw": _as_list(a.get("evidence")), "default_stance": default_stance}
        bind_evidence(tmp, index, vocab)
        ans["evidence"] = tmp["evidence"]
        located = [e for e in ans["evidence"] if e["match"] in ("exact", "fuzzy")]
        linked = [c for c in claims if c["claim_id"] in ans["claim_ids"] and c.get("support_status") in (
            "supported", "partially_supported")]
        links_support = linked and default_stance == "supports"
        repeat_found = False
        if default_stance == "contradicts":
            for evidence in located:
                if _repeats_assertion(evidence.get("span"), q):
                    evidence["stance"] = "supports"
                    repeat_found = True
        stances = {e.get("stance") for e in located}
        problems_with_evidence = None
        if repeat_found and ("contradicts" not in stances or not str(ans.get("reasoning") or "").strip()):
            problems_with_evidence = "the quote restates the assertion; separate counter-evidence and an explanation are needed"
        elif not located and not links_support:
            problems_with_evidence = "no locatable evidence"
        elif ans["kind"] == "assertion" and default_stance not in stances and not links_support:
            problems_with_evidence = "located evidence is marked with the opposite stance"
        elif ans["kind"] == "assertion" and len(stances) > 1 and not ans.get("reasoning"):
            problems_with_evidence = "located evidence has mixed stances without an explanation"
        if status in ("supported", "partially_supported", "contradicted") and problems_with_evidence:
            ans["status"] = "cannot_determine"
            if "verdict" in ans:
                ans["verdict"] = "cannot_determine"
            ans["status_note"] = "%s; downgraded from %s" % (problems_with_evidence, status)
            change_log.append("%s downgraded from %s: %s" % (qid, status, problems_with_evidence))
        atext = re.sub(r"(section|sec\.|table|fig(ure)?\.?|eq(uation)?\.?|page|p\.|ref\.?|appendix|row|"
                       r"column|表|图|第)\s*[A-Z]?\d+(\.\d+)*", " ", str(ans.get("answer") or ""), flags=re.I)
        if ans["kind"] == "question":
            atext = _without_stated_versions(atext, q)
        nums = quality.numeric_tokens(atext)
        linked_evidence = [e for claim in linked for e in claim["evidence"] if e["match"] in ("exact", "fuzzy")]
        ev_nums = quality.numeric_tokens(" ".join(e.get("span") or "" for e in located + linked_evidence))
        input_nums = quality.numeric_tokens(q or "") if ans["kind"] == "assertion" else {}
        miss = quality.missing_quantities(nums, {**input_nums, **ev_nums})
        if (located or linked_evidence) and miss:
            ans["number_check"] = {"numbers_not_in_evidence": miss}
            change_log.append("%s: answer numbers %s not found in its quoted evidence" % (qid, miss))
            if ans["kind"] == "question" and ans["status"] == "supported":
                ans["status"] = "partially_supported"
        answers.append(ans)
    for it in items:
        if it["item_id"] not in used and it["item_id"] not in [x["question_id"] for x in answers]:
            answers.append({"question_id": it["item_id"], "kind": it["kind"], "question": it["text"], "answer": None,
                            "status": "cannot_determine", "claim_ids": [], "evidence": [],
                            "status_note": "the draft gave no answer for this case item"})
            change_log.append("%s: no answer in draft; recorded as cannot_determine" % it["item_id"])
    order = {it["item_id"]: k for k, it in enumerate(items)}
    answers.sort(key=lambda x: order.get(x["question_id"], 10 ** 6))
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
    unanswered = [a["question_id"] for a in answers if a["status"] == "cannot_determine"]
    if not pack["sources"] or all(s["paragraph_count"] == 0 for s in pack["sources"]):
        run_status, reason = "cannot_determine", "no readable source text: " + "; ".join(problems)
    elif items and n == 0:
        if unanswered:
            run_status = "partial"
            reason = "%d of %d case items decided; undecided: %s" % (len(answers) - len(unanswered), len(items),
                                                                    ", ".join(unanswered))
        else:
            run_status = "success" if not problems else "partial"
            reason = "all %d case items answered with located evidence or marked not_reported" % len(items)
    elif n == 0:
        run_status, reason = "partial", "no claims were extracted"
    elif unanswered:
        run_status = "partial"
        reason = "%d claims; case items without a decided answer: %s" % (n, ", ".join(unanswered))
    elif supported == n and not problems:
        run_status, reason = "success", "%d claims, all with located evidence" % n
    else:
        run_status = "partial"
        reason = "%d of %d claims supported or partially supported" % (supported, n)
        if problems:
            reason += "; material problems: " + " | ".join(problems)
    if isinstance(draft, dict) and draft.get("run_status") in ("refused", "failed"):
        run_status, reason = draft["run_status"], draft.get("status_reason") or reason
    if run_status == "success" and any(a.get("number_check") for a in answers if a["kind"] == "question"):
        run_status, reason = "partial", "Some answer values are missing from the quoted evidence."
    scope_gaps = []
    if run_status in ("success", "partial") and not items:
        coverage = _scope_coverage(pack.get("requested_blocks", []), index, claims)
        gaps = [block for block in coverage if not block["with_evidence"]]
        if gaps:
            run_status = "partial"
            scope_gaps = [block["label"] for block in gaps]
            reason += ". Requested scope still incomplete: " + ", ".join(scope_gaps) + "."
            for block in gaps:
                prefix = "No supported finding saved for " if block["first_pid"] else "No source block located for "
                uncertainties.append(prefix + block["label"] + ".")
    if run_status == "success" and checkpoint:
        run_status, reason = "partial", "Validated draft saved. Finalization completes the review and report."
    created = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    result = {
        "case_id": pack["case_id"], "run_status": run_status, "status_reason": reason,
        "task_summary": draft.get("task_summary") if isinstance(draft, dict) else None,
        "sources": [{k: v for k, v in s.items() if k != "text" or v} for s in pack["sources"]],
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
    if scope_gaps:
        result["scope_gaps"] = scope_gaps
    if checkpoint:
        if claims or os.path.isfile(os.path.join(output, "claims.json")):
            del result["exports"]["report"]
        else:
            result["exports"] = {}
    else:
        try:
            docs_by_sid = {s["source_id"]: docs[i] for i, s in enumerate(pack["sources"]) if i < len(docs)}
            shots, why = snapshot.render(claims + answers, pack["sources"], output,
                                         text_of=lambda sid: " ".join(p["text"] for p in
                                                                     docs_by_sid.get(sid, {}).get("paragraphs", [])))
        except Exception as e:  # screenshots are a convenience; never fail the run for them
            shots, why = [], "screenshot error: %s" % str(e)[:200]
        result["exports"]["evidence_screenshots"] = {"count": len(shots), "dir": "evidence/" if shots else None,
                                                     "note": why}
    contract = pack.get("contract_raw")
    if contract is None and pack.get("contract_fields"):
        contract = [f["name"] for f in pack["contract_fields"]]
    delivered = project_contract(contract, result, draft, task_items=items)
    if checkpoint:
        os.makedirs(output, exist_ok=True)
        artifacts = _core_exports(result, vocab, created) if result["exports"] else {}
        artifacts["result.json"] = json.dumps(delivered, ensure_ascii=False, indent=2)
        _publish_artifacts(output, artifacts, invalidate=os.path.join(work, "result.sha256"))
    else:
        write_all(result, vocab, output, created, delivered, guard_work=work if guarded else None)
    return result if canonical else delivered


def project_contract(contract, result, draft, *, task_items=None):
    """Project the requested representation without changing rows consumed by RDF and CSV exports."""
    if not contract:
        return result
    specs = contract.get("properties") if isinstance(contract, dict) else None
    strict = isinstance(specs, dict) and contract.get("additionalProperties") is False
    field_defs = caseio.contract_fields(contract)
    np_ids = {c["claim_id"]: export.np_id(result["case_id"], c) for c in result["claims"]
              if c["support_status"] in ("supported", "partially_supported")}
    global_pool = shape.pools(result)
    taken = []

    def project():
        filled, missing = shape.fill(contract, result, np_ids, task_items=task_items)
        for field in field_defs:
            name = field["name"]
            spec = specs.get(name) if isinstance(specs, dict) else (
                contract.get(name) if isinstance(contract, dict) else None)
            val = draft.get(name)
            if (filled.get(name) is None and val is not None and name not in result and
                    shape.key_for(name, field.get("description"), global_pool) is None and
                    not shape.validation_errors(val, spec, name)):
                filled[name] = val
                missing = [m for m in missing if m != name]
                taken.append(name)
        if strict and "case_id" not in specs:
            filled["case_id"] = result["case_id"]
        invalid = [x[2:] if x.startswith("$.") else x
                   for x in shape.validation_errors(filled, contract, "$")] if specs else []
        return filled, missing, invalid

    try:
        filled, missing, invalid = project()
    except Exception as e:
        missing = invalid = [field["name"] for field in field_defs]
        filled = {name: None for name in missing}
        result["change_log"].append("contract projection failed: %s" % str(e)[:160])
    if invalid and result["run_status"] in ("success", "partial"):
        result["run_status"] = "partial"
        result["status_reason"] += " The requested result schema has unresolved fields."
    for name in dict.fromkeys(taken):
        result["change_log"].append("contract field '%s' taken from the draft as written" % name)
    unresolved = list(dict.fromkeys(missing + invalid))
    for path in unresolved:
        result["uncertainties"].append("contract field '%s' has no usable value in this run" % path)
    if unresolved or taken:
        try:
            filled, missing, invalid = project()
        except Exception:
            pass
    result["contract_check"] = {"fields": [field["name"] for field in field_defs],
                                 "unfilled_paths": list(dict.fromkeys(missing + invalid)),
                                 "invalid_paths": invalid}
    if strict:
        return filled
    # An optional explicitly typed field can be absent. Keep that omission even if a native field shares its name.
    delivered = {k: v for k, v in result.items() if k not in (specs or {})}
    delivered.update(filled)
    return delivered


def _publish_artifacts(output, artifacts, *, invalidate=None):
    """Stage all text first, then replace each complete file in caller-supplied order."""
    with tempfile.TemporaryDirectory(dir=output, prefix=".nanopub-") as staging:
        for name, contents in artifacts.items():
            with open(os.path.join(staging, name), "w", encoding="utf-8", newline="\n") as stream:
                stream.write(contents)
        if invalidate is not None:
            # Once any artifact changes, a previous final hash cannot restore the old result.
            try:
                os.unlink(invalidate)
            except FileNotFoundError:
                pass
        for name in artifacts:
            os.replace(os.path.join(staging, name), os.path.join(output, name))


def _write_result(output, result):
    text = json.dumps(result, ensure_ascii=False, indent=2)
    _publish_artifacts(output, {"result.json": text})
    return text


def _core_exports(result, vocab, created):
    return {
        "claims.json": json.dumps({"case_id": result["case_id"], "claims": result["claims"],
                                   "sources": result["sources"]}, ensure_ascii=False, indent=2),
        "claims.jsonl": "\n".join(json.dumps(c, ensure_ascii=False) for c in result["claims"]) + "\n",
        "nanopubs.trig": export.trig(result, vocab, created),
        "nanopubs.jsonld": json.dumps(export.jsonld(result, vocab), ensure_ascii=False, indent=2),
        "claims.csv": export.csv_text(result),
    }


def write_all(result, vocab, output, created, delivered, guard_work=None):
    os.makedirs(output, exist_ok=True)
    artifacts = _core_exports(result, vocab, created)
    probs, triples = export.parse_check_trig(artifacts["nanopubs.trig"])
    result["exports"]["trig_check"] = {"problems": probs, "rdflib_triples": triples}
    artifacts["report.md"] = report(result)
    text = json.dumps(delivered, ensure_ascii=False, indent=2)
    artifacts["result.json"] = text
    marker = os.path.join(guard_work, "result.sha256") if guard_work else None
    _publish_artifacts(output, artifacts, invalidate=marker)
    # keep a checked copy outside the output dir so a hand edit of result.json can be detected and undone
    if guard_work:
        _publish_artifacts(guard_work, {"result.checked.json": text,
                                        "result.sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})


def published_result_hash(work, output):
    """Return the digest only when the checked copy and delivered bytes agree."""
    try:
        with open(os.path.join(work, "result.sha256"), encoding="ascii") as stream:
            digest = stream.read(128).strip()
        if (digest == meta.sha256_file(os.path.join(work, "result.checked.json")) ==
                meta.sha256_file(os.path.join(output, "result.json"))):
            return digest
    except (OSError, UnicodeError):
        pass
    return None


def guard(work, output):
    """If result.json differs from the last checked one, restore it and say what was changed."""
    chk, sha = os.path.join(work, "result.checked.json"), os.path.join(work, "result.sha256")
    res = os.path.join(output, "result.json")
    if not (os.path.isfile(chk) and os.path.isfile(sha)):
        return {"status": "no checked result yet; run finalize"}
    if published_result_hash(work, output):
        return {"status": "ok", "result_json": "matches the checked version"}
    try:
        with open(sha, encoding="ascii") as stream:
            expected = stream.read(128).strip()
        if meta.sha256_file(chk) != expected:
            return {"status": "invalid checked copy; run finalize"}
    except (OSError, UnicodeError):
        return {"status": "invalid checked copy; run finalize"}
    changed = []
    try:
        a = caseio.read_json(chk)
        b = caseio.read_json(res)
        changed = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    except Exception:
        changed = ["(result.json unreadable)"]
    with open(chk, encoding="utf-8") as stream:
        _publish_artifacts(output, {"result.json": stream.read()})
    return {"status": "restored", "changed_fields_reverted": changed,
            "note": "result.json had been edited after finalize; the checked version was put back. To change "
                    "content, use np.py add and finalize."}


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
        L.append("**%s** %s%s" % (c["claim_id"], c["statement"],
                                   " (restates %s)" % c["restates"] if c.get("restates") else ""))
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
