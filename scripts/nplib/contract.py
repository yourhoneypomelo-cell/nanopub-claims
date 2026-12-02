"""Project the canonical result onto the case's output_contract.

A contract may be (a) a JSON Schema, (b) an object mapping field names to descriptions, or (c) a list of
field names, in English or Chinese. Every contract field is filled from the canonical result by role
(case id, status, source, assertions, answers, verdicts, evidence, uncertainties) and, inside JSON Schema
objects, by field-name aliases. Fields that cannot be filled are reported, never invented.
"""
import json
import re

from . import textnorm as tn


def key(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(s).lower())


# canonical flat field -> aliases (normalized with key())
FLAT_ALIASES = {
    "id": ["id", "localid", "assertionid", "claimid", "questionid", "qid", "itemid", "statementid", "编号", "序号",
           "问题编号", "断言编号"],
    "np_id": ["npid", "nanopubid", "nanopublicationid", "uri", "iri", "identifier", "npuri", "globalid", "标识符",
              "标识"],
    "text": ["text", "assertion", "assertiontext", "statement", "claim", "claimtext", "content", "sentence",
             "proposition", "aidasentence", "断言", "断言内容", "陈述", "内容", "主张"],
    "subject": ["subject", "subj", "entity", "subjectentity", "主体", "主语", "主题"],
    "predicate": ["predicate", "relation", "relationship", "relationtype", "relationtypeid", "pred", "关系",
                  "谓词", "关系类型"],
    "predicate_iri": ["predicateiri", "relationiri", "predicateuri"],
    "relation_text": ["relationtext", "relationphrase", "predicatetext", "关系原文"],
    "object": ["object", "obj", "value", "target", "客体", "宾语", "对象"],
    "qualifiers": ["qualifiers", "qualifier", "conditions", "condition", "context", "modifiers", "scope",
                   "constraints", "限定", "限定条件", "条件", "限定词"],
    "evidence_quote": ["evidencequote", "quote", "evidencetext", "evidencespan", "span", "excerpt", "supportingtext",
                       "sourcetext", "原文证据", "证据原文", "引文", "原文", "证据片段"],
    "evidence": ["evidence", "evidences", "supportingevidence", "rationale", "证据", "证据列表"],
    "page": ["page", "pages", "pagenumber", "pdfpage", "pageno", "页码", "页", "页数"],
    "page_label": ["pagelabel", "printedpage", "journalpage", "印刷页码", "期刊页码"],
    "section": ["section", "sectiontitle", "heading", "part", "章节", "节", "部分", "所在章节"],
    "paragraph": ["paragraph", "paragraphid", "pid", "para", "段落", "段落编号"],
    "locator": ["locator", "location", "position", "evidencelocation", "anchor", "offsets", "位置", "定位",
                "证据位置", "原文位置"],
    "evidence_type": ["evidencetype", "typeofevidence", "supporttype", "证据类型"],
    "confidence": ["confidence", "confidencescore", "score", "certaintyscore", "置信度", "可信度"],
    "confidence_basis": ["confidencebasis", "basis", "confidencerationale", "justification", "confidencereason",
                         "置信度依据", "依据", "置信依据"],
    "kind": ["kind", "claimtype", "assertiontype", "type", "category", "断言类型", "类型"],
    "certainty": ["certainty", "hedging", "modality", "确定性"],
    "check_status": ["support", "supportstatus", "checkstatus", "verification", "validation", "核验状态", "支持度",
                     "status"],
    "source_ref": ["source", "sourceid", "paper", "doi", "citation", "reference", "来源", "文献"],
    "question": ["question", "questiontext", "query", "问题"],
    "answer": ["answer", "answertext", "response", "result", "答案", "回答", "结论"],
    "status": ["status", "answerstatus", "state", "状态", "回答状态"],
    "verdict": ["verdict", "judgement", "judgment", "label", "decision", "判定", "结论", "核验结论"],
    "explanation": ["explanation", "reason", "reasoning", "justification", "comment", "note", "notes", "说明",
                    "解释", "理由", "备注"],
    "statement": ["statement", "assertion", "claim", "claimtext", "原断言", "待核验断言", "断言"],
    "corrected": ["corrected", "correction", "correctstatement", "修正"],
    "value": ["value", "numericvalue", "数值", "值"],
    "unit": ["unit", "units", "单位"],
    "issues": ["issues", "problems", "warnings", "qualityissues", "问题列表", "质量问题"],
}

GROUPS = {
    "assertion": ["assertion", "claim", "statement", "triple", "断言"],
    "provenance": ["provenance", "evidence", "support", "来源证据", "溯源", "证据"],
    "pubinfo": ["pubinfo", "publicationinfo", "publicationinformation", "metadata", "发布信息"],
}

SOURCE_ALIASES = {
    "title": ["title", "papertitle", "articletitle", "题名", "标题", "论文题名", "题目"],
    "authors": ["authors", "author", "creators", "creator", "作者"],
    "year": ["year", "publicationyear", "pubyear", "date", "publicationdate", "年份", "年", "发表年份"],
    "doi": ["doi"],
    "version": ["version", "articleversion", "revision", "版本"],
    "venue": ["venue", "journal", "conference", "publisher", "container", "期刊", "出版物", "会议"],
    "url": ["url", "link", "uri", "iri", "链接"],
    "arxiv_id": ["arxiv", "arxivid", "eprint"],
    "file": ["file", "filename", "material", "path", "文件", "材料"],
    "sha256": ["sha256", "checksum", "hash", "filehash", "校验值"],
    "pages": ["pages", "pagecount", "numpages", "页数"],
    "language": ["language", "lang", "语言"],
    "found_at": ["foundat", "metadataprovenance", "locations", "元数据定位", "定位"],
}

ROLE_PATTERNS = [
    ("case_id", r"^caseid$|^case$|^id$|案例编号|案例"),
    ("status", r"status|state|运行状态|状态"),
    ("verdicts", r"verdict|verification|verif|judg|判定|核验|核查"),
    ("answers", r"answer|qa|response|回答|答案|问答"),
    ("assertions", r"assertion|claim|nanopub|statement|triple|proposition|knowledge|断言|主张|知识"),
    ("evidence", r"^evidence|证据"),
    ("source", r"source|metadata|bibliograph|citation|reference|paper|document|来源|文献|元数据|出处"),
    ("uncertain", r"uncertain|unresolved|notreported|unknown|undetermin|missing|gap|limitation|note|caveat|不确定|"
                  r"未报告|无法|局限|缺失|备注"),
    ("change_log", r"change|history|log|变更|修改记录"),
    ("summary", r"summary|overview|摘要|总结|概述"),
]


def role_of(name, desc=""):
    k = key(name)
    d = key(desc)
    if k in ("provenance",) and re.search(r"bibliograph|metadata|paper|author|title", str(desc), re.I):
        return "source"
    if k in ("notes",) and re.search(r"uncertain|unresolved|not reported|limit", str(desc), re.I):
        return "uncertain"
    for role, pat in ROLE_PATTERNS:
        if re.search(pat, k):
            return role
    for role, pat in ROLE_PATTERNS:
        if d and re.search(pat, d):
            return role
    return None


def parse_contract(contract):
    """-> (fields, schema_mode, additional_allowed). fields: [(name, spec)] where spec is a sub-schema, a
    description string or None."""
    if isinstance(contract, list):
        return [(str(x), None) for x in contract if isinstance(x, (str, int))], False, True
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            props = contract["properties"]
            names = list(props)
            for r in contract.get("required") or []:
                if r not in props:
                    names.append(r)
            return ([(n, props.get(n)) for n in names], True,
                    contract.get("additionalProperties", True) is not False)
        if contract.get("type") == "object" and not contract.get("properties"):
            return [], True, True
        return [(k, v) for k, v in contract.items()], False, True
    if isinstance(contract, str):
        names = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[\u4e00-\u9fff]{2,}", contract)
        return [(n, None) for n in names], False, True
    return [], False, True


def is_cjk_contract(fields):
    names = [n for n, _ in fields if n != "case_id"]
    return bool(names) and sum(1 for n in names if tn.is_cjk(n)) >= max(1, len(names) // 2)


def enum_of(spec):
    if isinstance(spec, dict):
        if isinstance(spec.get("enum"), list):
            return [str(x) for x in spec["enum"]]
        if isinstance(spec.get("items"), dict) and isinstance(spec["items"].get("enum"), list):
            return [str(x) for x in spec["items"]["enum"]]
    if isinstance(spec, str) and "/" in spec:
        vals = [v.strip() for v in re.split(r"[/|,，、]", spec) if re.fullmatch(r"[a-z_]+", v.strip())]
        if len(vals) >= 2:
            return vals
    return None


STATUS_SYNONYMS = {
    "success": ["success", "succeeded", "complete", "completed", "done", "ok", "成功", "完成"],
    "partial": ["partial", "partially_completed", "incomplete", "部分完成", "部分"],
    "cannot_determine": ["cannot_determine", "undetermined", "unknown", "not_determinable", "无法判断"],
    "refused": ["refused", "declined", "拒答"],
    "failed": ["failed", "error", "failure", "失败"],
}


def map_enum(value, options, synonyms=None):
    if not options:
        return value
    v = str(value)
    if v in options:
        return v
    low = {o.lower(): o for o in options}
    if v.lower() in low:
        return low[v.lower()]
    for syn in (synonyms or {}).get(v, []):
        if syn in low:
            return low[syn]
    if v == "failed" and "cannot_determine" in options:
        return "cannot_determine"
    if v in ("partial", "failed"):
        for o in options:
            if "partial" in o.lower():
                return o
    return options[0]


def schema_type(spec):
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
    return None


def coerce(value, spec):
    t = schema_type(spec)
    if value is None or t is None:
        return value
    try:
        if t == "string":
            if isinstance(value, list):
                return "; ".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in value)
            if isinstance(value, dict):
                return json.dumps(value, ensure_ascii=False)
            return str(value)
        if t == "integer":
            if isinstance(value, list):
                value = value[0] if value else None
            if isinstance(value, str):
                m = re.search(r"-?\d+", value)
                return int(m.group(0)) if m else None
            return int(value) if value is not None else None
        if t == "number":
            if isinstance(value, list):
                value = value[0] if value else None
            if isinstance(value, str):
                m = re.search(r"-?\d+(?:\.\d+)?", value)
                return float(m.group(0)) if m else None
            return float(value)
        if t == "array":
            if isinstance(value, list):
                items = spec.get("items") if isinstance(spec, dict) else None
                return [coerce(v, items) for v in value] if isinstance(items, dict) and schema_type(items) in (
                    "string", "integer", "number") else value
            if isinstance(value, dict):
                return [value]
            return [value]
        if t == "object":
            if isinstance(value, dict):
                return value
            return {"value": value}
        if t == "boolean":
            return bool(value)
    except (TypeError, ValueError):
        return value
    return value


def _alias_lookup(name, flat, aliases):
    k = key(name)
    for canon, names in aliases.items():
        if k == key(canon) or k in names:
            if canon in flat:
                return True, flat[canon]
    # partial match: "evidence_page" -> page, "assertion_text" -> text
    for canon, names in aliases.items():
        for a in names:
            if len(a) >= 4 and (k.endswith(a) or k.startswith(a)) and canon in flat:
                return True, flat[canon]
    return False, None


def project_object(spec, flat, missing, path, aliases=FLAT_ALIASES, groups=None):
    """Fill a JSON Schema object from a flat view."""
    props = spec.get("properties") or {}
    out = {}
    for name, sub in props.items():
        p = "%s.%s" % (path, name)
        t = schema_type(sub)
        if t == "object" and isinstance(sub, dict) and sub.get("properties"):
            out[name] = project_object(sub, flat, missing, p, aliases)
            continue
        ok, val = _alias_lookup(name, flat, aliases)
        if not ok and groups:
            g = key(name)
            for gname, gal in GROUPS.items():
                if g in gal and gname in groups:
                    ok, val = True, groups[gname]
        if not ok:
            missing.append(p)
            val = None
        out[name] = coerce(val, sub)
    return out


ZH_ITEM_KEYS = {
    "id": "编号", "text": "断言", "subject": "主体", "predicate": "关系", "predicate_label": "关系名称",
    "object": "客体", "qualifiers": "限定条件", "evidence_quote": "原文证据", "page": "页码",
    "page_label": "印刷页码", "section": "章节", "paragraph": "段落编号", "locator": "定位",
    "evidence_type": "证据类型", "confidence": "置信度", "confidence_basis": "置信度依据", "np_id": "标识符",
    "question": "问题", "answer": "答案", "status": "状态", "verdict": "判定", "explanation": "说明",
    "statement": "待核验断言", "kind": "断言类型", "certainty": "确定性", "evidence": "证据列表",
    "check_status": "核验状态", "issues": "质量问题", "assertions": "依据断言", "corrected": "修正表述",
    "value": "数值", "unit": "单位", "predicate_iri": "关系IRI", "relation_text": "关系原文", "note": "备注",
}
ZH_SOURCE_KEYS = {"title": "题名", "authors": "作者", "year": "年份", "doi": "DOI", "version": "版本",
                  "venue": "期刊", "url": "链接", "arxiv_id": "arXiv", "file": "文件", "sha256": "SHA256",
                  "pages": "页数", "language": "语言", "found_at": "元数据定位", "citation": "引用格式",
                  "source_id": "来源编号", "page_labels": "页码对照"}


def _zh(d, table):
    return {table.get(k, k): v for k, v in d.items()}


def project(contract, canon, views, fields_override=None):
    """Return (result, report). ``views`` holds flat lists: assertions, answers, verdicts, evidence, source."""
    fields, schema_mode, extra_ok = parse_contract(contract)
    zh = is_cjk_contract(fields)
    out, missing, roles = {}, [], {}
    fields_override = fields_override or {}
    for name, spec in fields:
        desc = spec if isinstance(spec, str) else (spec.get("description", "") if isinstance(spec, dict) else "")
        role = role_of(name, desc)
        roles[name] = role
        t = schema_type(spec)
        if name in fields_override:
            out[name] = coerce(fields_override[name], spec) if isinstance(spec, dict) else fields_override[name]
            continue
        if role == "case_id":
            out[name] = canon.get("case_id")
        elif role == "status":
            opts = enum_of(spec)
            out[name] = map_enum(canon["status"], opts, STATUS_SYNONYMS) if opts else canon["status"]
        elif role == "source":
            src = views["source"]
            if isinstance(spec, dict) and spec.get("properties"):
                out[name] = project_object(spec, src, missing, name, SOURCE_ALIASES)
            elif t == "array" or (key(name).endswith("s") and key(name) not in ("pubinfo",)):
                out[name] = views["sources"] if not zh else [_zh(s, ZH_SOURCE_KEYS) for s in views["sources"]]
            else:
                out[name] = _zh(src, ZH_SOURCE_KEYS) if zh else src
        elif role in ("assertions", "answers", "verdicts", "evidence"):
            rows = views[role]
            item = spec.get("items") if isinstance(spec, dict) else None
            all_roles = {role_of(n, s if isinstance(s, str) else "") for n, s in fields}
            if role == "assertions":
                if "answers" not in all_roles:
                    rows = rows + views.get("answer_assertions", [])
                if "verdicts" not in all_roles:
                    rows = rows + views.get("verdict_assertions", [])
            if isinstance(item, dict) and item.get("properties"):
                out[name] = [project_object(item, r, missing, "%s[]" % name, groups=r.get("_groups"))
                             for r in rows]
            else:
                clean = [{k: v for k, v in r.items() if not k.startswith("_") and not (
                    k == "evidence" and r.get("_single_ev"))} for r in rows]
                out[name] = [_zh(r, ZH_ITEM_KEYS) for r in clean] if zh else clean
        elif role == "uncertain":
            vals = views["uncertain"]
            if t == "string" or (isinstance(spec, dict) and schema_type(spec) == "string"):
                out[name] = "; ".join(u["text"] for u in vals) or "none"
            elif isinstance(spec, dict) and schema_type(spec.get("items") or {}) == "string":
                out[name] = [u["text"] for u in vals]
            else:
                out[name] = [_zh(u, {"item": "对象", "type": "类型", "text": "说明"}) for u in vals] if zh else vals
        elif role == "change_log":
            out[name] = canon.get("change_log")
        elif role == "summary":
            out[name] = canon.get("summary")
        else:
            out[name] = None
            missing.append(name)
        if isinstance(spec, dict) and name in out and role not in ("assertions", "answers", "verdicts"):
            out[name] = coerce(out[name], spec)
    present_roles = set(roles.values())
    extras = {}
    if extra_ok:
        if "status" not in present_roles:
            extras["run_status"] = canon["status"]
        extras["status_reason"] = canon.get("status_reason")
        if "uncertain" not in present_roles:
            extras["uncertainties"] = views["uncertain"]
        if "source" not in present_roles:
            extras["source"] = views["source"]
        for role in ("assertions", "answers", "verdicts"):
            if role not in present_roles and views[role]:
                extras[role] = [{k: v for k, v in r.items() if not k.startswith("_") and not (
                    k == "evidence" and r.get("_single_ev"))} for r in views[role]]
        if canon.get("quality_summary"):
            extras["quality_summary"] = canon["quality_summary"]
        extras["limitations"] = canon.get("limitations")
        extras["change_log"] = canon.get("change_log")
        extras["exports"] = canon.get("exports")
        extras["generated_by"] = canon.get("generated_by")
        for k, v in extras.items():
            if k not in out and v not in (None, [], {}):
                out[k] = v
    if "case_id" not in out:
        out = dict([("case_id", canon.get("case_id"))] + list(out.items())) if extra_ok else out
    report = {"fields": [n for n, _ in fields], "roles": roles, "unfilled": missing, "schema": schema_mode,
              "zh_keys": zh}
    if schema_mode and isinstance(contract, dict):
        report["violations"] = validate(out, contract)
    return out, report


def validate(value, schema, path="$", out=None, depth=0):
    """Small JSON Schema subset: type, required, enum, properties, items, additionalProperties=false."""
    out = [] if out is None else out
    if depth > 12 or not isinstance(schema, dict) or len(out) > 40:
        return out
    t = schema_type(schema)
    types = schema.get("type") if isinstance(schema.get("type"), list) else [t] if t else []
    checks = {"string": str, "integer": int, "number": (int, float), "array": list, "object": dict,
              "boolean": bool}
    if types and value is not None:
        ok = any(isinstance(value, checks.get(x, object)) and not (x in ("integer", "number")
                                                                   and isinstance(value, bool)) for x in types)
        if not ok:
            out.append("%s: expected %s" % (path, "/".join(types)))
            return out
    if value is None and types and "null" not in types:
        out.append("%s: null" % path)
        return out
    if isinstance(schema.get("enum"), list) and value is not None and value not in schema["enum"]:
        out.append("%s: %r not in enum" % (path, value))
    if isinstance(value, dict):
        for r in schema.get("required") or []:
            if r not in value:
                out.append("%s.%s: required" % (path, r))
        props = schema.get("properties") or {}
        for k, v in value.items():
            if k in props:
                validate(v, props[k], "%s.%s" % (path, k), out, depth + 1)
            elif schema.get("additionalProperties") is False:
                out.append("%s.%s: not allowed" % (path, k))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value[:200]):
            validate(v, schema["items"], "%s[%d]" % (path, i), out, depth + 1)
    return out
