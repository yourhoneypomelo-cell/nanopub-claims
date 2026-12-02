"""Read the agent's draft files leniently and merge them into one canonical draft.

Accepted: strict JSON, JSON inside a ```json fence, trailing commas, // or # comments, a bare list of
assertions, and JSON Lines. Later files and later rows with the same id replace earlier ones;
``{"id": "A3", "delete": true}`` removes a row.
"""
import glob
import json
import os
import re

LIST_KEYS = {
    "assertions": ("assertions", "claims", "nanopublications", "nanopubs", "statements", "atomic_assertions",
                   "断言", "断言列表"),
    "answers": ("answers", "qa", "question_answers", "回答", "答案", "问题答案"),
    "verdicts": ("verdicts", "verifications", "checks", "judgements", "judgments", "判定", "核验结果"),
}
ID_KEYS = ("id", "assertion_id", "claim_id", "question_id", "qid", "item_id", "np_local_id", "编号")


def _strip_comments(s):
    out, i, n, in_str, esc = [], 0, len(s), False, False
    while i < n:
        c = s[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            while i < n and s[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "*":
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "#" and (not out or "".join(out).rstrip()[-1:] in ("", ",", "{", "[", "\n")):
            while i < n and s[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _escape_raw_newlines(s):
    """Literal line breaks inside JSON strings are invalid; models sometimes produce them."""
    out, in_str, esc = [], False, False
    for c in s:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            elif c in "\r\n":
                out.append("\\n" if c == "\n" else "")
                continue
            elif c == "\t":
                out.append("\\t")
                continue
        elif c == '"':
            in_str = True
        out.append(c)
    return "".join(out)


def loads_lenient(raw):
    """Return (value, repairs) or raise ValueError with a pointer to the problem."""
    repairs = []
    s = raw.lstrip("\ufeff").strip()
    m = re.search(r"```(?:json|JSON)?\s*\n(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
        repairs.append("removed code fence")
    try:
        return json.loads(s), repairs
    except ValueError as first_error:
        err = first_error
    t = _strip_comments(s)
    t = re.sub(r",\s*([}\]])", r"\1", t)
    t = _escape_raw_newlines(t)
    t = t.replace("\u201c", '"').replace("\u201d", '"') if t.count('"') < 2 else t
    try:
        v = json.loads(t)
        repairs.append("repaired comments/trailing commas/raw newlines")
        return v, repairs
    except ValueError:
        pass
    rows = []
    for line in s.splitlines():
        line = line.strip().rstrip(",")
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            rows = None
            break
    if rows:
        repairs.append("read as JSON Lines")
        return rows, repairs
    pos = getattr(err, "pos", 0) or 0
    ctx = s[max(0, pos - 60):pos + 60].replace("\n", "\\n")
    raise ValueError("%s near: ...%s..." % (err.msg if hasattr(err, "msg") else err, ctx))


def _rows(value, key):
    if value is None:
        return []
    if isinstance(value, dict):
        # {"A1": {...}, "A2": {...}}
        if all(isinstance(v, dict) for v in value.values()):
            return [dict(v, id=v.get("id") or k) for k, v in value.items()]
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, dict)] + [{"text": v} for v in value if isinstance(v, str)
                                                             and key == "assertions"]
    return []


def _row_id(row):
    for k in ID_KEYS:
        if row.get(k) not in (None, ""):
            return str(row[k]).strip()
    return None


def classify_rows(value):
    """Split one parsed draft into canonical parts."""
    out = {"assertions": [], "answers": [], "verdicts": [], "source": {}, "unresolved": [], "fields": {},
           "status": None, "status_reason": None, "notes": []}
    if isinstance(value, list):
        for row in value:
            if not isinstance(row, dict):
                continue
            if any(k in row for k in ("verdict", "label", "判定")):
                out["verdicts"].append(row)
            elif any(k in row for k in ("answer", "question_id", "qid", "答案")):
                out["answers"].append(row)
            else:
                out["assertions"].append(row)
        return out
    if not isinstance(value, dict):
        return out
    for canon, keys in LIST_KEYS.items():
        for k in keys:
            if k in value:
                out[canon] += _rows(value[k], canon)
    for k in ("source", "metadata", "source_metadata", "paper", "来源"):
        if isinstance(value.get(k), dict):
            out["source"].update(value[k])
    for k in ("unresolved", "uncertainties", "not_reported", "uncertain", "limitations", "不确定项"):
        v = value.get(k)
        if isinstance(v, list):
            out["unresolved"] += v
        elif isinstance(v, str) and v.strip():
            out["unresolved"].append(v)
    if isinstance(value.get("fields"), dict):
        out["fields"].update(value["fields"])
    for k in ("status", "run_status"):
        if isinstance(value.get(k), str):
            out["status"] = value[k]
    for k in ("status_reason", "reason"):
        if isinstance(value.get(k), str):
            out["status_reason"] = value[k]
    for k in ("notes", "note", "comments"):
        v = value.get(k)
        if isinstance(v, str) and v.strip():
            out["notes"].append(v)
        elif isinstance(v, list):
            out["notes"] += [str(x) for x in v]
    # a single assertion/answer written as the whole file
    if not any(out[k] for k in ("assertions", "answers", "verdicts")):
        if any(k in value for k in ("verdict",)):
            out["verdicts"].append(value)
        elif any(k in value for k in ("answer", "question_id")):
            out["answers"].append(value)
        elif any(k in value for k in ("text", "statement", "assertion", "claim")) and "quote" in json.dumps(value):
            out["assertions"].append(value)
    return out


def draft_files(work_dir, explicit=None):
    if explicit:
        return [p for p in explicit if os.path.isfile(p)]
    names = sorted(set(glob.glob(os.path.join(work_dir, "draft*.json")) +
                       glob.glob(os.path.join(work_dir, "draft*.jsonl"))),
                   key=lambda p: (os.path.basename(p).replace(".jsonl", ".json"), p))
    return names


def _merge(base, rows, kind):
    index = {r["_id"]: i for i, r in enumerate(base) if r.get("_id")}
    for r in rows:
        rid = _row_id(r)
        r = dict(r)
        r["_id"] = rid
        if rid and r.get("delete") in (True, "true", 1, "yes"):
            if rid in index:
                base[index[rid]] = None
            continue
        if rid and rid in index and base[index[rid]] is not None:
            base[index[rid]] = r
        else:
            base.append(r)
            if rid:
                index[rid] = len(base) - 1
    return [r for r in base if r is not None]


def load_drafts(work_dir, explicit=None):
    """Merge all draft files. Returns (draft, file_reports)."""
    merged = {"assertions": [], "answers": [], "verdicts": [], "source": {}, "unresolved": [], "fields": {},
              "status": None, "status_reason": None, "notes": []}
    reports = []
    for path in draft_files(work_dir, explicit):
        name = os.path.basename(path)
        try:
            with open(path, "rb") as f:
                raw = f.read().decode("utf-8-sig", "replace")
            value, repairs = loads_lenient(raw)
        except (OSError, ValueError) as e:
            reports.append({"file": name, "ok": False, "error": str(e)[:300]})
            continue
        part = classify_rows(value)
        for kind in ("assertions", "answers", "verdicts"):
            merged[kind] = _merge(merged[kind], part[kind], kind)
        merged["source"].update({k: v for k, v in part["source"].items() if v not in (None, "", [])})
        merged["unresolved"] += [u for u in part["unresolved"] if u not in merged["unresolved"]]
        merged["fields"].update(part["fields"])
        if part["status"]:
            merged["status"] = part["status"]
        if part["status_reason"]:
            merged["status_reason"] = part["status_reason"]
        merged["notes"] += [n for n in part["notes"] if n not in merged["notes"]]
        has_any = any([rows_n := sum(len(part[k]) for k in ("assertions", "answers", "verdicts")),
                       part["source"], part["unresolved"], part["fields"], part["status"], part["notes"]])
        reports.append({"file": name, "ok": True, "repairs": repairs, "rows": rows_n, "has_any": has_any})
    return merged, reports


def first(row, *keys, default=None):
    for k in keys:
        v = row.get(k)
        if v not in (None, "", [], {}):
            return v
    return default


def evidence_requests(row):
    """[(quote, at)] from the many shapes a model may use for evidence."""
    out = []

    def scalar(v):
        if isinstance(v, (list, tuple)):
            return scalar(v[0]) if v else None
        if isinstance(v, dict):
            return scalar(first(v, "at", "pid", "paragraph", "page"))
        return v

    def add(q, at=None):
        if isinstance(q, str) and q.strip():
            out.append((q.strip(), scalar(at)))

    at_raw = first(row, "at", "pid", "paragraph", "paragraph_id", "location", "locator", "loc", "段落")
    ats = at_raw if isinstance(at_raw, (list, tuple)) else None
    at = scalar(at_raw)
    page = first(row, "page", "页码")
    if at is None and page is not None:
        at = "page %s" % scalar(page)
    for k in ("quote", "quotes", "evidence_quote", "evidence_text", "span", "source_text", "原文证据", "证据原文"):
        v = row.get(k)
        if isinstance(v, str):
            add(v, at)
        elif isinstance(v, list):
            for j, x in enumerate(v):
                xat = ats[j] if ats and j < len(ats) else at
                if isinstance(x, str):
                    add(x, xat)
                elif isinstance(x, dict):
                    add(first(x, "quote", "text", "span", "exact"), first(x, "at", "pid", "paragraph", "location",
                                                                        default=xat))
    ev = first(row, "evidence", "evidences", "support", "证据")
    if isinstance(ev, str):
        add(ev, at)
    elif isinstance(ev, dict):
        ev = [ev]
    if isinstance(ev, list):
        for x in ev:
            if isinstance(x, str):
                add(x, at)
            elif isinstance(x, dict):
                q = first(x, "quote", "text", "span", "exact", "evidence_quote", "原文")
                xat = first(x, "at", "pid", "paragraph", "location", "locator", default=None)
                if xat is None and x.get("page") is not None:
                    xat = "page %s" % x["page"]
                add(q, xat if xat is not None else at)
    seen, uniq = set(), []
    for q, a in out:
        a = None if a is None else str(a)
        if (q, a) not in seen:
            seen.add((q, a))
            uniq.append((q, a))
    return uniq
