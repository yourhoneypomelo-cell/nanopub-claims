"""Step 1: read the case, extract every material, write the agent's reading pack and an early partial result."""
import datetime
import json
import os
import re

from . import align, caseio, extract, meta, textnorm as tn

CUE_RE = re.compile(r"\b(we (show|find|found|demonstrate|report|observe[d]?|propose|conclude)|our results|results "
                    r"(show|indicate|suggest)|significant(ly)?|increase[sd]?|decrease[sd]?|reduce[sd]?|decline[sd]?|"
                    r"outperform|improv|higher|lower|associated|correlat|caus|lead[s]? to|resulted|p\s*[<=]|"
                    r"\d+(\.\d+)?\s*%|fold|in contrast|however|suggest|indicat|demonstrat|reveal)", re.I)
SEC_WEIGHT = [(r"abstract|summary|摘要", 3), (r"conclu|结论", 3), (r"result|discussion|结果|讨论", 2),
              (r"introduction|background|引言", 0.5), (r"method|material|experiment|方法", 0.7)]


def _sec_w(section):
    for pat, w in SEC_WEIGHT:
        if section and re.search(pat, section, re.I):
            return w
    return 1.0


def candidates(docs, limit=80):
    out = []
    for d in docs:
        for p in d["paragraphs"]:
            if p["kind"] not in ("body", "caption"):
                continue
            for s in tn.sentences(p["text"]):
                wc = tn.word_count(s)
                if wc < 6 or wc > 90:
                    continue
                cues = len(CUE_RE.findall(s))
                nums = len(tn.numbers(s))
                score = _sec_w(p["section"]) * (1 + cues) + 0.3 * min(nums, 4) + (0.5 if p["page"] <= 1 else 0)
                if re.search(r"\[\d+|et al\.,? (19|20)\d{2}", s):
                    score *= 0.6
                out.append((score, p["pid"], p["section"], s))
    out.sort(key=lambda x: -x[0])
    keep = out[:limit]
    order = {p["pid"]: i for d in docs for i, p in enumerate(d["paragraphs"])}
    keep.sort(key=lambda x: order.get(x[1], 0))
    return [{"pid": pid, "section": sec, "sentence": s, "score": round(sc, 2)} for sc, pid, sec, s in keep]


def run(input_dir, work, output):
    os.makedirs(work, exist_ok=True)
    os.makedirs(output, exist_ok=True)
    case, task, case_path, task_path, err = caseio.load_case(input_dir)
    cid = caseio.case_id(case, input_dir)
    mats = caseio.find_materials(case, input_dir, case_path)
    docs, sources, problems = [], [], []
    if err:
        problems.append(err)
    for m in mats:
        sid = m["source_id"]
        if m["kind"] == "inline":
            path = os.path.join(work, "%s_inline.txt" % sid)
            with open(path, "w", encoding="utf-8") as f:
                f.write(m["text"])
        elif m["path"].lower().endswith(".json"):
            path = os.path.join(work, "%s_json.txt" % sid)
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(caseio.json_material_to_text(m["path"]))
            except Exception as e:
                problems.append("%s: cannot read JSON material: %s" % (m["path"], e))
                continue
        else:
            path = m["path"]
        doc = extract.build_document(sid, path, work)
        if not doc["paragraphs"]:
            # retry once: OCR pipelines fail intermittently (temp dir, tesseract process), and a source
            # with 0 paragraphs makes every later quote check fail
            import shutil as _sh
            doc = extract.build_document(sid, path, work)
            if doc["paragraphs"]:
                doc["extraction"]["retried"] = True
            elif _sh.which("pdftoppm") or _sh.which("tesseract"):
                problems.append("%s: extraction returned no paragraphs even after a retry (%s)" % (
                    sid, "; ".join(doc["extraction"].get("errors") or [])[:200]))
        doc["original_path"] = m.get("path") or "case.json" + (m.get("case_pointer") or "")
        doc["case_pointer"] = m.get("case_pointer")
        entry = caseio.entry_for(case, m.get("case_pointer"))
        rec = meta.guess(doc, case if len(mats) == 1 else None, entry)
        sha = meta.sha256_file(path)
        src = {"source_id": sid, "file": doc["original_path"], "format": doc["format"], "sha256": sha,
               "page_count": doc["page_count"], "paragraph_count": len(doc["paragraphs"]),
               "extraction": doc["extraction"], "metadata": meta.flatten(rec), "metadata_basis": rec,
               "metadata_missing": meta.missing(rec), "iri": meta.source_iri(rec, sha),
               # text of non-PDF sources: lets finalize verify quotes of OCR/HTML/text without a page image
               "text": (" ".join(p["text"] for p in doc["paragraphs"])[:60000]
                        if doc["format"] != "pdf" else None)}
        if not doc["paragraphs"]:
            problems.append("%s (%s): no readable text: %s" % (sid, doc["original_path"],
                                                                "; ".join(doc["extraction"].get("errors") or [])))
        docs.append(doc)
        sources.append(src)
        extract.dump(doc, os.path.join(work, "doc_%s.json" % sid))
    if not mats:
        problems.append("no material file or inline text found in case.json or %s" % input_dir)
    contract = caseio.find_contract(case)
    fields = [f if isinstance(f, dict) else {"name": str(f)} for f in (caseio.contract_fields(contract) or [])]
    if not fields and contract:
        # list-shaped contract: the field names are the list items
        fields = [{"name": str(x)} for x in contract] if isinstance(contract, list) else             [{"name": str(x)} for x in contract.keys()] if isinstance(contract, dict) else []
    items = caseio.task_items(case)
    pack = {"case_id": cid, "case_path": case_path, "task_path": task_path, "sources": sources,
            "contract_fields": fields, "contract_raw": contract, "task_items": items, "problems": problems,
            "created": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"}
    extract.dump(pack, os.path.join(work, "pack.json"))
    with open(os.path.join(work, "paragraphs.md"), "w", encoding="utf-8") as f:
        for d in docs:
            f.write("# %s  %s\n\n" % (d["source_id"], d["original_path"]))
            f.write(extract.table_of_paragraphs(d) + "\n\n")
    with open(os.path.join(work, "hints.md"), "w", encoding="utf-8") as f:
        f.write("# Read this first: everything prepare already found\n\n")
        f.write("- case_id: `%s`; material files: %s\n" % (cid, ", ".join(s["file"] for s in sources) or "none"))
        mins = 0
        try:
            import re as _re
            for p in (_re.findall(r"(\d+)\s*(seconds|s\b|分钟|minutes)", task or "")):
                mins = max(mins, int(p[0]) // 60 if p[1] in ("seconds", "s") else int(p[0]))
        except Exception:
            pass
        f.write("- Time limit: about %d minutes for the whole run. You may make at most ~20 tool calls; "
                "do not re-read files prepare made.\n" % (mins or 15))
        if problems:
            f.write("- PROBLEMS with the material (say so in `limitations`): %s\n" % " | ".join(problems))
        for s in sources:
            md = s.get("metadata") or {}
            f.write("- Source %s: %s (%s). Authors: %s. DOI/arXiv: %s. %s pages; extraction: %s.\n" % (
                s["source_id"], md.get("title") or "title not found", md.get("year") or "year not found",
                ", ".join((md.get("authors") or [])[:4]) + (" et al." if len(md.get("authors") or []) > 4 else ""),
                md.get("doi") or md.get("arxiv_id") or "not found", s.get("page_count"),
                (s.get("extraction") or {}).get("backend")))
            if s.get("metadata_missing"):
                f.write("  - metadata not found: %s (keep null and say so in `uncertainties`)\n" % ", ".join(
                    s["metadata_missing"]))
        if contract:
            fields = [fd["name"] for fd in caseio.contract_fields(contract)]
            f.write("- output_contract fields (all are filled by finalize): %s\n" % ", ".join(fields))
        if items:
            f.write("- Case items to decide (answer each by id): %s\n" % ", ".join(
                "%s (%s)" % (it["item_id"], it["kind"]) for it in items))
        if any(d["paragraphs"] for d in docs):
            f.write("- Claim format in one line: after `np.py show <pid>`, call `np.py apply -` with "
                    "{\"claims\": [{\"from\": \"<pid>#<ref>\"}, ...]} for every stub you keep. Do not write claims by "
                    "hand and do not analyse more than one paragraph before writing.\n")
        steps = []
        if any(d["paragraphs"] for d in docs):
            steps.append("`np.py show <pid>` on the in-scope paragraph(s) (see sections.md)")
        if items:
            steps.append("read items.md (each item with its likely paragraphs)")
        steps += ["`np.py add` each batch (<=8 items) and fix what it reports",
                  "`np.py finalize`, then stop"]
        f.write("- Suggested steps: %s.\n" % " -> ".join(steps))
        f.write("\nDo not open case.json or task.md again; their content that matters is above.\n")
        if any((s.get("extraction") or {}).get("ocr") for s in sources):
            f.write("\nThe material has no text layer and was OCR'd already (tesseract). The OCR text in "
                    "`show <pid>` is the citable source: cite it by clause as usual. Do not run OCR or render "
                    "pages yourself; evidence from it is checked against the OCR text (page_verified=false).\n")
        f.write("\nNever write /app/output/result.json yourself: only `np.py finalize` writes it.\n")
    with open(os.path.join(work, "sections.md"), "w", encoding="utf-8") as f:
        f.write("# Section map: each section and its body paragraphs in reading order\n\n"
                "Use these ids with `np.py show <pid>`. 'first paragraph of the Discussion' = the first id listed "
                "under Discussion.\n\n")
        for d in docs:
            cur, rows = None, []
            for p in d["paragraphs"]:
                sec = p.get("section") or "(before first heading)"
                if sec != cur:
                    rows.append([sec, []])
                    cur = sec
                if p["kind"] in ("body", "caption"):
                    rows[-1][1].append("%s%s" % (p["pid"], " [caption]" if p["kind"] == "caption" else ""))
            f.write("## %s\n\n" % d["source_id"])
            for sec, pids in rows:
                if not pids:
                    continue
                shown = pids if len(pids) <= 12 else pids[:10] + ["... %d more ..." % (len(pids) - 11), pids[-1]]
                f.write("- **%s** (%d paragraphs): %s\n" % (sec, len(pids), ", ".join(shown)))
            f.write("\n")
    cands = candidates(docs)
    if items and docs:
        idx = align.Index(docs)
        with open(os.path.join(work, "items.md"), "w", encoding="utf-8") as f:
            f.write("# Task items and the paragraphs most likely to hold their evidence\n\n"
                    "Ranked by word overlap; read them, and use np.py find for other wording. "
                    "Answer from the paragraph text only.\n\n")
            for it in items:
                f.write("## %s (%s): %s\n\n" % (it["item_id"], it["kind"], it["text"]))
                shown = []
                for p in idx.search(it["text"], top=8, kinds=("body", "caption", "heading")):
                    if p["kind"] == "heading":
                        nxt = [q for q in idx.neighbours(p["pid"], 2) if q["kind"] in ("body", "caption")
                               and q.get("section") == p.get("section")]
                        p = nxt[0] if nxt else None
                    if p is None or p["pid"] in [x["pid"] for x in shown]:
                        continue
                    shown.append(p)
                    if len(shown) == 4:
                        break
                for p in shown:
                    f.write("- [%s] p.%s (%s) %s\n" % (p["pid"], p["page"], p.get("section") or "-",
                                                     p["text"][:600]))
                f.write("\n")
    with open(os.path.join(work, "candidates.md"), "w", encoding="utf-8") as f:
        f.write("# Candidate claim sentences (ranked by section and cue words; you still decide)\n\n")
        for c in cands:
            f.write("- [%s] (%s) %s\n" % (c["pid"], c["section"] or "-", c["sentence"]))
    early = {"case_id": cid, "run_status": "partial" if docs and not problems else "failed",
             "status_reason": "prepare finished; claims not yet extracted" + (
                 "; problems: " + " | ".join(problems) if problems else ""),
             "sources": [{k: v for k, v in s.items() if k != "metadata_basis"} for s in sources],
             "claims": [], "answers": [], "uncertainties": problems, "limitations": ["early checkpoint"]}
    for fdef in fields:
        name = fdef["name"] if isinstance(fdef, dict) else str(fdef)
        early.setdefault(name, None)
    extract.dump(early, os.path.join(output, "result.json"))
    return pack, docs, cands
