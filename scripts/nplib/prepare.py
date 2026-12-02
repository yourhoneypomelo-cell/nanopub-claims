"""Step 1: read the case, extract every material, write the agent's reading pack and an early partial result."""
import datetime
import json
import os
import re

from . import align, caseio, draftio, extract, finalize, meta, textnorm as tn

CUE_RE = re.compile(r"\b(we (show|find|found|demonstrate|report|observe[d]?|propose|conclude)|our results|results "
                    r"(show|indicate|suggest)|significant(ly)?|increase[sd]?|decrease[sd]?|reduce[sd]?|decline[sd]?|"
                    r"outperform|improv|higher|lower|associated|correlat|caus|lead[s]? to|resulted|p\s*[<=]|"
                    r"\d+(\.\d+)?\s*%|fold|in contrast|however|suggest|indicat|demonstrat|reveal)", re.I)
SEC_WEIGHT = [(r"abstract|summary|摘要", 3), (r"conclu|结论", 3), (r"result|discussion|结果|讨论", 2),
              (r"introduction|background|引言", 0.5), (r"method|material|experiment|方法", 0.7)]
SCOPE_LABEL = re.compile(
    r"(?P<aside>\([^()\n]*\))|section\s+\d+(?:\.\d+)*|\b(?:abstract|introduction|methods|results|discussion|"
    r"conclusions?)\b(?!\s+subsections?\b)|['‘\"](?P<title>[^'’\"\n]{2,96})['’\"]", re.I,
)
SCOPE_PAGES = re.compile(r"\(\s*(?:pp?\.|pages?)\s*(\d{1,4})(?:\s*[-–—]\s*(\d{1,4}))?\s*\)", re.I)


def requested_blocks(task):
    """Suggest a first pass for split tasks that explicitly name sections in their scope."""
    start = re.search(r"\b(?:from|in|of)\s+(?:the\s+)?(?=[‘'\"]|\b(?:section|abstract|introduction|methods|"
                      r"results|discussion|conclusion)\b)", task, re.I)
    if not start:
        return []
    scope = re.split(r"[.!?](?=\s+[A-Z]|\s*$)|\n|\binto\s+atomic\b", task[start.end():], maxsplit=1)[0]
    mentions = [mention for mention in SCOPE_LABEL.finditer(scope) if not mention["aside"]]
    blocks = []
    for i, mention in enumerate(mentions):
        cited_title = mention["title"]
        title = cited_title or mention[0].title()
        stop = mentions[i + 1].start() if i + 1 < len(mentions) else len(scope)
        page_match = SCOPE_PAGES.search(scope, mention.end(), stop)
        pages = None
        if page_match:
            start_page, end_page = int(page_match[1]), int(page_match[2] or page_match[1])
            if 1 <= start_page <= end_page:
                pages = [start_page, end_page]
                if (cited_title and i and mentions[i - 1]["title"] and not blocks[-1]["page_range"]
                        and re.fullmatch(r"\s*(?:,\s*|and\s+)", scope[mentions[i - 1].end():mention.start()], re.I)):
                    blocks[-1]["page_range"] = pages
        blocks.append({"label": title, "page_range": pages, "run_in": bool(cited_title)})
    return blocks if len(blocks) >= 2 else []


def scope_args(block):
    """Give the agent a bounded first read, with the source label as a literal argument."""
    args = ["scope", block["label"]]
    if block["page_range"]:
        first, last = block["page_range"]
        args += ["--pages", str(first) if first == last else f"{first}-{last}"]
    return args + ["--top", "2", "--spans"]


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


def _save_checkpoint(output, cid, contract, sources, problems, status, reason):
    result = {"case_id": cid, "run_status": status,
              "status_reason": reason + ("; problems: " + " | ".join(problems) if problems else ""),
              "sources": [{k: v for k, v in source.items() if k != "metadata_basis"} for source in sources],
              "claims": [], "answers": [], "uncertainties": list(problems), "limitations": ["early checkpoint"],
              "change_log": []}
    delivered = finalize.project_contract(contract, result, {})
    finalize._write_result(output, delivered)


def _input_files(case_path, task_path, materials):
    # Include raw files even when extraction converts a JSON source to text. Inline sources are in case.json.
    paths = [case_path, *([task_path] if task_path else []),
             *(m["path"] for m in materials if m["kind"] == "file")]
    try:
        return [[os.path.abspath(path), meta.sha256_file(path)] for path in paths]
    except OSError:
        return None


class PrepareConflict(ValueError):
    """The work directory contains saved evidence for inputs we cannot match."""


def _saved_checkpoint(work, output):
    try:
        pack = caseio.read_json(os.path.join(work, "pack.json"))
        checkpoint = pack.get("prepare_checkpoint")
        if isinstance(checkpoint, dict) and checkpoint.get("output") == os.path.abspath(output):
            return checkpoint
    except (OSError, ValueError, AttributeError):
        pass
    return None


def run(input_dir, work, output):
    os.makedirs(work, exist_ok=True)
    case, task, case_path, task_path, err = caseio.load_case(input_dir)
    cid = caseio.case_id(case, input_dir)
    mats = caseio.find_materials(case, input_dir, case_path)
    docs, sources, problems = [], [], []
    if err:
        problems.append(err)
    if not mats:
        problems.append("no material file or inline text found in case.json or %s" % input_dir)
    contract = caseio.find_contract(case)
    fields = [f if isinstance(f, dict) else {"name": str(f)} for f in (caseio.contract_fields(contract) or [])]
    if not fields and isinstance(contract, (list, dict)):
        fields = [{"name": str(x)} for x in contract]
    items = caseio.task_items(case)
    result_path = os.path.join(output, "result.json")
    previous = _saved_checkpoint(work, output) if not err else None
    known_inputs = previous.get("input_files") if previous else None
    same_inputs = known_inputs and _input_files(case_path, task_path, mats) == known_inputs
    if not same_inputs and (draftio.parts(work) or os.path.isdir(os.path.join(work, ".guard"))
                            or os.path.isfile(os.path.join(work, "result.sha256"))):
        raise PrepareConflict("This work directory contains prior drafts or checked evidence for different or "
                              "unverified inputs. Run prepare with fresh --work and --output directories.")

    os.makedirs(output, exist_ok=True)
    keep_result = False
    if same_inputs:
        try:
            result = caseio.read_json(result_path)
            keep_result = (isinstance(result, dict) and result.get("case_id") == cid
                           and meta.sha256_file(result_path) != previous["empty_result_sha256"])
        except (OSError, ValueError, KeyError):
            pass
    if not keep_result:
        _save_checkpoint(output, cid, contract, sources, problems, "partial" if mats else "cannot_determine",
                         "material extraction started; claims and answers are pending")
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
        try:
            doc = extract.build_document(sid, path, work)
        except (OSError, UnicodeError) as e:
            problems.append("%s: cannot extract %s (%s)" % (sid, path, e))
            continue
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
        else:
            for error in doc["extraction"].get("ocr_errors", []):
                problems.append("%s: %s" % (sid, error))
        docs.append(doc)
        sources.append(src)
        extract.dump(doc, os.path.join(work, "doc_%s.json" % sid))
        if not keep_result:
            _save_checkpoint(output, cid, contract, sources, problems, "partial",
                             "material extraction in progress; claims and answers are pending")
    blocks = [] if items else requested_blocks(task)
    pack = {"case_id": cid, "case_path": case_path, "task_path": task_path, "sources": sources,
            "contract_fields": fields, "contract_raw": contract, "task_items": items, "problems": problems,
            "created": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"}
    if blocks:
        pack["requested_blocks"] = blocks
    if keep_result:
        pack["prepare_checkpoint"] = previous
    else:
        _save_checkpoint(output, cid, contract, sources, problems,
                         "partial" if any(doc["paragraphs"] for doc in docs) else "cannot_determine",
                         "prepare finished; claims and answers are pending")
        input_files = _input_files(case_path, task_path, mats) if not err else None
        if input_files:
            pack["prepare_checkpoint"] = {"output": os.path.abspath(output), "input_files": input_files,
                                          "empty_result_sha256": meta.sha256_file(result_path)}
    extract.dump(pack, os.path.join(work, "pack.json"))
    with open(os.path.join(work, "paragraphs.md"), "w", encoding="utf-8") as f:
        for d in docs:
            f.write("# %s  %s\n\n" % (d["source_id"], d["original_path"]))
            f.write(extract.table_of_paragraphs(d) + "\n\n")
    with open(os.path.join(work, "hints.md"), "w", encoding="utf-8") as f:
        f.write("# Case materials and reading task\n\n")
        f.write("- case_id: `%s`; material files: %s\n" % (cid, ", ".join(s["file"] for s in sources) or "none"))
        if task.strip():
            f.write("\n## Original task (task.md)\n\n")
            if len(task) <= 5000:
                f.write(task.rstrip() + "\n")
            else:
                f.write("Read the complete task at `%s` before drafting. The excerpt below is abridged.\n\n" % task_path)
                f.write(task[:5000].rstrip() + "\n")
        f.write("\n## Extracted materials and output\n\n")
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
            names = [field["name"] for field in fields]
            f.write("- output_contract fields: %s. Consult the contract in case.json for types or constraints "
                    "that affect your answer.\n" % ", ".join(names))
        if items:
            f.write("- Case items to decide (answer each by id): %s\n" % ", ".join(
                "%s (%s)" % (it["item_id"], it["kind"]) for it in items))
            f.write("- Read `items.md`, save the evidence-backed answers or verdicts with one `np.py add` "
                    "batch, then finalize. If an item still needs research, save the supported items first. "
                    "Use the item ID to repair that item.\n")
        if any(d["paragraphs"] for d in docs):
            f.write("- To draft claims, use `np.py apply <batch-file>` with clause references or "
                    "`np.py add <batch-file>` with exact quotes. "
                    "Keep each claim grounded, separate from its neighbors, and explicit about context.\n")
            f.write("- Send flat draft rows. The scripts read source metadata, bind cited text and pages, "
                    "generate identifiers, and build the case's nested output fields. Save the first draft "
                    "before checking `contract_check` for anything unresolved.\n")
            if not items:
                if blocks:
                    f.write("\n## First pass through the requested sections\n\n"
                            "Save one supported key finding per section or page block before repairing individual claims. "
                            "Use the original task for any scope this list misses.\n\n")
                    f.write("Pass each JSON list below as separate arguments to `np.py`. Treat the section "
                            "label as literal text. Save the first supported finding before reading further.\n\n")
                    for block in blocks:
                        f.write("- %s\n" % json.dumps(scope_args(block), ensure_ascii=False))
                f.write("- Minimal claim batch. Replace the example values with the actual claim and evidence. "
                        "Save it as a UTF-8 file in the work directory and run `np.py apply <batch-file>`.\n\n"
                        "```json\n"
                        '{"claims":[{"from":"S1:p2.3#1","statement":"Treatment reduced the observed error.",'
                        '"subject":"Treatment","relation":"decreases","object":"observed error"}]}\n'
                        "```\n")
        steps = []
        if items:
            steps += ["read `items.md`", "save answers with `np.py add`"]
        elif blocks:
            steps += ["read the first requested block", "save a grounded claim with `np.py apply`"]
        elif any(d["paragraphs"] for d in docs):
            steps += ["open an in-scope paragraph with `np.py show <pid>` (see `sections.md`)",
                      "save a grounded claim with `np.py apply`"]
        steps.append("`np.py finalize`")
        f.write("- Suggested steps: %s.\n" % " -> ".join(steps))
        if any((s.get("extraction") or {}).get("ocr") for s in sources):
            f.write("\nFor scanned pages, review the available OCR text and check ambiguous readings against the page "
                    "image if possible. OCR quotes are text matches, with page_verified=false.\n")
        f.write("\nUse `np.py finalize` to write the checked result.json and exports.\n")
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
                    f.write("- [%s] p.%s (%s)\n" % (p["pid"], p["page"], p.get("section") or "-"))
                    terms = set(tn.tokens(it["text"]))
                    sentences = list(enumerate(tn.sentences(p["text"]), 1))
                    ranked = sorted(sentences, key=lambda row: -len(set(tn.tokens(row[1])) & terms))
                    for number, sentence in ranked[:2]:
                        preview = sentence if len(sentence) <= 400 else sentence[:395] + " […]"
                        f.write("  - `%s#%d` %s\n" % (p["pid"], number, preview))
                f.write("\n")
    with open(os.path.join(work, "candidates.md"), "w", encoding="utf-8") as f:
        f.write("# Candidate claim sentences (ranked by section and cue words; you still decide)\n\n")
        for c in cands:
            f.write("- [%s] (%s) %s\n" % (c["pid"], c["section"] or "-", c["sentence"]))
    return pack, docs, cands
