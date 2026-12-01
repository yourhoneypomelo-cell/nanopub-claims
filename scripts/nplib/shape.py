"""Fill a case's output_contract from our result, recursively, by field name and meaning.

The contract may be a JSON Schema (nested objects/arrays), a {name: description} dict, a list of names or
of {name, description} dicts. For each field we look for a value in a per-context "pool" of facts (one pool
per claim, per answer, per evidence item, plus a global one), matching on the field name and words of its
description through a synonym table. Arrays of objects are built from the right row type (claims, answers,
evidence, sources) chosen by the field name. Nothing is invented: an unmatched field is null and reported.
"""
import re

from . import textnorm as tn

SYN = [
    # (pool key, patterns that name it)
    ("case_id", r"case.?id|^case$"),
    ("np_id", r"np.?id|nanopub.?(id|uri|iri)|^uri$|^iri$"),
    ("claim_id", r"claim.?id|assertion.?id|statement.?id|^id$|item.?id|^no$|number|序号|编号"),
    ("question_id", r"question.?id|q.?id|query.?id"),
    ("question", r"^question$|^query$|问题"),
    ("answer", r"^answer$|^response$|答案|回答"),
    ("verdict", r"verdict|judg(e)?ment|label|decision|判定|结论$"),
    ("statement", r"statement|assertion.?text|claim.?text|^text$|^claim$|^assertion$|content|sentence|断言|陈述"),
    ("subject", r"^subject$|subj|主体|主语"),
    ("predicate", r"predicate|relation(ship)?(.?type)?$|^rel$|关系|谓词"),
    ("object", r"^object$|^obj$|客体|宾语"),
    ("qualifiers", r"qualifier|condition|context|scope|限定|条件"),
    ("claim_type", r"claim.?type|assertion.?type|^type$|category|类型"),
    ("certainty", r"certainty|modality|hedg|negat|确定性"),
    ("evidence_quote", r"quote|span|evidence.?(text|snippet|excerpt|sentence)|snippet|excerpt|原文|证据片段|引文"),
    ("evidence_type", r"evidence.?type|support.?type|证据类型"),
    ("page", r"^page|page.?(no|number)|页"),
    ("paragraph_id", r"paragraph|para.?id|location.?id|段落"),
    ("section", r"section|heading|章节"),
    ("location", r"location|locator|position|anchor|位置|定位"),
    ("confidence", r"^confidence$|^score$|置信"),
    ("confidence_basis", r"confidence.?(basis|reason|rationale)|basis|rationale|justification|依据"),
    ("support_status", r"support|^status$|state|支持"),
    ("reasoning", r"reason(ing)?|explanation|note|comment|说明|理由"),
    ("title", r"title|标题|题名"),
    ("authors", r"author|creator|作者"),
    ("year", r"year|date|published|年份|日期"),
    ("doi", r"^doi$"),
    ("arxiv_id", r"arxiv"),
    ("venue", r"venue|journal|container|conference|期刊"),
    ("version", r"version|版本"),
    ("url", r"url|link|landing"),
    ("identifier", r"identifier|^ids?$|标识"),
    ("sha256", r"sha|hash|checksum"),
    ("file", r"file|path|文件"),
    ("source_ref", r"source|paper|citation|reference|provenance.?source|来源|出处"),
    ("run_status", r"run.?status|^status$|overall.?status|运行状态|状态"),
    ("status_reason", r"status.?reason|reason|message"),
    ("uncertainties", r"uncertain|unresolved|unknown|open|not.?determin|caveat|issues|不确定|未解决"),
    ("not_reported", r"not.?reported|missing|absent|未报告"),
    ("limitations", r"limit|限制"),
    ("change_log", r"change|log|修改|变更"),
    ("quality", r"quality|check|validation|质量|校验"),
    ("exports", r"export|serializ|trig|rdf|format"),
]
ROW_FIELDS = [
    ("answers", r"answer|response|verdict|judg|result.?per|per.?(question|item|assertion)|items?$|回答|判定|核验"),
    ("evidence", r"evidence|support|quote|证据"),
    ("sources", r"^sources?$|papers|documents|materials|references|bibliograph|来源|文献"),
    ("claims", r"claim|assertion|statement|nanopub|triple|fact|knowledge|断言|陈述|知识"),
]
SINGLE_SOURCE = r"^(source|paper|document|metadata|source.?metadata|bibliographic|citation|provenance|来源|元数据)"


def _words(name, desc):
    return (str(name or "") + " " + str(desc or "")).lower()


def key_for(name, desc=None, pool=None):
    n = str(name or "").lower()
    for k, pat in SYN:
        if re.search(pat, n, re.I) and (pool is None or k in pool):
            return k
    d = _words("", desc)
    for k, pat in SYN:
        if d.strip() and re.search(pat, d, re.I) and (pool is None or k in pool):
            return k
    return None


def _first_ev(row):
    return next((e for e in row.get("evidence") or [] if e.get("match") in ("exact", "fuzzy")), None) or {}


def pools(result):
    src = (result.get("sources") or [{}])[0] if result.get("sources") else {}
    md = src.get("metadata") or {}
    g = {"case_id": result.get("case_id"), "run_status": result.get("run_status"),
         "status_reason": result.get("status_reason"), "uncertainties": result.get("uncertainties"),
         "limitations": result.get("limitations"), "change_log": result.get("change_log"),
         "quality": result.get("quality_summary"), "exports": result.get("exports"),
         "not_reported": [a for a in result.get("answers") or [] if a.get("status") == "not_reported"] or [
             u for u in result.get("uncertainties") or [] if "not_reported" in u]}
    g.update(_source_pool(src, md))
    return g


def _source_pool(src, md):
    ids = {k: md.get(k) for k in ("doi", "arxiv_id", "pmid", "pmcid", "url") if md.get(k)}
    return {"title": md.get("title"), "authors": md.get("authors"), "year": md.get("year"), "doi": md.get("doi"),
            "arxiv_id": md.get("arxiv_id"), "venue": md.get("venue"), "version": md.get("version"),
            "url": md.get("url"), "identifier": ids or None, "sha256": src.get("sha256"),
            "file": src.get("file"), "source_ref": src.get("iri"), "source_id": src.get("source_id")}


def claim_pool(c, result, np_id):
    e = _first_ev(c)
    p = {"claim_id": c.get("claim_id"), "np_id": np_id, "statement": c.get("statement"), "subject": c.get("subject"),
         "predicate": c.get("relation"), "object": c.get("object"), "qualifiers": c.get("qualifiers"),
         "claim_type": c.get("claim_type"), "certainty": c.get("certainty"), "evidence_quote": e.get("span"),
         "evidence_type": e.get("evidence_type"), "page": e.get("page"), "paragraph_id": e.get("pid"),
         "section": e.get("section"), "location": {"source_id": e.get("source_id"), "page": e.get("page"),
                                                   "paragraph_id": e.get("pid"), "section": e.get("section"),
                                                   "char_start": e.get("char_start"), "char_end": e.get("char_end")}
         if e else None,
         "confidence": c.get("confidence"), "confidence_basis": c.get("confidence_basis"),
         "support_status": c.get("support_status"), "reasoning": c.get("notes"),
         "quality": c.get("quality_issues"), "evidence": c.get("evidence")}
    p.update({k: v for k, v in pools(result).items() if k not in p})
    return p


def answer_pool(a, result):
    e = _first_ev(a)
    p = {"claim_id": a.get("question_id"), "question_id": a.get("question_id"), "question": a.get("question"),
         "statement": a.get("question"), "answer": a.get("answer"), "verdict": a.get("verdict") or a.get("status"),
         "support_status": a.get("status"), "evidence_quote": e.get("span"), "evidence_type": e.get("evidence_type"),
         "page": e.get("page"), "paragraph_id": e.get("pid"), "section": e.get("section"),
         "location": {"page": e.get("page"), "paragraph_id": e.get("pid"), "section": e.get("section")} if e else None,
         "reasoning": a.get("reasoning") or a.get("status_note"), "evidence": a.get("evidence"),
         "confidence": None}
    p.update({k: v for k, v in pools(result).items() if k not in p})
    return p


def evidence_pool(e, owner, result):
    p = {"claim_id": owner, "evidence_quote": e.get("span") or e.get("quote_submitted"),
         "evidence_type": e.get("evidence_type"), "page": e.get("page"), "paragraph_id": e.get("pid"),
         "section": e.get("section"), "location": {"page": e.get("page"), "paragraph_id": e.get("pid")},
         "support_status": e.get("match"), "confidence": e.get("similarity")}
    p.update({k: v for k, v in pools(result).items() if k not in p})
    return p


def source_pool(s):
    p = _source_pool(s, s.get("metadata") or {})
    p["metadata"] = s.get("metadata")
    return p


# ------------------------------------------------------------------ schema walking

def _props(spec):
    """Sub-fields of an object spec as [(name, subspec)]."""
    if not isinstance(spec, dict):
        if isinstance(spec, list):
            return [(x, None) if isinstance(x, str) else (x.get("name") or x.get("field"), x)
                    for x in spec if isinstance(x, (str, dict)) and (isinstance(x, str) or x.get("name") or
                                                                      x.get("field"))]
        return []
    if isinstance(spec.get("properties"), dict):
        return list(spec["properties"].items())
    for k in ("fields", "items_fields", "keys"):
        if isinstance(spec.get(k), (list, dict)):
            return _props(spec[k])
    meta = {"type", "description", "desc", "required", "enum", "items", "default", "format", "title", "examples",
            "minItems", "maxItems", "$ref", "additionalProperties", "name", "field"}
    sub = [(k, v) for k, v in spec.items() if k not in meta]
    return sub


def _type(spec):
    if isinstance(spec, dict):
        t = spec.get("type")
        if isinstance(t, list):
            t = next((x for x in t if x != "null"), None)
        if t:
            return t
        if "properties" in spec:
            return "object"
        if "items" in spec:
            return "array"
        sub = _props(spec)
        if sub and all(isinstance(v, (dict, str, type(None))) for _, v in sub) and not spec.get("description"):
            return "object"
    if isinstance(spec, list):
        return "array" if spec and isinstance(spec[0], (dict, str)) and len(spec) == 1 else "object"
    return None


def _desc(spec):
    if isinstance(spec, dict):
        return spec.get("description") or spec.get("desc") or ""
    return spec if isinstance(spec, str) else ""


def _coerce(v, spec):
    t = _type(spec) if spec is not None else None
    enum = spec.get("enum") if isinstance(spec, dict) else None
    if enum and v is not None and v not in enum:
        s = str(v).lower()
        alias = {"success": ["success", "ok", "completed", "complete", "done"],
                 "partial": ["partial", "partially_completed", "incomplete"],
                 "cannot_determine": ["cannot_determine", "unknown", "undetermined"],
                 "supported": ["supported", "true", "entailed"], "contradicted": ["contradicted", "refuted", "false"],
                 "not_reported": ["not_reported", "not_enough_info", "nei", "unverifiable"],
                 "partially_supported": ["partially_supported", "partial"]}
        for e in enum:
            if str(e).lower() == s or s in alias.get(str(e).lower(), []) or str(e).lower() in alias.get(s, []):
                return e
        for e in enum:
            if str(e).lower() in s or s in str(e).lower():
                return e
        return v
    if t == "string" and v is not None and not isinstance(v, str):
        if isinstance(v, list):
            return "; ".join(str(x.get("value") if isinstance(x, dict) and "value" in x else x) for x in v)
        if isinstance(v, dict):
            return ", ".join("%s=%s" % (k, x) for k, x in v.items() if x is not None)
        return str(v)
    if t in ("number", "integer") and isinstance(v, str):
        m = re.search(r"-?\d+(\.\d+)?", v)
        return (int(float(m.group(0))) if t == "integer" else float(m.group(0))) if m else v
    if t == "array" and v is not None and not isinstance(v, list):
        return [v]
    return v


def _rows_for(name, desc, result, np_ids):
    w = _words(name, desc)
    for kind, pat in ROW_FIELDS:
        if re.search(pat, w, re.I):
            if kind == "claims" and not result.get("claims") and result.get("answers"):
                kind = "answers"
            if kind == "answers" and not result.get("answers") and result.get("claims"):
                kind = "claims"
            return kind
    return None


def build(name, spec, pool, result, np_ids, missing, path):
    t = _type(spec)
    desc = _desc(spec)
    if t == "object" or (t is None and _props(spec) and isinstance(spec, dict) and not desc):
        sub = _props(spec)
        if not sub:
            k = key_for(name, desc, pool)
            return pool.get(k) if k else None
        inner_pool = pool
        if re.search(SINGLE_SOURCE, str(name or ""), re.I) and pool.get("source_id") is None and result.get("sources"):
            inner_pool = dict(pool, **source_pool(result["sources"][0]))
        return {k: build(k, v, inner_pool, result, np_ids, missing, path + "." + str(k)) for k, v in sub}
    if t == "array":
        items = spec.get("items") if isinstance(spec, dict) else (spec[0] if isinstance(spec, list) and spec else None)
        kind = _rows_for(name, desc, result, np_ids)
        if kind is None:
            k = key_for(name, desc, pool)
            v = pool.get(k) if k else None
            if v is None:
                missing.append(path)
            return _coerce(v, spec) if v is not None else []
        rows = rows_of(kind, result, np_ids)
        if items is None or (_type(items) not in ("object", None) and not _props(items)):
            if kind in ("claims", "answers") and _type(items) == "string":
                return [r["pool"].get("statement") or r["pool"].get("answer") for r in rows]
            return [r["raw"] for r in rows]
        return [build(None, items, r["pool"], result, np_ids, missing, path + "[]") for r in rows]
    k = key_for(name, desc, pool)
    if k is None:
        missing.append(path)
        return None
    v = pool.get(k)
    if v is None and k == "uncertainties":
        v = []
    if v is None:
        missing.append(path)
    return _coerce(v, spec)


def rows_of(kind, result, np_ids):
    if kind == "claims":
        return [{"raw": c, "pool": claim_pool(c, result, np_ids.get(c["claim_id"]))} for c in result.get("claims") or []]
    if kind == "answers":
        return [{"raw": a, "pool": answer_pool(a, result)} for a in result.get("answers") or []]
    if kind == "evidence":
        out = []
        for c in (result.get("claims") or []) + (result.get("answers") or []):
            owner = c.get("claim_id") or c.get("question_id")
            for e in c.get("evidence") or []:
                out.append({"raw": dict(e, owner=owner), "pool": evidence_pool(e, owner, result)})
        return out
    if kind == "sources":
        return [{"raw": s, "pool": source_pool(s)} for s in result.get("sources") or []]
    return []


def _desc_fields(desc):
    """'for each assertion: id, verdict (a/b/c), evidence quote, page' -> ['id', 'verdict', 'evidence_quote', 'page']"""
    if not desc or ("," not in desc and ";" not in desc):
        return []
    body = desc.split(":", 1)[1] if ":" in desc else desc
    body = re.sub(r"\([^)]*\)", "", body)
    parts = [p.strip(" .") for p in re.split(r"[,;]| and ", body) if p.strip(" .")]
    if not (2 <= len(parts) <= 12) or any(len(p.split()) > 4 for p in parts):
        return []
    return [re.sub(r"\s+", "_", p.lower()) for p in parts]


def fill(contract, result, np_ids):
    """Return ({field: value}, [missing paths]) for the top-level contract fields."""
    missing = []
    g = pools(result)
    if isinstance(contract, dict) and contract.get("type") == "object" and "properties" not in contract:
        contract = {k: v for k, v in contract.items() if k not in ("type", "required", "description")}
    top = _props(contract) if isinstance(contract, (dict, list)) else []
    if isinstance(contract, str):
        top = [(n, None) for n in re.findall(r"[`\"']?([A-Za-z_][A-Za-z0-9_]{1,60})[`\"']?\s*[:：]", contract)]
    out = {}
    for name, spec in top:
        if not name:
            continue
        if spec is None or isinstance(spec, str):
            desc = spec or ""
            kind_by_name = _rows_for(name, "", result, np_ids)
            kind = kind_by_name or _rows_for(name, desc, result, np_ids)
            k = key_for(name, "", g) or key_for(name, desc, g)
            if kind_by_name:
                sub = _desc_fields(desc)
                rows = rows_of(kind_by_name, result, np_ids)
                if sub:
                    spec_obj = {"type": "object", "properties": {f: {} for f in sub}}
                    out[name] = [build(None, spec_obj, r["pool"], result, np_ids, missing, name + "[]") for r in rows]
                    for row, r in zip(out[name], rows):
                        row.setdefault("evidence", r["pool"].get("evidence"))
                else:
                    out[name] = [r["raw"] for r in rows]
                continue
            if re.search(SINGLE_SOURCE, name, re.I) and result.get("sources"):
                out[name] = dict(result["sources"][0].get("metadata") or {}, sha256=result["sources"][0].get(
                    "sha256"), file=result["sources"][0].get("file"), iri=result["sources"][0].get("iri"))
            elif kind and k not in ("case_id", "run_status", "uncertainties", "not_reported", "limitations",
                                    "change_log"):
                out[name] = [r["raw"] for r in rows_of(kind, result, np_ids)]
            elif k:
                out[name] = g.get(k) if g.get(k) is not None else ([] if k in ("uncertainties", "not_reported")
                                                                    else None)
                if out[name] is None:
                    missing.append(name)
            else:
                out[name] = None
                missing.append(name)
        else:
            out[name] = build(name, spec, g, result, np_ids, missing, name)
    return out, missing
