"""Fill a case's output_contract from our result, recursively, by field name and meaning.

The contract may be a JSON Schema (nested objects/arrays), a {name: description} dict, a list of names or
of {name, description} dicts. For each field we look for a value in a per-context "pool" of facts (one pool
per claim, per answer, per evidence item, plus a global one), matching on the field name and words of its
description through a synonym table. Arrays of objects are built from the right row type (claims, answers,
evidence, sources) chosen by the field name. Nothing is invented: an unmatched field is null and reported.
"""
import math
import re

from . import textnorm as tn

SYN = [
    # (pool key, patterns that name it)
    ("case_id", r"case.?id|^case$"),
    ("np_id", r"np.?id|nanopub.?(id|uri|iri)|^uri$|^iri$"),
    ("claim_id", r"claim.?id|assertion.?id|statement.?id|^id$|item.?id|^no$|^number$|序号|编号"),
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
    ("source_id", r"^source.?id$|^document.?id$"),
    ("source_ref", r"source|paper|citation|reference|provenance.?source|来源|出处"),
    ("run_status", r"run.?status|^status$|overall.?status|运行状态|状态"),
    ("status_reason", r"status.?reason|reason|message"),
    ("uncertainties", r"uncertain|unresolved|unknown|open|not.?determin|caveat|issues|不确定|未解决"),
    ("not_reported", r"not.?reported|^missing$|^absent$|未报告"),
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
    return (str(name or "") + " " + str(desc or "")).lower().strip()


def key_for(name, desc=None, pool=None):
    n = str(name or "").lower()
    if pool is not None and n in pool and not n.startswith("_"):
        return n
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


def _source_ids(evidence):
    return list(dict.fromkeys(e["source_id"] for e in evidence
                             if e.get("source_id") and e.get("match") in ("exact", "fuzzy")))


def _owned_fields(pool, result, evidence, owner):
    ids = _source_ids(evidence)
    src = next((s for s in result.get("sources") or [] if ids and s.get("source_id") == ids[0]), {})
    return {**pools(result), **source_pool(src), **pool, "_source_ids": ids,
            "_owned_evidence": evidence, "_owner": owner}


def pools(result):
    src = (result.get("sources") or [{}])[0] if result.get("sources") else {}
    g = {"case_id": result.get("case_id"), "run_status": result.get("run_status"),
         "status_reason": result.get("status_reason"), "uncertainties": result.get("uncertainties"),
         "limitations": result.get("limitations"), "change_log": result.get("change_log"),
         "quality": result.get("quality_summary"), "exports": result.get("exports"),
         "not_reported": [a for a in result.get("answers") or [] if a.get("status") == "not_reported"] or [
             u for u in result.get("uncertainties") or [] if "not_reported" in u]}
    g.update(_source_pool(src, src.get("metadata") or {}))
    g["metadata"] = src.get("metadata")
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
         "quality": c.get("quality_issues")}
    return _owned_fields(p, result, c.get("evidence") or [], c.get("claim_id"))


def answer_pool(a, result):
    e = _first_ev(a)
    p = {"claim_id": a.get("question_id"), "question_id": a.get("question_id"), "question": a.get("question"),
         "statement": a.get("question"), "answer": a.get("answer"), "verdict": a.get("verdict") or a.get("status"),
         "support_status": a.get("status"), "evidence_quote": e.get("span"), "evidence_type": e.get("evidence_type"),
         "page": e.get("page"), "paragraph_id": e.get("pid"), "section": e.get("section"),
         "location": {"page": e.get("page"), "paragraph_id": e.get("pid"), "section": e.get("section")} if e else None,
         "reasoning": a.get("reasoning") or a.get("status_note"),
         "confidence": None}
    return _owned_fields(p, result, a.get("evidence") or [], a.get("question_id"))


def evidence_pool(e, owner, result):
    p = {"claim_id": owner, "question_id": owner, "evidence_quote": e.get("span")
         if e.get("match") in ("exact", "fuzzy") else None,
         "evidence_type": e.get("evidence_type"), "page": e.get("page"), "paragraph_id": e.get("pid"),
         "section": e.get("section"), "location": {"source_id": e.get("source_id"), "page": e.get("page"),
                                                   "paragraph_id": e.get("pid")} if e.get("pid") else None,
         "support_status": e.get("match"), "confidence": e.get("similarity"),
         "quote_submitted": e.get("quote_submitted")}
    return _owned_fields(p, result, [e], owner)


def source_pool(s):
    p = _source_pool(s, s.get("metadata") or {})
    p["metadata"] = s.get("metadata")
    p["_source_ids"] = [s["source_id"]] if s.get("source_id") else []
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
    meta = {"type", "description", "desc", "required", "enum", "const", "items", "default", "format",
            "title", "examples", "minItems", "maxItems", "minimum", "maximum", "minLength", "maxLength", "pattern",
            "$ref", "$id", "$schema", "$defs", "additionalProperties", "name", "field"}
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


ENUM_ALIASES = {
    "success": {"ok", "completed", "complete", "done", "passed"},
    "partial": {"partially_completed", "incomplete"},
    "failed": {"error", "errored"},
    "cannot_determine": {"unknown", "undetermined"},
    "supported": {"true", "entailed"},
    "contradicted": {"refuted", "false"},
    "not_reported": {"not_enough_info", "nei", "unverifiable"},
    "partially_supported": {"partial"},
}


def _same_value(a, b):
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _typed(v, t):
    if isinstance(t, list):
        return any(_typed(v, choice) for choice in t)
    if t == "null":
        return v is None
    if t in ("integer", "number"):
        if type(v) is int:
            return True
        return type(v) is float and math.isfinite(v) and (t == "number" or v.is_integer())
    cls = {"string": str, "array": list, "object": dict, "boolean": bool}.get(t)
    return cls is None or isinstance(v, cls)


def validation_errors(value, spec, path):
    """Check the structural schema keywords used by contract projections."""
    if not isinstance(spec, dict):
        return []
    if not _typed(value, spec.get("type")):
        return [path]
    enum = spec.get("enum")
    if isinstance(enum, list) and not any(_same_value(value, item) for item in enum):
        return [path]
    if "const" in spec and not _same_value(value, spec["const"]):
        return [path]
    if isinstance(value, str):
        pattern = spec.get("pattern")
        if isinstance(pattern, str) and not re.search(pattern, value):
            return [path]
    if isinstance(value, dict):
        props = spec.get("properties") or {}
        required = spec.get("required")
        errors = [path + "." + key for key in required if key not in value] if isinstance(required, list) else []
        if spec.get("additionalProperties") is False:
            errors.extend(path + "." + key for key in value if key not in props)
        for key, val in value.items():
            errors.extend(validation_errors(val, props.get(key), path + "." + key))
        return errors
    if isinstance(value, list):
        if len(value) < spec.get("minItems", 0) or len(value) > spec.get("maxItems", len(value)):
            return [path]
        return [p for pos, row in enumerate(value)
                for p in validation_errors(row, spec.get("items"), f"{path}[{pos}]")]
    return []


def _coerce(v, spec):
    t = _type(spec)
    enum = spec.get("enum") if isinstance(spec, dict) else None
    if isinstance(enum, list) and not any(_same_value(v, item) for item in enum):
        if not isinstance(v, str):
            return None
        s = v.casefold()
        return next((e for e in enum if isinstance(e, str) and (
            e.casefold() == s or s in ENUM_ALIASES.get(e.casefold(), ()) or e.casefold() in ENUM_ALIASES.get(s, ()))
            and _typed(e, spec.get("type"))), None)
    if v is None:
        return None
    if t == "string" and not isinstance(v, str):
        if isinstance(v, list):
            v = "; ".join(str(x.get("value") if isinstance(x, dict) and "value" in x else x) for x in v)
        elif isinstance(v, dict):
            v = ", ".join("%s=%s" % (k, x) for k, x in v.items() if x is not None)
        else:
            v = str(v)
    elif t in ("number", "integer") and isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"[+-]?\d+", s):
            try:
                v = int(s)
            except ValueError:
                return None
        elif re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?", s, re.I):
            v = float(s)
    elif t == "array" and not isinstance(v, list):
        v = [v]
    return v if _typed(v, t) else None


def _rows_for(name, desc):
    n = _words(name, "")
    if n.replace(" ", "") in ("nanopublication", "nanopublications", "nanopub", "nanopubs"):
        return "nanopublications"
    if n in ("claims", "answers", "sources", "evidence"):
        return n
    for text in (n, _words("", desc)):
        for kind, pattern in ROW_FIELDS:
            if re.search(pattern, text, re.I):
                return kind
    return None


def build(name, spec, pool, result, np_ids, missing, path):
    t = _type(spec)
    desc = _desc(spec)
    if t == "object" or (t is None and _props(spec) and isinstance(spec, dict) and not desc):
        sub = _props(spec)
        if not sub:
            lookup = "metadata" if re.search(SINGLE_SOURCE, str(name or ""), re.I) else key_for(name, desc, pool)
            value = _coerce(pool.get(lookup), spec)
            if value is None:
                missing.append(path)
            return value
        return _build_object(sub, spec, pool, result, np_ids, missing, path)
    if t == "array":
        items = spec.get("items") if isinstance(spec, dict) else (spec[0] if isinstance(spec, list) and spec else None)
        kind = _rows_for(name, desc)
        if kind is None:
            k = key_for(name, desc, pool)
            v = pool.get(k) if k else None
            v = _coerce(v, spec)
            if v is None:
                missing.append(path)
            if isinstance(v, list) and isinstance(items, dict):
                return [_coerce(item, items) for item in v]
            return v
        item_fields = _props(items)
        rows = _assertion_rows(name, desc, item_fields, result, np_ids, missing, path) if kind == "claims" else None
        if rows is None:
            rows = rows_of(kind, result, np_ids, pool)
        else:
            kind = "answers"
        if item_fields or _type(items) == "object":
            if item_fields:
                return [_build_object(item_fields, items, r["pool"], result, np_ids, missing, path + "[]")
                        for r in rows]
            return [r["raw"] for r in rows]
        scalar = {"claims": "statement", "nanopublications": "statement", "answers": "answer",
                  "evidence": "evidence_quote", "sources": "title"}
        if _type(items) not in (None, "array") or isinstance(items, dict) and "enum" in items:
            values = [_coerce(r["pool"].get(scalar[kind]), items) for r in rows]
            if any(v is None for v in values) and not _typed(None, items.get("type")):
                missing.append(path + "[]")
            return values
        return [r["raw"] for r in rows]
    k = key_for(name, desc, pool)
    if k is None:
        missing.append(path)
        return None
    v = pool.get(k)
    if v is None and k == "uncertainties":
        v = []
    v = _coerce(v, spec)
    if v is None:
        missing.append(path)
    return v


def _build_object(fields, spec, pool, result, np_ids, missing, path):
    out = {}
    explicit = isinstance(spec, dict) and isinstance(spec.get("properties"), dict)
    required = (spec.get("required") or []) if explicit else []
    for name, field in fields:
        field_path = path + "." + str(name) if path else str(name)
        value = build(name, field, pool, result, np_ids, missing, field_path)
        if explicit and name not in required and value is None and validation_errors(value, field, field_path):
            continue
        out[name] = value
    return out


def rows_of(kind, result, np_ids, scope=None):
    scope = scope or {}
    if kind == "nanopublications":
        return [{"raw": dict(c, np_id=np_ids[c["claim_id"]]), "pool": claim_pool(c, result, np_ids[c["claim_id"]])}
                for c in result.get("claims") or [] if c["claim_id"] in np_ids]
    if kind == "claims":
        return [{"raw": c, "pool": claim_pool(c, result, np_ids.get(c["claim_id"]))} for c in result.get("claims") or []]
    if kind == "answers":
        return [{"raw": a, "pool": answer_pool(a, result)} for a in result.get("answers") or []]
    if kind == "evidence":
        out = []
        owners = [(scope.get("_owner"), scope["_owned_evidence"])] if "_owned_evidence" in scope else [
            (c.get("claim_id") or c.get("question_id"), c.get("evidence") or [])
            for c in (result.get("claims") or []) + (result.get("answers") or [])]
        for owner, evidence in owners:
            for e in evidence:
                out.append({"raw": dict(e, owner=owner), "pool": evidence_pool(e, owner, result)})
        return out
    if kind == "sources":
        source_ids = scope.get("_source_ids")
        return [{"raw": s, "pool": source_pool(s)} for s in result.get("sources") or []
                if source_ids is None or s.get("source_id") in source_ids]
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


LEGACY_ASSERTION_LISTS = {"assertions", "claims", "statements", "assertion list", "claim list", "statement list",
                          "assertions list", "claims list", "statements list", "断言列表", "陈述列表"}
ATOMIC_REQUIREMENTS = re.compile(
    r"\b(?:atomic|nanopublications?|nanopubs?|triples?|subject|predicate|relationships?|relations?|object|confidence)\b|"
    r"原子|三元组|纳米出版|主体|主语|谓词|客体|宾语|关系|置信", re.I,
)
QUESTION_FINDING_STATUSES = {"supported", "partially_supported"}


def _question_findings(answers):
    located_answers = []
    for answer in answers:
        response = answer.get("answer")
        if (answer.get("status") not in QUESTION_FINDING_STATUSES or answer.get("number_check")
                or answer.get("verdict") or response is None or not str(response).strip()):
            continue
        evidence = [e for e in answer.get("evidence") or [] if e.get("match") in ("exact", "fuzzy")]
        if any(e.get("stance") == "contradicts" for e in evidence):
            continue
        supporting = [e for e in evidence if e.get("span") and e.get("pid") and e.get("source_id")
                      and type(e.get("page")) is int and e["page"] > 0 and e.get("stance") == "supports"]
        if supporting:
            located_answers.append(dict(answer, evidence=supporting))
    return located_answers


def _assertion_rows(name, desc, fields, result, np_ids, missing, path):
    """Route an assertion alias by the requested item kind and shape."""
    label = re.sub(r"[\s_-]+", " ", _words(name, ""))
    answers = result.get("_task_answers", result.get("answers") or [])
    keys = {key_for(field) for field, _ in fields}
    if (result.get("claims") or not answers or label not in LEGACY_ASSERTION_LISTS
            or ATOMIC_REQUIREMENTS.search(desc) or keys & {"subject", "predicate", "object", "np_id"}):
        return None
    questions = [a for a in answers if a.get("kind") == "question"]
    verdicts = [a for a in answers if a.get("kind") == "assertion"]
    if "verdict" in keys and verdicts:
        return rows_of("answers", dict(result, answers=verdicts), np_ids)
    if keys & {"answer", "question", "question_id"} and questions:
        return rows_of("answers", dict(result, answers=questions), np_ids)
    bare = label in ("assertions", "statements")
    if bare and verdicts:
        return rows_of("answers", dict(result, answers=verdicts), np_ids)
    evidence_list = (re.search(r"\b(?:evidence|quote|quotation|excerpt)\b|原文|证据|引文", desc, re.I)
                     and re.search(r"\bpages?\b|\bpage_(?:number|no)\b|页码|页号", desc, re.I))
    if not questions or verdicts or not (evidence_list or (bare and not fields and not desc)):
        return None
    findings = _question_findings(questions)
    if len(findings) < sum(a.get("status") in QUESTION_FINDING_STATUSES for a in questions):
        missing.append(path)
    rows = rows_of("answers", dict(result, answers=findings), np_ids)
    for row in rows:
        row["pool"]["statement"] = row["pool"]["answer"]
    return rows


def fill(contract, result, np_ids, *, task_items=None):
    """Return ({field: value}, [missing paths]) for the top-level contract fields."""
    missing = []
    if task_items is not None:
        item_keys = {(item["item_id"], item["kind"]) for item in task_items}
        result = dict(result, _task_answers=[a for a in result.get("answers") or []
                                             if (a.get("question_id"), a.get("kind")) in item_keys])
    g = pools(result)
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        return _build_object(_props(contract), contract, g, result, np_ids, missing, ""), missing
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
            kind_by_name = _rows_for(name, "")
            kind = kind_by_name or _rows_for(name, desc)
            k = key_for(name, "", g) or key_for(name, desc, g)
            if kind_by_name and not (kind_by_name == "sources" and re.search(SINGLE_SOURCE, name, re.I) and
                                     name.casefold() != "sources"):
                sub = _desc_fields(desc)
                rows = (_assertion_rows(name, desc, (), result, np_ids, missing, name)
                        if kind_by_name == "claims" else None)
                if rows is None:
                    rows = rows_of(kind_by_name, result, np_ids)
                if sub:
                    spec_obj = {"type": "object", "properties": {f: {} for f in sub}}
                    out[name] = [build(None, spec_obj, r["pool"], result, np_ids, missing, name + "[]") for r in rows]
                    for row, r in zip(out[name], rows):
                        row.setdefault("evidence", r["pool"].get("_owned_evidence"))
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
