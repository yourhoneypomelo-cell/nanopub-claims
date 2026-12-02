"""Read the agent's draft, which may be split over several files and written sloppily.

Draft parts: ``draft.json`` and any ``draft_*.json`` / ``draft-*.json`` in the work dir, read in name order.
Each part may be an object ({claims, answers, uncertainties, limitations, task_summary, ...}), a bare list
of claims, or JSON Lines. Markdown code fences, BOMs, comments and trailing commas are tolerated.
Parts are merged: lists are concatenated, scalars from later parts win. A part that still cannot be
parsed is reported, not silently dropped.
"""
import glob
import json
import os
import re

LIST_KEYS = ("claims", "answers", "uncertainties", "limitations")


def identify_claims(rows, existing):
    """Assign IDs to new anonymous rows and skip exact replays of existing content."""
    def key(row):
        return json.dumps({name: value for name, value in row.items() if name != "claim_id"}, sort_keys=True)

    identified = {str(row["claim_id"]): key(row) for row in existing if isinstance(row, dict) and row.get("claim_id")}
    seen = {key(row) for row in existing if isinstance(row, dict)}
    next_id = max([int(re.sub(r"[^0-9]", "", value) or 0) for value in identified] + [0]) + 1
    reserved = {str(row["claim_id"]) for row in rows if isinstance(row, dict) and row.get("claim_id")}
    saved, replayed = [], 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        signature = key(row)
        identifier = str(row["claim_id"]) if row.get("claim_id") else None
        if identified.get(identifier) == signature or (identifier is None and signature in seen):
            replayed += 1
            continue
        if identifier is None and "statement" in row:
            while "C%02d" % next_id in reserved:
                next_id += 1
            identifier = "C%02d" % next_id
            next_id += 1
            row = dict(row, claim_id=identifier)
        if identifier is not None:
            identified[identifier] = signature
        seen.add(signature)
        saved.append(row)
    return saved, replayed


def split_rows(rows):
    """Separate a bare list into claim and answer rows using the draft-reader convention."""
    claims, answers = [], []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if "statement" not in row and any(key in row for key in ("question_id", "verdict", "answer")):
            answers.append(row)
        else:
            claims.append(row)
    return {"claims": claims, "answers": answers}


def _loose_json(text):
    t = text.lstrip("﻿").strip()
    m = re.search(r"```(?:json|jsonl)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    t2 = re.sub(r"(?m)^\s*//.*$", "", t)
    t2 = re.sub(r",\s*([}\]])", r"\1", t2)
    try:
        return json.loads(t2)
    except ValueError:
        pass
    rows = []
    for line in t2.splitlines():
        line = line.strip().rstrip(",")
        if line.startswith("{") and line.endswith("}"):
            rows.append(json.loads(line))
    if rows:
        return rows
    raise ValueError("not valid JSON")


def parts(work, draft_path=None):
    if draft_path:
        return [draft_path] if os.path.isfile(draft_path) else []
    names = []
    main = os.path.join(work, "draft.json")
    if os.path.isfile(main):
        names.append(main)
    names += sorted(set(glob.glob(os.path.join(work, "draft_*.json")) + glob.glob(os.path.join(work, "draft-*.json"))
                        + glob.glob(os.path.join(work, "draft_*.jsonl"))))
    return names


def load(work, draft_path=None):
    """Return (merged draft dict, list of part file names, list of problems)."""
    merged = {k: [] for k in LIST_KEYS}
    files, problems = parts(work, draft_path), []
    for f in files:
        try:
            with open(f, encoding="utf-8-sig", errors="replace") as fh:
                data = _loose_json(fh.read())
        except Exception as e:
            problems.append("%s could not be parsed: %s" % (os.path.basename(f), str(e)[:120]))
            continue
        if isinstance(data, list):
            data = split_rows(data)
        if not isinstance(data, dict):
            problems.append("%s holds neither an object nor a list" % os.path.basename(f))
            continue
        for k, v in data.items():
            if k in LIST_KEYS:
                merged[k].extend(v if isinstance(v, list) else [v])
            elif k in ("remove", "drop", "delete"):
                merged.setdefault("_remove", []).extend(v if isinstance(v, list) else [v])
            else:
                merged[k] = v
    # a later row with the same claim_id / question_id replaces the earlier one (corrections)
    for key, idk in (("claims", "claim_id"), ("answers", "question_id")):
        seen, out = {}, []
        for row in merged[key]:
            rid = row.get(idk) if isinstance(row, dict) else None
            if rid is None and key == "answers" and isinstance(row, dict):
                rid = row.get("id")
            if rid is not None and str(rid) in seen:
                out[seen[str(rid)]] = row
                problems.append("%s %s replaced by a later draft part" % (idk, rid)) if False else None
                continue
            if rid is not None:
                seen[str(rid)] = len(out)
            out.append(row)
        merged[key] = out
    rm = {str(x) for x in merged.pop("_remove", [])}
    if rm:
        merged["claims"] = [c for c in merged["claims"] if str(c.get("claim_id")) not in rm]
    return merged, [os.path.basename(f) for f in files], problems
