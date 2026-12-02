#!/usr/bin/env python3
"""nanopub-claims command line.

  prepare            extract the case material, detect metadata and scope, write reading files
  build [files...]   read draft*.json, locate every quote, check, write result.json and exports
  find "phrase"      paragraphs containing a phrase (ids, page, section, snippet)
  page N [--source S1]  layout text of one PDF page (tables keep columns) and a PNG when possible

Defaults: --input /input --work /app/work --output /app/output (env NP_INPUT / NP_WORK / NP_OUTPUT).
Full formats: SKILL.md and docs/FIELDS.md. Standard library only; PyMuPDF, poppler, Tesseract and rdflib
are used when present.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nplib import checks, contract, draft, export, locate, source  # noqa: E402
from nplib import textnorm as tn  # noqa: E402

VERSION = "2.0.0"
SKILL_ROOT = os.path.dirname(HERE)


def _default(path, env):
    if os.environ.get(env):
        return os.environ[env]
    return path


def _paths(a):
    inp = a.input or _default("/input", "NP_INPUT")
    work = a.work or _default("/app/work", "NP_WORK")
    out = a.output or _default("/app/output", "NP_OUTPUT")
    if not os.path.isdir(inp):
        for alt in ("input", os.path.join("app", "input"), os.path.join("..", "input")):
            if os.path.isfile(os.path.join(alt, "case.json")):
                inp = alt
                break
    return os.path.abspath(inp), os.path.abspath(work), os.path.abspath(out)


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _write_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def load_vocab():
    with open(os.path.join(SKILL_ROOT, "resources", "vocab.json"), encoding="utf-8") as f:
        return json.load(f)


def _input_digest(inp):
    h = hashlib.sha256()
    for root, _, files in sorted(os.walk(inp)):
        for n in sorted(files):
            p = os.path.join(root, n)
            h.update(os.path.relpath(p, inp).encode("utf-8"))
            h.update(source.sha256_file(p).encode())
    return h.hexdigest()


# ====================================================================== prepare

def cmd_prepare(a):
    t0 = time.time()
    inp, work, out = _paths(a)
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    state_path = os.path.join(work, "state.json")
    digest = _input_digest(inp) if os.path.isdir(inp) else None
    if os.path.isfile(state_path) and not a.force:
        with open(state_path, encoding="utf-8") as f:
            st = json.load(f)
        if st.get("input_digest") == digest and os.path.isfile(os.path.join(work, "doc.json")):
            print(st.get("brief", "prepared already"))
            print("(prepare reused the existing extraction; drafts and results were kept)")
            return 0
    case, task = source.load_case(inp)
    case_id = str(case.get("case_id") or case.get("id") or os.path.basename(os.path.dirname(inp)) or "case")
    materials = source.find_materials(inp, case)
    sources = source.build_sources(materials, work) if materials else []
    for d in sources:
        d["path"] = os.path.abspath(d["path"])
    items = source.items_of(case)
    ttype = source.task_type(case, task, items)
    stext = source.scope_text(case, task)
    blocks_by_source, notes = {}, []
    if sources and stext:
        b, notes = source.resolve_scope(stext, sources[0])
        blocks_by_source[sources[0]["source_id"]] = b
    stats = source.write_reading_files(sources, blocks_by_source, work) if sources else {}
    with open(os.path.join(work, "doc.json"), "w", encoding="utf-8") as f:
        json.dump(sources, f, ensure_ascii=False)
    oc = case.get("output_contract") or case.get("output_schema") or case.get("output") or {}
    st = {"version": VERSION, "case_id": case_id, "input": inp, "work": work, "output": out,
          "input_digest": digest, "task_type": ttype, "items": items, "scope_text": stext,
          "scope_blocks": blocks_by_source, "scope_notes": notes, "contract": oc, "task": task[:6000],
          "prepared_at": _now(), "materials": [os.path.basename(m) for m in materials],
          "tools": source.tool_versions()}
    brief = _brief(st, sources, stats, time.time() - t0)
    st["brief"] = brief
    _write_json(state_path, st)
    _write_text(os.path.join(work, "brief.md"), brief + "\n")
    # an honest initial result exists from the first minute
    build(st, sources, work, out, quiet=True, initial=True)
    print(brief)
    return 0


def _ranges(nums):
    nums = sorted(set(int(n) for n in nums))
    out, start, prev = [], None, None
    for n in nums:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(str(start) if start == prev else "%d-%d" % (start, prev))
            start = prev = n
    if start is not None:
        out.append(str(start) if start == prev else "%d-%d" % (start, prev))
    return ",".join(out)


def _fmt_contract(oc):
    fields, schema, _ = contract.parse_contract(oc)

    def sub(spec, depth=0):
        if not isinstance(spec, dict) or depth > 2:
            return ""
        if spec.get("properties"):
            return "{" + ", ".join(k + sub(v, depth + 1) for k, v in spec["properties"].items()) + "}"
        if isinstance(spec.get("items"), dict) and spec["items"].get("properties"):
            return "[" + ", ".join(k + sub(v, depth + 1) for k, v in spec["items"]["properties"].items()) + "]"
        if spec.get("enum"):
            return "(" + "/".join(map(str, spec["enum"])) + ")"
        return ""
    parts = []
    for n, spec in fields:
        if isinstance(spec, str):
            parts.append("%s (%s)" % (n, tn.collapse(spec)[:70]))
        else:
            parts.append(n + sub(spec))
    return "; ".join(parts) or "(none given: build writes the standard fields)"


def _scoped_tables(sources, blocks):
    if not sources:
        return []
    wanted = {pid for b in (blocks or []) for pid in (b.get("pids") or [])}
    out, seen = [], set()
    for d in sources[:1]:
        for p in d.get("paragraphs") or []:
            if p.get("kind") == "reference":
                continue
            if wanted and p.get("pid") not in wanted:
                continue
            m = re.match(r"^\s*(Table|Tab\.|表)\s*([A-Z]?\d+[A-Za-z]?)\b", p.get("text") or "", re.I)
            if not m:
                continue
            lbl = "%s %s" % ("表" if m.group(1) == "表" else "Table", m.group(2))
            key = (lbl.lower(), p.get("page"))
            if key not in seen:
                seen.add(key)
                out.append("%s (p.%d)" % (lbl, p["page"]))
    return out


def _brief(st, sources, stats, secs):
    S = "python3 %s" % os.path.join(SKILL_ROOT, "scripts", "np.py").replace("\\", "/")
    L = ["nanopub-claims %s prepare: done in %.1f s" % (VERSION, secs),
         "case: %s | task: %s%s" % (st["case_id"], {"split": "assertion decomposition (split)", "qa": "question "
                                                     "answering", "verify": "statement verification"}[st["task_type"]],
                                    " | %d items" % len(st["items"]) if st["items"] else "")]
    if not sources:
        L.append("NO MATERIAL FOUND in %s. Report status cannot_determine with the reason; do not invent content."
                 % st["input"])
        return "\n".join(L)
    for d in sources:
        ex = d.get("extraction") or {}
        n_body = sum(1 for p in d["paragraphs"] if p["kind"] in ("body", "caption"))
        lab = d.get("page_labels") or {}
        labtxt = ""
        if lab:
            ks = sorted(int(k) for k in lab)
            labtxt = "; printed page numbers %s-%s on PDF pages %d-%d" % (lab.get(ks[0]) or lab.get(str(ks[0])),
                                                                         lab.get(ks[-1]) or lab.get(str(ks[-1])),
                                                                         ks[0], ks[-1])
        L.append("source %s: %s, %s pages, %d paragraphs, text from %s%s%s" % (
            d["source_id"], d["file"], d.get("page_count"), n_body, ex.get("backend"),
            " (OCR: check scanned text carefully)" if ex.get("ocr") else "", labtxt))
        if n_body < 3:
            L.append("  WARNING: almost no text was extracted (%s). Say so in unresolved and set status "
                     "cannot_determine unless the pages can be read." % "; ".join(ex.get("errors") or [])[:200])
        md, fa = d["metadata"], d["metadata_found_at"]
        L.append("  metadata (auto-detected; confirm or correct in the draft \"source\" object):")
        L.append("    title: %s" % (md.get("title") or "NOT FOUND"))
        L.append("    authors: %s" % ("; ".join(md.get("authors") or []) or "NOT FOUND"))
        L.append("    year: %s | %s | venue: %s | version: %s" % (
            md.get("year") or "NOT FOUND", ("doi: " + md["doi"]) if md.get("doi") else
            ("arXiv: " + md["arxiv_id"]) if md.get("arxiv_id") else "doi: none printed",
            md.get("venue") or "-", md.get("version") or "not stated"))
        if not (md.get("title") and md.get("authors") and md.get("year")):
            L.append("    -> read page 1 and give the missing values in the draft \"source\" object")
    blocks = (st["scope_blocks"] or {}).get(sources[0]["source_id"]) or []
    work = st["work"].replace("\\", "/")
    if blocks:
        def pg(b):
            ps = b["pages"] or b.get("derived_pages") or []
            return " PDF p." + _ranges(ps) if ps else ""

        def secs(b):
            s = ["section " + n for n in b.get("secnums") or []] + list(b.get("matched_sections") or [])[:4]
            if s:
                return " (" + ", ".join(s) + ")"
            return "" if b["pages"] else " (no matching heading found; read paper.md)"
        L.append("scope: " + " | ".join("%s ->%s%s" % (b["label"][:60], pg(b), secs(b)) for b in blocks))
        for n in st.get("scope_notes") or []:
            L.append("  note: " + n)
    if stats.get("scope"):
        L.append("READ: %s/scope.md (%d KB, requested blocks only). Full text: %s/paper.md (%d KB)." % (
            work, stats["scope_bytes"] // 1024 + 1, work, stats["paper_bytes"] // 1024 + 1))
    else:
        L.append("READ: %s/paper.md (%d KB, whole paper without references; use read with offset for the rest)."
                 % (work, stats["paper_bytes"] // 1024 + 1))
    tbls = _scoped_tables(sources, blocks)
    if tbls:
        L.append("tables in %s (run '%s page N' for column layout): %s" % (
            "scope" if blocks else "paper", S, ", ".join(tbls[:8])))
    if st["items"]:
        L.append("items to %s:" % ("answer" if st["task_type"] == "qa" else "verify"))
        for it in st["items"][:30]:
            L.append("  %s: %s" % (it["id"], tn.collapse(it["text"])[:160]))
    L.append("output_contract: " + _fmt_contract(st["contract"])[:700])
    L.append("result.json initialised (status partial); build fills every contract field from your draft.")
    ex = {"split": '{"assertions":[{"id":"A1","text":"...","subject":"...","predicate":"has_value","object":"...",'
                   '"qualifiers":{"condition":"..."},"quote":"exact words","at":"p4.3"}]}',
          "qa": '{"answers":[{"id":"%s","answer":"...","assertion":"self-contained sentence","status":"answered",'
                '"quote":"exact words","at":"p4.3"}]}' % (st["items"][0]["id"] if st["items"] else "Q1"),
          "verify": '{"verdicts":[{"id":"%s","verdict":"supported","explanation":"...","quote":"exact words",'
                    '"at":"p4.3"}]}' % (st["items"][0]["id"] if st["items"] else "C1")}[st["task_type"]]
    L.append("NEXT: read the file above, write %s/draft-01.json like %s" % (work, ex))
    L.append("      then run: %s build    (repeat with draft-02.json ... ; stop when build prints READY)" % S)
    return "\n".join(L)


# ====================================================================== build

def _load_state(work):
    p = os.path.join(work, "state.json")
    if not os.path.isfile(p):
        raise SystemExit("not prepared: run `np.py prepare` first (no %s)" % p)
    with open(p, encoding="utf-8") as f:
        st = json.load(f)
    with open(os.path.join(work, "doc.json"), encoding="utf-8") as f:
        sources = json.load(f)
    return st, sources


def map_predicate(value, vocab, text=""):
    preds = vocab["predicates"]
    raw = str(value or "").strip()
    k = re.sub(r"[\s-]+", "_", raw.lower())
    if k in preds:
        return k, None, False
    for pid, p in preds.items():
        if k == re.sub(r"[\s-]+", "_", p["label"].lower()):
            return pid, None, False
    hay = (raw or "").lower()
    best = None
    for pid, p in preds.items():
        for cue in p.get("cues", []):
            if cue and cue.lower() in hay:
                if best is None or len(cue) > best[1]:
                    best = (pid, len(cue))
    if best:
        return best[0], raw or None, False
    if not raw:
        hay = (text or "").lower()
        for pid, p in preds.items():
            for cue in p.get("cues", []):
                if len(cue) > 4 and cue.lower() in hay:
                    return pid, None, False
        return "related_to", None, True
    return "related_to", raw, True


def _qualifiers(v):
    if not v:
        return {}
    if isinstance(v, dict):
        return {str(k): (v2 if isinstance(v2, (str, int, float)) else json.dumps(v2, ensure_ascii=False))
                for k, v2 in v.items() if v2 not in (None, "", [])}
    if isinstance(v, list):
        out = {}
        for i, x in enumerate(v, 1):
            if isinstance(x, dict):
                k = x.get("type") or x.get("name") or x.get("key") or "q%d" % i
                out[str(k)] = x.get("value") if x.get("value") is not None else json.dumps(x, ensure_ascii=False)
            else:
                out["q%d" % i] = str(x)
        return out
    return {"condition": str(v)}


def _enrich(e, sources_by_id):
    d = sources_by_id[e["source_id"]]
    para = next((p for p in d["paragraphs"] if p["pid"] == e["pid"]), None)
    if para:
        t = para["text"]
        e["prefix"] = tn.collapse(t[max(0, e["start"] - 40):e["start"]])[-40:] or None
        if not e.get("end_pid"):
            e["suffix"] = tn.collapse(t[e["end"]:e["end"] + 40])[:40] or None
    e["locator"] = "%s PDF p.%d%s, %s, paragraph %s, chars %d-%d" % (
        d.get("file"), e["page"], " (printed p.%s)" % e["page_label"] if e.get("page_label") else "",
        e.get("section") or "front matter", e["pid"].split(":")[-1], e["start"], e["end"])
    return e


def _locate_all(row, loc, prefer, sources_by_id):
    reqs = draft.evidence_requests(row)
    found, missing = [], []
    for q, at in reqs:
        rec, diag = loc.locate(q, at, prefer)
        if rec:
            found.append(_enrich(rec, sources_by_id))
        else:
            missing.append(dict(diag, quote=q))
    return reqs, found, missing


def _context_numbers(text, found, loc, sources_by_id):
    """Numbers the item states but its quotes lack: when the same paragraph (or the one before/after)
    states the number in one sentence, attach that sentence as context evidence instead of failing."""
    if not found or not loc:
        return found
    miss = checks.missing_numbers(text, " ".join(e["quote"] for e in found))
    miss = [m for m in miss if len(re.sub(r"\D", "", m)) >= 2 or re.search(r"[.%]", m)]
    if not miss:
        return found
    added = []
    for m in miss:
        want = checks.canon(m)[0].lstrip("-")
        hit = None
        for e in found:
            st = loc.streams[e["source_id"]]
            i = st["pid_index"].get(e["pid"])
            for j in (i, i - 1 if i else None, i + 1):
                if j is None or j < 0 or j >= len(st["paras"]):
                    continue
                para = st["paras"][j]
                for s in tn.sentences(para["text"]):
                    if want in {checks.canon(t)[0].lstrip("-") for t in checks.numbers(s)}:
                        hit = (para, s)
                        break
                if hit:
                    break
            if hit:
                break
        if not hit:
            continue
        para, s = hit
        if any(x["pid"] == para["pid"] and tn.compact(s) in tn.compact(x["quote"]) for x in found + added):
            continue
        rec, _ = loc.locate(s, para["pid"])
        if rec:
            rec = _enrich(rec, sources_by_id)
            rec["role"] = "context"
            rec["auto"] = True
            added.append(rec)
    return found + added


ANSWER_STATUS = {"answered": "answered", "answer": "answered", "supported": "answered", "found": "answered",
                 "reported": "answered", "success": "answered", "已回答": "answered", "partially_answered":
                 "partially_answered", "partial": "partially_answered", "partially": "partially_answered",
                 "not_reported": "not_reported", "notreported": "not_reported", "not reported": "not_reported",
                 "未报告": "not_reported", "absent": "not_reported", "not_found": "not_reported",
                 "cannot_determine": "cannot_determine", "unknown": "cannot_determine", "无法判断": "cannot_determine",
                 "conflicting": "conflicting", "conflict": "conflicting"}
VERDICTS = {"supported": "supported", "support": "supported", "true": "supported", "支持": "supported",
            "partially_supported": "partially_supported", "partial": "partially_supported", "部分支持":
            "partially_supported", "contradicted": "contradicted", "refuted": "contradicted", "false":
            "contradicted", "contradict": "contradicted", "矛盾": "contradicted", "不支持": "contradicted",
            "not_reported": "not_reported", "not reported": "not_reported", "nei": "not_reported", "未报告":
            "not_reported", "cannot_determine": "cannot_determine", "unknown": "cannot_determine", "无法判断":
            "cannot_determine", "not_supported": "contradicted"}


def _norm_status(v, table, default):
    s = str(v or "").strip().lower().replace("-", "_")
    return table.get(s) or table.get(s.replace("_", " ")) or default


def build(st, sources, work, out, files=None, quiet=False, initial=False):
    vocab = load_vocab()
    sources_by_id = {d["source_id"]: d for d in sources}
    loc = locate.Locator(sources) if sources else None
    dr, file_reports = draft.load_drafts(work, files) if not initial else (draft.load_drafts(work, [])[0], [])
    blocks = (st.get("scope_blocks") or {}).get(sources[0]["source_id"], []) if sources else []
    scope_pages = sorted({p for b in blocks for p in (b.get("pages") or []) + (b.get("derived_pages") or [])})
    prefer = scope_pages or None
    case_id = st["case_id"]

    # ---------------- assertions
    assertions, seen_text = [], {}

    def broken(rid, row, ex, kind):
        msg = "row could not be read (%s: %s); rewrite it with the fields shown in SKILL.md" % (
            type(ex).__name__, str(ex)[:120])
        base = {"id": rid, "evidence": [], "issues": [{"code": "E_ROW_INVALID", "severity": "error", "message": msg}],
                "confidence": 0.0, "confidence_basis": "row not readable", "_not_found": [], "_requests": []}
        if kind == "assertion":
            base.update(text=tn.collapse(str(row.get("text") or row.get("statement") or ""))[:300], subject="",
                        predicate="related_to", predicate_label="is related to", predicate_iri=None,
                        relation_text=None, object="", qualifiers={}, kind="finding", certainty="definite",
                        evidence_type="direct", note=None, check_status="failed", page=None, section=None)
        else:
            base.update(status="cannot_determine", verdict="cannot_determine", answer="", question=None,
                        statement=None, explanation=None, corrected=None, evidence_type="direct", note=None,
                        assertion=None, value=None, unit=None)
        return base

    for n, row in enumerate(dr["assertions"], 1):
        aid = row.get("_id") or "A%02d" % n
        try:
            assertions.append(_assertion(row, aid, vocab, loc, prefer, sources_by_id, scope_pages, seen_text))
        except Exception as ex:  # one malformed row must not stop the build
            assertions.append(broken(aid, row, ex, "assertion"))

    items = {it["id"]: it for it in st.get("items") or []}
    answers, verdicts = [], []
    for row in dr["answers"]:
        rid = row.get("_id") or "Q%d" % (len(answers) + 1)
        try:
            answers.append(_answer(row, rid, items, loc, prefer, sources_by_id))
        except Exception as ex:
            answers.append(broken(rid, row, ex, "answer"))
    for row in dr["verdicts"]:
        rid = row.get("_id") or "C%d" % (len(verdicts) + 1)
        try:
            verdicts.append(_verdict(row, rid, items, loc, prefer, sources_by_id))
        except Exception as ex:
            verdicts.append(broken(rid, row, ex, "verdict"))
    return _finish(st, sources, work, out, dr, file_reports, assertions, answers, verdicts, items, blocks,
                   scope_pages, vocab, case_id, quiet, initial, loc)


def _assertion(row, aid, vocab, loc, prefer, sources_by_id, scope_pages, seen_text):
    if True:
        text = tn.collapse(str(draft.first(row, "text", "statement", "assertion", "claim", "断言", default="")))
        pred_raw = draft.first(row, "predicate", "relation", "relation_type", "关系", default="")
        pid, rel_text, unmapped = map_predicate(pred_raw, vocab, text)
        rel_text = draft.first(row, "relation_text", default=rel_text)
        a = {"id": aid, "text": text,
             "subject": tn.collapse(str(draft.first(row, "subject", "主体", default=""))),
             "predicate": pid, "predicate_label": vocab["predicates"][pid]["label"],
             "predicate_iri": vocab["predicates"][pid].get("iri") or vocab["base_iri"] + pid,
             "relation_text": rel_text,
             "object": tn.collapse(str(draft.first(row, "object", "客体", default=""))),
             "qualifiers": _qualifiers(draft.first(row, "qualifiers", "conditions", "qualifier", "限定条件")),
             "kind": str(draft.first(row, "kind", "claim_type", "type", default="finding")).lower(),
             "certainty": str(draft.first(row, "certainty", default="")).lower() or None,
             "evidence_type": checks.norm_evidence_type(draft.first(row, "evidence_type", "evidence_kind")),
             "note": draft.first(row, "note", "inference_note", "comment", "rationale"),
             "_predicate_unmapped": unmapped}
        if a["kind"] not in checks.KINDS:
            a["kind"] = "finding"
        if a["evidence_type"] == "background":
            a["kind"] = "background" if a["kind"] == "finding" else a["kind"]
        reqs, found, missing = _locate_all(row, loc, prefer, sources_by_id) if loc else ([], [], [])
        if a["evidence_type"] != "calculation":
            found = _context_numbers(text, found, loc, sources_by_id)
        a["_requests"], a["_not_found"], a["evidence"] = reqs, missing, found
        if not a["certainty"]:
            a["certainty"] = "hedged" if checks._has(checks.HEDGE_WORDS, text) else "definite"
        issues = checks.check_assertion(a, found, set(scope_pages) if scope_pages else None)
        k = tn.compact(text)
        if k and k in seen_text:
            issues.append({"code": "W_DUPLICATE", "severity": "warn",
                           "message": "same text as %s; drop one or merge" % seen_text[k]})
        elif k:
            seen_text[k] = aid
        a["issues"] = issues
        a["confidence"], a["confidence_basis"] = checks.confidence(a, found, issues)
        errs = [i for i in issues if i["severity"] == "error"]
        a["check_status"] = "failed" if errs else ("warning" if issues else "verified")
        if found:
            e0 = found[0]
            a["page"], a["section"] = e0["page"], e0.get("section")
        else:
            a["page"], a["section"] = None, None
        return a


def _answer(row, rid, items, loc, prefer, sources_by_id):
    if True:
        reqs, found, missing = _locate_all(row, loc, prefer, sources_by_id) if loc else ([], [], [])
        status = _norm_status(draft.first(row, "status", "状态"), ANSWER_STATUS,
                              "answered" if reqs else "not_reported")
        r = {"id": rid, "question": (items.get(rid) or {}).get("text") or draft.first(row, "question", "问题"),
             "answer": tn.collapse(str(draft.first(row, "answer", "答案", "value", default=""))),
             "assertion": tn.collapse(str(draft.first(row, "assertion", "statement", "text", default=""))) or None,
             "status": status, "value": draft.first(row, "value", "数值"), "unit": draft.first(row, "unit", "单位"),
             "note": draft.first(row, "note", "explanation", "comment", "reason", "说明", "备注"),
             "evidence": found, "_not_found": missing, "_requests": reqs,
             "evidence_type": checks.norm_evidence_type(draft.first(row, "evidence_type"))}
        if status in ("answered", "partially_answered") and r["evidence_type"] != "calculation":
            found = r["evidence"] = _context_numbers(r["answer"], found, loc, sources_by_id)
        r["issues"] = checks.check_answer(r, found, "answer")
        if rid not in items and items:
            r["issues"].append({"code": "W_UNKNOWN_ITEM", "severity": "warn",
                                "message": "id %s is not one of the case items (%s)" % (rid, ", ".join(list(items)[:12]))})
        r["confidence"], r["confidence_basis"] = checks.confidence(r, found, r["issues"])
        if status in ("not_reported", "cannot_determine") and not found:
            r["confidence"], r["confidence_basis"] = 0.7, "searched the source; %s" % (r["note"] or status)
        return r


def _verdict(row, rid, items, loc, prefer, sources_by_id):
    if True:
        reqs, found, missing = _locate_all(row, loc, prefer, sources_by_id) if loc else ([], [], [])
        v = _norm_status(draft.first(row, "verdict", "label", "status", "判定"), VERDICTS, "cannot_determine")
        r = {"id": rid, "statement": (items.get(rid) or {}).get("text") or draft.first(row, "statement", "claim",
                                                                                      "assertion"),
             "verdict": v, "status": v,
             "explanation": draft.first(row, "explanation", "answer", "reason", "rationale", "note", "说明"),
             "corrected": draft.first(row, "corrected", "correction", "corrected_statement"),
             "evidence": found, "_not_found": missing, "_requests": reqs,
             "evidence_type": checks.norm_evidence_type(draft.first(row, "evidence_type"))}
        r["answer"] = r["explanation"] or ""
        if r.get("corrected") and r["evidence_type"] != "calculation":
            found = r["evidence"] = _context_numbers(str(r["corrected"]), found, loc, sources_by_id)
        r["issues"] = checks.check_answer(r, found, "verdict")
        if rid not in items and items:
            r["issues"].append({"code": "W_UNKNOWN_ITEM", "severity": "warn",
                                "message": "id %s is not one of the case items" % rid})
        r["confidence"], r["confidence_basis"] = checks.confidence(r, found, r["issues"])
        if v in ("not_reported", "cannot_determine") and not found:
            r["confidence"], r["confidence_basis"] = 0.7, "searched the source; %s" % (r["explanation"] or v)
        return r


def _finish(st, sources, work, out, dr, file_reports, assertions, answers, verdicts, items, blocks, scope_pages,
            vocab, case_id, quiet, initial, loc):
    # ---------------- source metadata
    srcs = []
    for d in sources:
        md = dict(d["metadata"])
        fa = dict(d.get("metadata_found_at") or {})
        if d["source_id"] == "S1" or len(sources) == 1:
            for k, v in (dr.get("source") or {}).items():
                kk = {"journal": "venue", "author": "authors", "date": "year", "publication_year": "year",
                      "题名": "title", "作者": "authors", "年份": "year", "期刊": "venue", "版本": "version"}.get(k, k)
                if v in (None, "", []):
                    continue
                if kk == "authors" and isinstance(v, str):
                    v = [x.strip() for x in re.split(r";|；|,(?=\s*[A-Z\u4e00-\u9fff])|、", v) if x.strip()]
                old = md.get(kk)
                md[kk] = v
                if old != v:
                    probe = v[0] if isinstance(v, list) and v else v
                    hit = loc.find(str(probe)[:80], limit=1) if loc and probe else []
                    fa[kk] = ("agent-confirmed; found at %s" % hit[0]["pid"].split(":")[-1]
                              if hit and hit[0]["exact"] else "agent-supplied; not found verbatim in the text")
        s = {"source_id": d["source_id"], "title": md.get("title"), "authors": md.get("authors") or [],
             "year": md.get("year"), "doi": md.get("doi"), "arxiv_id": md.get("arxiv_id"), "venue": md.get("venue"),
             "version": md.get("version") or "not stated in the material", "url": md.get("url"),
             "language": md.get("language"), "file": d.get("file"), "sha256": d.get("sha256"),
             "pages": d.get("page_count"), "found_at": fa, "path": d.get("path")}
        if md.get("citation"):
            s["citation"] = md["citation"]
        if md.get("arxiv_first_submitted"):
            s["arxiv_first_submitted"] = md["arxiv_first_submitted"]
        if d.get("page_labels"):
            ks = sorted(int(k) for k in d["page_labels"])
            s["page_labels"] = "PDF p.%d-%d = printed p.%s-%s" % (ks[0], ks[-1], d["page_labels"].get(ks[0]) or
                                                                  d["page_labels"].get(str(ks[0])),
                                                                  d["page_labels"].get(ks[-1]) or
                                                                  d["page_labels"].get(str(ks[-1])))
        srcs.append(s)

    # ---------------- coverage, status, uncertainties
    coverage = []
    ok_assertions = [a for a in assertions if a["check_status"] != "failed"]
    for b in blocks:
        pages = set(b.get("pages") or [])
        secs = set(b.get("matched_sections") or [])
        bp = set(b.get("pids") or [])
        if not bp and not pages and not secs:
            continue  # block could not be mapped; prepare said so
        cnt = sum(1 for a in ok_assertions if any(
            (bp and e["pid"] in bp) or (pages and e["page"] in pages) or (not pages and not bp and e.get("section")
                                                                          in secs) for e in a["evidence"]))
        body = sum(1 for d in sources for p in d["paragraphs"] if p["pid"] in bp and p["kind"] == "body"
                   and len(p["text"]) > 200)
        coverage.append({"label": b["label"], "pages": sorted(pages or set(b.get("derived_pages") or [])),
                         "count": cnt, "paragraphs": body})
    errors = [(x["id"], i) for x in assertions + answers + verdicts for i in x["issues"] if i["severity"] == "error"]
    warns = [(x["id"], i) for x in assertions + answers + verdicts for i in x["issues"] if i["severity"] == "warn"]
    uncertain = []
    for u in dr.get("unresolved") or []:
        if isinstance(u, dict):
            uncertain.append({"item": u.get("item") or u.get("id"), "type": u.get("type") or "agent_note",
                              "text": tn.collapse(str(u.get("text") or u.get("reason") or u.get("issue") or
                                                      json.dumps(u, ensure_ascii=False)))})
        else:
            uncertain.append({"item": None, "type": "agent_note", "text": tn.collapse(str(u))})
    for r in answers:
        if r["status"] in ("not_reported", "cannot_determine", "conflicting", "partially_answered"):
            uncertain.append({"item": r["id"], "type": r["status"],
                              "text": "%s: %s" % (r.get("question") or r["id"], r.get("note") or r["answer"] or
                                                  r["status"].replace("_", " "))})
    for r in verdicts:
        if r["verdict"] in ("not_reported", "cannot_determine"):
            uncertain.append({"item": r["id"], "type": r["verdict"],
                              "text": "%s: %s" % (r.get("statement") or r["id"], r.get("explanation") or r["verdict"])})
    answered_ids = {r["id"] for r in answers} | {r["id"] for r in verdicts}
    pending = [i for i in items if i not in answered_ids]
    for i in pending:
        uncertain.append({"item": i, "type": "not_answered", "text": "%s was not answered in this run" % i})
    for a in assertions:
        if a["check_status"] == "failed":
            uncertain.append({"item": a["id"], "type": "unverified_assertion",
                              "text": "%s: %s (%s)" % (a["id"], a["text"][:160],
                                                       "; ".join(i["code"] for i in a["issues"]
                                                                 if i["severity"] == "error"))})
    for s in srcs:
        for k in ("title", "authors", "year"):
            if not s.get(k):
                uncertain.append({"item": s["source_id"], "type": "metadata_missing",
                                  "text": "%s not found in %s" % (k, s["file"])})
        if not s.get("doi") and not s.get("arxiv_id"):
            uncertain.append({"item": s["source_id"], "type": "metadata_missing",
                              "text": "no DOI or arXiv identifier is printed in %s" % s["file"]})
    for d in sources:
        ex = d.get("extraction") or {}
        if ex.get("ocr"):
            uncertain.append({"item": d["source_id"], "type": "extraction",
                              "text": "text came from OCR (%s); quotes follow the OCR text" % ex.get("backend")})
        for e in (ex.get("errors") or [])[:3]:
            if ex.get("ocr") or not d["paragraphs"]:
                uncertain.append({"item": d["source_id"], "type": "extraction", "text": str(e)[:200]})
    for b in coverage:
        if b["count"] == 0 and assertions:
            uncertain.append({"item": None, "type": "scope_gap",
                              "text": "no checked assertion yet from requested block: %s" % b["label"]})
    ttype = st["task_type"]
    if not sources or not any(d["paragraphs"] for d in sources):
        status, reason = "cannot_determine", "no readable text in the material"
    elif initial:
        status, reason = "partial", "initialised by prepare; no assertions or answers saved yet"
    else:
        if ttype == "split" or (not items and assertions):
            gaps = [c["label"] for c in coverage if c["count"] == 0]
            if not ok_assertions:
                status, reason = "partial", "no checked assertion yet"
            elif errors:
                status, reason = "partial", "%d item(s) still fail checks (%s)" % (
                    len({i for i, _ in errors}), ", ".join(sorted({i for i, _ in errors}))[:120])
            elif gaps:
                status, reason = "partial", "requested block(s) without assertions: " + "; ".join(gaps)[:200]
            else:
                status, reason = "success", "%d checked assertions covering every requested block" % len(ok_assertions)
        else:
            if pending:
                status, reason = "partial", "unanswered item(s): " + ", ".join(pending)[:200]
            elif errors:
                status, reason = "partial", "%d item(s) still fail checks (%s)" % (
                    len({i for i, _ in errors}), ", ".join(sorted({i for i, _ in errors}))[:120])
            else:
                nr = [r["id"] for r in answers + verdicts if r["status"] in ("not_reported", "cannot_determine")]
                status = "success"
                reason = "all %d items resolved with located evidence" % len(answers + verdicts)
                if nr:
                    reason += "; %s explicitly not reported / not determinable in the source" % ", ".join(nr)
        agent = (dr.get("status") or "").lower()
        if agent in ("partial", "cannot_determine", "refused") and agent != status:
            status, reason = agent, (dr.get("status_reason") or reason)
        elif dr.get("status_reason") and status != "success":
            reason = dr["status_reason"] + " (" + reason + ")"
    limitations = list(dr.get("notes") or [])
    limitations.append("Quotes, pages and offsets are located by the script in the extracted text layer; "
                       "the assertions, subjects and relations are the reading agent's interpretation.")
    if any((d.get("extraction") or {}).get("ocr") for d in sources):
        limitations.append("OCR text may contain recognition errors; compare quotes with the page image.")

    _link_same_findings(assertions)
    quality = _quality_summary(assertions, answers, verdicts, srcs, uncertain)

    # ---------------- ids, nanopubs, flat views
    for a in assertions:
        a["np_id"] = export.np_iri(case_id, a)
    ans_assert = []
    for r in answers:
        if r["evidence"] and r["status"] in ("answered", "partially_answered"):
            text = r["assertion"] or ("%s — %s" % (r.get("question") or r["id"], r["answer"]))
            x = {"id": "%s-A" % r["id"], "text": text, "subject": r.get("question") or r["id"],
                 "predicate": "has_value", "predicate_label": vocab["predicates"]["has_value"]["label"],
                 "predicate_iri": vocab["predicates"]["has_value"]["iri"], "relation_text": "answer",
                 "object": r["answer"], "qualifiers": {"question_id": r["id"]}, "kind": "finding",
                 "certainty": "definite", "evidence_type": r["evidence_type"], "evidence": r["evidence"],
                 "issues": r["issues"], "confidence": r["confidence"], "confidence_basis": r["confidence_basis"],
                 "check_status": "failed" if any(i["severity"] == "error" for i in r["issues"]) else "verified",
                 "page": r["evidence"][0]["page"], "section": r["evidence"][0].get("section")}
            x["np_id"] = export.np_iri(case_id, x)
            r["np_id"] = x["np_id"]
            ans_assert.append(x)
    ver_assert = []
    for r in verdicts:
        if r["evidence"] and r["verdict"] in ("supported", "partially_supported", "contradicted") and (
                r["verdict"] != "contradicted" or r.get("corrected") or r.get("explanation")):
            text = r["statement"] if r["verdict"] != "contradicted" else (r.get("corrected") or r.get("explanation"))
            x = {"id": "%s-V" % r["id"], "text": tn.collapse(str(text or "")), "subject": r["id"],
                 "predicate": "supports" if r["verdict"] != "contradicted" else "contradicts",
                 "predicate_label": r["verdict"], "predicate_iri": None, "relation_text": r["verdict"],
                 "object": tn.collapse(str(r.get("statement") or "")), "qualifiers": {"verdict": r["verdict"]},
                 "kind": "finding", "certainty": "definite", "evidence_type": r["evidence_type"],
                 "evidence": r["evidence"], "issues": r["issues"], "confidence": r["confidence"],
                 "confidence_basis": r["confidence_basis"], "check_status": "verified",
                 "page": r["evidence"][0]["page"], "section": r["evidence"][0].get("section")}
            x["np_id"] = export.np_iri(case_id, x)
            r["np_id"] = x["np_id"]
            ver_assert.append(x)
    publishable = [a for a in assertions + ans_assert + ver_assert if a["check_status"] != "failed" and a["evidence"]]

    exports = {}
    os.makedirs(out, exist_ok=True)
    res = {"case_id": case_id, "task_type": ttype, "status": status, "status_reason": reason, "sources": srcs,
           "sources_by_id": {s["source_id"]: s for s in srcs}, "assertions": assertions, "answers": answers,
           "verdicts": verdicts, "uncertain": uncertain, "coverage": coverage, "limitations": limitations,
           "version": VERSION, "quality": quality}
    highlight_note = None
    if publishable and not initial:
        pngs, highlight_note = export.highlight_pages({d["source_id"]: d for d in sources},
                                                      assertions + answers + verdicts, os.path.join(out, "evidence"))
        if any(str(x).endswith(".png") for x in pngs or []):
            exports["evidence/"] = "PDF pages with every located quote highlighted and labelled by item id"
    created = _now()
    quads = []
    for a in publishable:
        quads += export.nanopub_quads(res, a, created, vocab)
    trig_text = export.trig(quads) if quads else ""
    trig_ok, trig_detail = export.check_trig(trig_text) if quads else (True, "no publishable assertion yet")
    if quads:
        _write_text(os.path.join(out, "nanopubs.trig"), trig_text)
        _write_json(os.path.join(out, "nanopubs.jsonld"), export.jsonld(quads))
        exports["nanopubs.trig"] = "%d nanopublications (Head/assertion/provenance/pubinfo graphs); %s" % (
            len(publishable), trig_detail)
        exports["nanopubs.jsonld"] = "the same quads as JSON-LD named graphs"
    if assertions:
        _write_text(os.path.join(out, "assertions.csv"), export.csv_text(assertions))
        exports["assertions.csv"] = "one row per assertion and evidence span"
    exports["report.md"] = "human-readable tables of every item, its quote and location"
    exports["result.json"] = "the case output_contract filled from the checked items"
    res["exports"] = exports

    # ---------------- flat views and contract projection
    def ev_view(e):
        keys = ("quote", "page", "page_label", "section", "pid", "start", "end", "end_pid", "match", "highlight",
                "role")
        v = {k: e.get(k) for k in keys if e.get(k) not in (None, "", [])}
        if e.get("match") == "fuzzy":
            v["similarity"] = e.get("similarity")
        if len(sources) > 1:
            v["source_id"] = e.get("source_id")
        return v

    def flat_assertion(a):
        e0 = a["evidence"][0] if a["evidence"] else {}
        s0 = res["sources_by_id"].get(e0.get("source_id")) or (srcs[0] if srcs else {})
        f = {"id": a["id"], "np_id": a.get("np_id"), "text": a["text"], "subject": a["subject"],
             "predicate": a["predicate"], "predicate_iri": a.get("predicate_iri"),
             "relation_text": a.get("relation_text"), "object": a["object"], "qualifiers": a.get("qualifiers") or {},
             "kind": a["kind"], "certainty": a["certainty"], "evidence_quote": e0.get("quote"),
             "page": e0.get("page"), "page_label": e0.get("page_label"), "section": e0.get("section"),
             "paragraph": e0.get("pid"), "locator": e0.get("locator"), "evidence_type": a["evidence_type"],
             "evidence": [ev_view(e) for e in a["evidence"]], "confidence": a["confidence"],
             "confidence_basis": a["confidence_basis"], "check_status": a["check_status"],
             "source_ref": s0.get("url") or s0.get("doi") or s0.get("file"),
             "issues": [i["code"] for i in a["issues"]]}
        for k in ("predicate_iri", "relation_text", "page_label", "note"):
            if not f.get(k) and k in f:
                f.pop(k)
        if a.get("note"):
            f["note"] = a["note"]
        if a.get("same_as"):
            f["same_as"] = a["same_as"]
        if not f["issues"]:
            f.pop("issues")
        if len(f["evidence"]) <= 1:
            f["_single_ev"] = True  # the span is already in evidence_quote/page/section/paragraph/locator
        f["_groups"] = {
            "assertion": {k: f[k] for k in ("text", "subject", "predicate", "object", "qualifiers")},
            "provenance": {k: f[k] for k in ("evidence_quote", "page", "section", "paragraph", "evidence_type",
                                             "locator")},
            "pubinfo": {k: f[k] for k in ("confidence", "confidence_basis", "np_id")}}
        return f

    def flat_answer(r, kind):
        e0 = r["evidence"][0] if r["evidence"] else {}
        f = {"id": r["id"], "question": r.get("question"), "answer": r.get("answer"), "status": r["status"],
             "evidence_quote": e0.get("quote"), "page": e0.get("page"), "page_label": e0.get("page_label"),
             "section": e0.get("section"), "paragraph": e0.get("pid"), "locator": e0.get("locator"),
             "evidence": [ev_view(e) for e in r["evidence"]], "evidence_type": r["evidence_type"],
             "confidence": r["confidence"], "confidence_basis": r["confidence_basis"],
             "issues": [i["code"] for i in r["issues"]], "np_id": r.get("np_id")}
        if kind == "answer":
            for k in ("assertion", "value", "unit", "note"):
                if r.get(k) not in (None, ""):
                    f[k] = r[k]
        else:
            f.pop("question")
            f.pop("answer")
            f = dict({"id": r["id"], "statement": r.get("statement"), "verdict": r["verdict"],
                      "explanation": r.get("explanation")}, **{k: v for k, v in f.items() if k != "id"})
            if r.get("corrected"):
                f["corrected"] = r["corrected"]
        if len(f["evidence"]) <= 1:
            f["_single_ev"] = True
        if not f["issues"]:
            f.pop("issues")
        return {k: v for k, v in f.items() if v is not None or k in ("page", "evidence_quote")}

    def flat_source(s):
        return {k: v for k, v in s.items() if k != "path" and v not in (None, "", [])}

    ev_list = []
    for x in answers + verdicts + assertions:
        for e in x["evidence"]:
            ev_list.append(dict(ev_view(e), item=x["id"]))
    views = {"assertions": [flat_assertion(a) for a in assertions],
             "answer_assertions": [flat_assertion(a) for a in ans_assert],
             "verdict_assertions": [flat_assertion(a) for a in ver_assert],
             "answers": [flat_answer(r, "answer") for r in answers],
             "verdicts": [flat_answer(r, "verdict") for r in verdicts],
             "evidence": ev_list,
             "source": flat_source(srcs[0]) if srcs else {},
             "sources": [flat_source(s) for s in srcs],
             "uncertain": uncertain}
    canon = {"case_id": case_id, "task_type": ttype, "status": status, "status_reason": reason,
             "limitations": limitations, "exports": exports, "summary": (dr.get("fields") or {}).get("summary"),
             "quality_summary": quality if not initial else None,
             "generated_by": {"skill": "nanopub-claims", "version": VERSION, "built_at": created},
             "change_log": _change_log(work, created, file_reports, len(assertions), len(answers) + len(verdicts),
                                       status, initial)}
    result, rep = contract.project(st.get("contract") or {}, canon, views, dr.get("fields"))
    _write_json(os.path.join(out, "result.json"), result)
    _write_text(os.path.join(out, "report.md"), export.report_md(res))
    full = {"state": {k: st[k] for k in ("case_id", "task_type", "scope_text", "scope_blocks")},
            "assertions": [{k: v for k, v in a.items() if not k.startswith("_")} for a in assertions],
            "answers": [{k: v for k, v in r.items() if not k.startswith("_")} for r in answers],
            "verdicts": [{k: v for k, v in r.items() if not k.startswith("_")} for r in verdicts],
            "contract_report": rep, "files": file_reports, "status": status, "reason": reason}
    _write_json(os.path.join(work, "build.json"), full)
    if quiet:
        return result
    _receipt(st, file_reports, assertions, answers, verdicts, coverage, errors, warns, status, reason, rep,
             exports, trig_ok, trig_detail, out, pending, highlight_note)
    return result


QUALITY_CATEGORIES = [
    ("overly_broad", "断言过宽", {"W_COMPOUND"}),
    ("insufficient_evidence", "证据不足", {"E_NO_EVIDENCE", "E_QUOTE_NOT_FOUND", "E_NUMBER_NOT_IN_EVIDENCE",
                                        "W_HEDGE_DROPPED", "W_QUOTE_REPAIRED", "W_AMBIGUOUS_QUOTE"}),
    ("evidence_not_minimal", "证据非最小", {"W_LONG_EVIDENCE"}),
    ("relation_type_error", "关系类型错误", {"W_PREDICATE_FREE", "W_NEGATION_MISMATCH"}),
    ("subject_confusion", "主体混淆", {"W_SUBJECT_NOT_IN_TEXT", "W_NOT_SELF_CONTAINED", "W_NO_SUBJECT", "W_NO_OBJECT",
                                    "W_CITED_WORK"}),
    ("duplicate", "重复断言", {"W_DUPLICATE"}),
    ("out_of_scope", "超出范围", {"W_OUT_OF_SCOPE"}),
    ("malformed", "格式错误", {"E_ROW_INVALID", "E_NO_TEXT", "E_NO_ANSWER", "W_UNKNOWN_ITEM", "W_NO_EXPLANATION"}),
]


def _link_same_findings(assertions):
    """Merge rule: assertions that state the same finding in different places (an abstract restating a
    result) stay separate nanopublications, each with its own evidence, and are linked with same_as."""
    sig = []
    for a in assertions:
        nums = frozenset(checks.canon(n)[0] for n in checks.numbers(a["text"]))
        toks = set(tn.tokens(a["text"]))
        sig.append((nums, toks))
    for i, a in enumerate(assertions):
        if a["check_status"] == "failed":
            continue
        for j in range(i):
            b = assertions[j]
            if b["check_status"] == "failed":
                continue
            (n1, t1), (n2, t2) = sig[i], sig[j]
            if not t1 or not t2:
                continue
            jac = len(t1 & t2) / len(t1 | t2)
            same_nums = n1 == n2
            if (n1 and same_nums and jac >= 0.5) or (not n1 and not n2 and jac >= 0.75):
                if a["evidence"] and b["evidence"] and a["evidence"][0]["pid"] != b["evidence"][0]["pid"]:
                    a.setdefault("same_as", []).append(b["id"])
                    b.setdefault("same_as", []).append(a["id"])


def _quality_summary(assertions, answers, verdicts, srcs, uncertain):
    items = assertions + answers + verdicts
    cats = {}
    for key, zh, codes in QUALITY_CATEGORIES:
        hit = sorted({x["id"] for x in items for i in x["issues"] if i["code"] in codes})
        cats[key] = {"label_zh": zh, "items": hit, "count": len(hit)}
    miss = [u["text"] for u in uncertain if u["type"] == "metadata_missing"]
    cats["source_missing"] = {"label_zh": "来源缺失", "items": miss, "count": len(miss)}
    ev = [e for x in items for e in x["evidence"]]
    match = {}
    for e in ev:
        match[e["match"]] = match.get(e["match"], 0) + 1
    words = sorted(tn.word_count(e["quote"]) for e in ev) or [0]
    etypes = {}
    for x in items:
        etypes[x.get("evidence_type") or "direct"] = etypes.get(x.get("evidence_type") or "direct", 0) + 1
    in_vocab = sum(1 for a in assertions if a["predicate"] != "related_to")
    return {"items": len(items), "verified": sum(1 for x in assertions if x.get("check_status") == "verified") +
            sum(1 for x in answers + verdicts if not x["issues"]),
            "blocked": sum(1 for x in items if any(i["severity"] == "error" for i in x["issues"])),
            "categories": cats, "evidence_spans": len(ev), "evidence_match": match,
            "evidence_words_median": words[len(words) // 2], "evidence_types": etypes,
            "predicates_in_vocabulary": "%d/%d" % (in_vocab, len(assertions)),
            "same_finding_links": sum(len(a.get("same_as") or []) for a in assertions) // 2,
            "method": "deterministic checks in docs/RULES.md; categories follow the task's quality-check list"}


def _change_log(work, created, file_reports, n_a, n_i, status, initial):
    p = os.path.join(work, "changes.json")
    log = []
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                log = json.load(f)
        except ValueError:
            log = []
    entry = {"at": created, "step": "prepare" if initial else "build",
             "drafts": [r["file"] for r in file_reports if r.get("ok")], "assertions": n_a, "items": n_i,
             "status": status}
    if not log or {k: v for k, v in log[-1].items() if k != "at"} != {k: v for k, v in entry.items() if k != "at"}:
        log.append(entry)
    log = log[-30:]
    _write_json(p, log)
    return log


def _receipt(st, file_reports, assertions, answers, verdicts, coverage, errors, warns, status, reason, rep,
             exports, trig_ok, trig_detail, out, pending, highlight_note):
    L = []
    bad = [r for r in file_reports if not r.get("ok")]
    L.append("BUILD %d draft file(s): %d assertions, %d answers, %d verdicts | errors %d, warnings %d | status: %s"
             % (len(file_reports), len(assertions), len(answers), len(verdicts), len({i for i, _ in errors}),
                len(warns), status))
    for r in bad:
        L.append("  DRAFT NOT READ %s: %s" % (r["file"], r["error"]))
    for r in file_reports:
        if r.get("ok") and r.get("repairs"):
            L.append("  note %s: %s" % (r["file"], "; ".join(r["repairs"])))
        if r.get("ok") and not r.get("has_any", r.get("rows")):
            L.append("  note %s: no assertions/answers/verdicts found (use the keys shown in SKILL.md)" % r["file"])
    if coverage:
        L.append("coverage (assertions with evidence per requested block): " + " | ".join(
            "%s [p.%s]: %d" % (c["label"][:38], _ranges(c["pages"]) or "-", c["count"]) for c in coverage))
    if pending:
        L.append("unanswered items: " + ", ".join(pending))
    if errors:
        L.append("ERRORS (each blocks that item; fix by writing the same id in a new draft file):")
        for iid, i in errors[:14]:
            L.append("  %s %s %s" % (iid, i["code"], i["message"][:330]))
        if len(errors) > 14:
            L.append("  ... %d more in %s" % (len(errors) - 14, "work/build.json"))
    if warns:
        meaning = {"W_HEDGE_DROPPED", "W_NEGATION_MISMATCH", "W_QUOTE_REPAIRED", "W_DUPLICATE"}
        by = {}
        for iid, i in warns:
            by.setdefault(i["code"], []).append(iid)
        key = {c: ids for c, ids in by.items() if c in meaning}
        style = sum(len(ids) for c, ids in by.items() if c not in meaning)
        if key:
            L.append("check meaning (optional): " + " | ".join(
                "%s %s" % (c, ",".join(ids[:6]) + ("+%d" % (len(ids) - 6) if len(ids) > 6 else ""))
                for c, ids in key.items()))
        if style:
            L.append("style notes: %d (listed in report.md; they do not block anything)" % style)
    un = rep.get("unfilled") or []
    viol = rep.get("violations") or []
    L.append("result.json: written to %s | contract fields: %s%s%s" % (
        out.replace("\\", "/"), ", ".join(rep.get("fields") or []) or "(standard)",
        " | unfilled: " + ", ".join(sorted(set(un))[:8]) if un else "",
        " | schema problems: " + "; ".join(viol[:4]) if viol else ""))
    L.append("exports: " + "; ".join("%s" % k for k in exports) + ("" if trig_ok else " | TriG problem: " + trig_detail))
    unmapped = [b["label"] for b in (st.get("scope_blocks") or {}).get("S1", []) if not b.get("pids")]
    if st.get("scope_text") and not (st.get("scope_blocks") or {}).get("S1"):
        unmapped = [st["scope_text"][:120]]
    thin = [c for c in coverage if c.get("paragraphs") and c["count"] < min(8, max(3, c["paragraphs"] // 5))]
    if thin and status == "success":
        L.append("thin coverage (advice): " + " | ".join("%s: %d assertions for %d paragraphs" % (
            c["label"][:40], c["count"], c["paragraphs"]) for c in thin) + " — add the block's remaining key "
                 "results if any, then build")
    if status == "success" and not errors and unmapped:
        L.append("READY*: every saved item passes the checks, but these requested parts could not be mapped to "
                 "pages, so their coverage was not checked: %s. If your assertions already cover them, stop here."
                 % "; ".join(u[:80] for u in unmapped))
    elif status == "success" and not errors:
        L.append("READY: every item is located in the source and checked, and every requested block has evidence; "
                 "result.json and all exports are saved. Stop here (re-reading the outputs is not needed).")
    else:
        L.append("NEXT: " + _next_hint(st, errors, pending, coverage, reason))
    mins = _elapsed_minutes(st)
    if mins is not None:
        if mins >= 9:
            L.append("TIME: %.0f min since prepare (limit 15). %s" % (
                mins, "Stop now: the saved result is complete." if status == "success" else
                "Fix only blocking errors in one more draft, build once, then stop; the saved result is kept."))
        else:
            L.append("time since prepare: %.0f min of 15" % mins)
    text = "\n".join(L)
    try:
        _write_text(os.path.join(st["work"], "receipt.txt"), text + "\n")
    except OSError:
        pass
    print(text)
    sys.stdout.flush()


def _elapsed_minutes(st):
    try:
        t0 = datetime.datetime.fromisoformat(st["prepared_at"])
        return (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds() / 60.0
    except (KeyError, ValueError, TypeError):
        return None


def _next_hint(st, errors, pending, coverage, reason):
    if errors:
        return ("rewrite the failing rows (same \"id\") in a new file draft-NN.json with quotes copied exactly from "
                "paper.md, then build again. Rows that keep failing: drop them ({\"id\":..., \"delete\":true}) or "
                "list them under \"unresolved\".")
    if pending:
        return "answer the remaining items in a new draft file, then build."
    gaps = [c["label"] for c in coverage if c["count"] == 0]
    if gaps:
        return "add assertions for: %s (new draft file), then build." % "; ".join(gaps)
    return reason


# ====================================================================== find / page

def cmd_find(a):
    _, work, _ = _paths(a)
    st, sources = _load_state(work)
    loc = locate.Locator(sources)
    rows = loc.find(" ".join(a.phrase), page=a.page, limit=a.limit)
    multi = len(sources) > 1
    if not rows:
        print("no paragraph contains that phrase; try fewer or different words, or read paper.md")
        return 0
    for r in rows:
        print("[%s] PDF p.%d | %s%s\n  %s" % (r["pid"] if multi else r["pid"].split(":")[-1], r["page"],
                                             (r["section"] or "")[:50], "" if r["exact"] else " (partial match)",
                                             r["text"]))
    return 0


def cmd_page(a):
    _, work, out = _paths(a)
    st, sources = _load_state(work)
    d = next((x for x in sources if x["source_id"] == a.source), sources[0])
    if not d["path"].lower().endswith(".pdf"):
        for p in d["paragraphs"]:
            if p["page"] == a.number:
                print(source.render_paragraph(p, False))
        return 0
    text = source.page_layout_text(d["path"], a.number)
    os.makedirs(os.path.join(work, "pages"), exist_ok=True)
    txt = os.path.join(work, "pages", "%s-p%d.txt" % (d["source_id"], a.number))
    _write_text(txt, text)
    png = source.render_page_png(d["path"], a.number, os.path.join(work, "pages", "%s-p%d.png" % (d["source_id"],
                                                                                                 a.number)))
    print("PDF page %d layout text (also saved to %s%s):\n" % (
        a.number, txt.replace("\\", "/"), "; page image for image-capable models: " + png.replace("\\", "/")
        if png else ""))
    print(text[:a.max_chars])
    if len(text) > a.max_chars:
        print("\n... truncated; read %s for the rest" % txt.replace("\\", "/"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="np.py", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    for name in ("prepare", "build", "find", "page"):
        p = sub.add_parser(name)
        p.add_argument("--input")
        p.add_argument("--work")
        p.add_argument("--output")
        if name == "prepare":
            p.add_argument("--force", action="store_true", help="extract again even if the input is unchanged")
        if name == "build":
            p.add_argument("files", nargs="*", help="draft files (default: work/draft*.json)")
        if name == "find":
            p.add_argument("phrase", nargs="+")
            p.add_argument("--page", type=int)
            p.add_argument("--limit", type=int, default=6)
        if name == "page":
            p.add_argument("number", type=int)
            p.add_argument("--source", default="S1")
            p.add_argument("--max-chars", type=int, default=9000)
    a = ap.parse_args(argv)
    if a.cmd == "prepare":
        return cmd_prepare(a)
    if a.cmd == "build":
        _, work, out = _paths(a)
        st, sources = _load_state(work)
        files = None
        if a.files:
            extra = []
            for f in a.files:
                p = f if os.path.isfile(f) else os.path.join(work, os.path.basename(f))
                if os.path.isfile(p):
                    extra.append(os.path.abspath(p))
                else:
                    print("note: %s not found; building from %s/draft*.json" % (f, work))
            files = draft.draft_files(work)
            files += [p for p in extra if os.path.abspath(p) not in {os.path.abspath(x) for x in files}]
        build(st, sources, work, os.path.abspath(a.output) if a.output else (st.get("output") or out), files=files)
        return 0
    if a.cmd == "find":
        return cmd_find(a)
    if a.cmd == "page":
        return cmd_page(a)
    ap.print_help()
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except SystemExit:
        raise
    except Exception as exc:  # keep the agent on the documented interface instead of the source code
        import traceback
        where = traceback.extract_tb(exc.__traceback__)[-1]
        print("np.py internal error: %s: %s (at %s:%d). Your drafts and the last result.json are kept. "
              "Check the draft against the format in SKILL.md (JSON object with \"assertions\", \"answers\" or "
              "\"verdicts\" lists); if it matches, keep the current result and describe the problem under "
              "\"unresolved\"." % (type(exc).__name__, str(exc)[:200], os.path.basename(where.filename),
                                   where.lineno))
        sys.exit(2)
