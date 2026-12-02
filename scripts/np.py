#!/usr/bin/env python3
"""nanopub-claims command line. Python 3.8+, stdlib only (PyMuPDF/pdfplumber/pypdf/pdftotext/tesseract used if present).

  python np.py prepare  [--input /input] [--work /app/work] [--output /app/output]
  python np.py find     "words to search"          # paragraphs ranked by term overlap
  python np.py scope    "Results" --pages 4-6     # paragraphs within a section or page range
  python np.py page     S1 14                   # render a page for table or scan inspection
  python np.py show     S1:p3.2 [S1:p3.3 ...]      # numbered evidence spans
  python np.py locate   "exact words from paper"   # where a quote is (exact/fuzzy/not_found)
  python np.py check    [--draft /app/work/draft.json]   # dry run of finalize; saves issues per claim
  python np.py finalize [--draft /app/work/draft.json]   # writes result.json + exports into --output
"""
import argparse
import glob
import re
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from nplib import align, draftio, finalize, prepare  # noqa: E402
from nplib.scope import (  # noqa: E402
    _matches_scope, _scope_block_paragraphs, _scope_coverage, _section_title, _structured_abstract_ids,
)


def _find_work():
    """Locate the work directory that holds pack.json: NP_WORK, /app/work, then nearby candidates
    (the cwd - the harness runs the agent in /app - and the parent's sibling work dirs)."""
    cands = [os.environ.get("NP_WORK"), "/app/work", "./work", "../work"]
    here = os.getcwd()
    for up in (here, os.path.dirname(here), os.path.dirname(os.path.dirname(here))):
        cands += [os.path.join(up, "work"), os.path.join(up, "app", "work"),
                  os.path.join(up, "app", "first_run", "work")]
    cands += sorted(glob.glob(os.path.join(here, "**", "pack.json"), recursive=True)[:5])
    for c in cands:
        if not c:
            continue
        p = c if c.endswith("pack.json") else os.path.join(c, "pack.json")
        if os.path.isfile(p):
            return os.path.dirname(p)
    return None


def _defaults(a):
    a.input = a.input or os.environ.get("NP_INPUT") or ("/input" if os.path.isdir("/input") else ".")
    a.work = a.work or os.environ.get("NP_WORK") or _find_work()
    a.work = a.work or ("/app/work" if os.path.isdir("/app") else "./work")
    a.output = a.output or os.environ.get("NP_OUTPUT") or ("/app/output" if os.path.isdir("/app") else "./output")
    return a


def _index(work, *, pack=None):
    if pack is None:
        with open(os.path.join(work, "pack.json"), encoding="utf-8") as f:
            pack = json.load(f)
    docs = []
    for s in pack["sources"]:
        with open(os.path.join(work, "doc_%s.json" % s["source_id"]), encoding="utf-8") as f:
            docs.append(json.load(f))
    return align.Index(docs)


def _improve_hints(c, idx):
    """Warnings turned into one concrete action each, so a weak model can act on them immediately."""
    from nplib import textnorm as tn
    hints = []
    codes = {i["code"]: i for i in c.get("quality_issues", [])}
    if "Q22_EVIDENCE_NOT_MINIMAL" in codes:
        e = next((e for e in c["evidence"] if e.get("match") in ("exact", "fuzzy")), None)
        p = idx.get(e["pid"]) if e else None
        import re as _re
        key_nums = {tn.numbers(x)[0] for x in _re.findall(r"\d+(?:\.\d+)?\s*%", c.get("statement") or "")} or \
            set(tn.numbers(c.get("statement") or ""))
        best = None
        if p:
            for si, s in enumerate(tn.sentences(p["text"]), 1):
                for ci, cl in enumerate(tn.clauses(s)):
                    cl_key = {tn.numbers(x)[0] for x in _re.findall(r"\d+(?:\.\d+)?\s*%", cl)} or set(tn.numbers(cl))
                    if key_nums and key_nums <= cl_key and not (cl_key - key_nums):
                        ref = "%s#%d%s" % (e["pid"], si, chr(97 + ci) if len(tn.clauses(s)) > 1 else "")
                        if best is None or len(cl) < len(best[1]):
                            best = (ref, cl)
        hints.append("evidence carries a second number; cite the smaller clause %s" % best[0] if best else
                     "evidence carries a second number; quote only the words for this claim's number "
                     "({\"quote\": \"...\", \"pid\": \"%s\"})" % (e["pid"] if e else "<pid>"))
    if "Q13_CITE_THROUGH" in codes:
        hints.append("evidence cites other work [n]: if the claim is about that work use claim_type background "
                     "and evidence_type citation; if it compares this paper's result with it use comparison")
    if "Q23_NOT_SELF_CONTAINED" in codes:
        hints.append("replace '%s' by what it refers to, so the statement stands alone" % codes[
            "Q23_NOT_SELF_CONTAINED"].get("detail"))
    if "Q24_SELF_REFERENCE" in codes:
        hints.append("drop '%s' and state the finding itself; keep any hedge in certainty" % codes[
            "Q24_SELF_REFERENCE"].get("detail"))
    if "Q07_HEDGE_LOST" in codes:
        hints.append("the evidence is hedged (%s): set certainty to hedged" % ", ".join(
            codes["Q07_HEDGE_LOST"].get("detail") or []))
    return hints


def _read_batch(a, loader):
    source = a.args[0] if a.args else a.draft or "-"
    try:
        if source == "-":
            data = loader(sys.stdin.read())
        else:
            with open(source, encoding="utf-8-sig") as stream:
                data = loader(stream.read())
        if not isinstance(data, (dict, list)):
            raise ValueError("expected a JSON object or list")
    except (OSError, ValueError) as error:
        print(json.dumps({"saved": False, "source": "stdin" if source == "-" else source,
                          "error": str(error), "hint": "Pass the UTF-8 batch file as a positional argument."},
                         ensure_ascii=False))
        return None
    return data


def _publish_json(work, name, data, *, replace):
    fd, pending = tempfile.mkstemp(dir=work, prefix=".import-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=1)
        path = os.path.join(work, name)
        if replace:
            os.replace(pending, path)
        else:
            os.link(pending, path)
    finally:
        try:
            os.unlink(pending)
        except FileNotFoundError:
            pass


def _save_part(work, data):
    number = len(draftio.parts(work)) + 1
    while True:
        name = "draft_%02d.json" % number
        try:
            _publish_json(work, name, data, replace=False)
            return name
        except FileExistsError:
            number += 1


def _import_checkpoint(a, new_part, existing):
    if not new_part:
        path = os.path.join(a.output, "result.json")
        try:
            published = os.stat(path).st_mtime_ns
            if all(os.stat(part).st_mtime_ns <= published for part in draftio.parts(a.work)):
                with open(path, encoding="utf-8") as stream:
                    current = json.load(stream)
                if isinstance(current, dict):
                    current["run_status"] = current.get("run_status") or current.get("status") or "unknown"
                    return current, len(existing)
        except (OSError, ValueError):
            pass
    saved = finalize.run(a.work, a.output, checkpoint=True, canonical=True)
    return saved, len(saved["claims"])


def _answer_blockers(answers):
    blockers = []
    for answer in answers:
        row = {"question_id": answer["question_id"]}
        if answer.get("status_note"):
            row["status_note"] = answer["status_note"]
        if answer.get("number_check") and answer["kind"] == "question":
            row.update(answer["number_check"])
        if len(row) > 1:
            blockers.append(row)
    return blockers


def _answer_blocker_summary(blockers):
    short = []
    for row in blockers[:3]:
        item = {"question_id": str(row["question_id"])[:32]}
        if row.get("status_note"):
            item["status_note"] = row["status_note"][:160]
        if row.get("numbers_not_in_evidence"):
            item["numbers_not_in_evidence"] = [value[:48] for value in row["numbers_not_in_evidence"][:4]]
        short.append(item)
    return {"answer_blocker_count": len(blockers), "answer_blockers": short} if blockers else {}


def _import_receipt(a, index, saved, total, receipt, report, problems=(), restored=()):
    with open(os.path.join(a.work, "pack.json"), encoding="utf-8") as stream:
        blocks = json.load(stream).get("requested_blocks", [])
    diagnostics = "import-check.json"
    diagnostics_path = os.path.join(a.work, diagnostics)
    if isinstance(saved.get("claims"), list):
        coverage = _scope_coverage(blocks, index, saved["claims"])
    else:
        try:
            with open(diagnostics_path, encoding="utf-8") as stream:
                coverage = json.load(stream).get("coverage", [])
        except (OSError, ValueError, AttributeError):
            coverage = _scope_coverage(blocks, index, [])
    receipt.update(claims_so_far=total, checkpoint_status=saved["run_status"],
                   diagnostics=diagnostics, problem_count=len(problems))
    if problems:
        receipt["problems"] = []
        for problem in problems[:3]:
            example = dict(problem, ref=problem["ref"][:64])
            if "claim_id" in example:
                example["claim_id"] = example["claim_id"][:32]
            receipt["problems"].append(example)
    blockers = [row for row in report if row.get("fix")]
    receipt["blocker_count"] = len(blockers)
    receipt["blockers"] = [{"claim_id": str(row["claim_id"])[:32], "fix": row["fix"][:3]} for row in blockers[:3]]
    answer_blockers = [row for row in report if row.get("question_id")]
    receipt.update(_answer_blocker_summary(answer_blockers))
    if coverage:
        receipt["coverage"] = coverage[:8]
        receipt["coverage_more"] = max(0, len(coverage) - 8)
        if any(block["first_pid"] and not block["with_evidence"] for block in coverage):
            receipt["next"] = "Save a key finding in the next located block without evidence."
        elif any(not block["first_pid"] for block in coverage):
            receipt["next"] = "Check missing sections against the source and save any findings you can locate."
        else:
            receipt["next"] = "Review any important gaps against the original task, then finalize."
    else:
        receipt["next"] = "Continue with the requested items or finalize. Read diagnostics for details."
    if restored:
        receipt["restored_file_count"] = len(restored)
    if problems or not receipt.get("replayed_claims") or receipt["saved"] or not os.path.isfile(diagnostics_path):
        _publish_json(a.work, diagnostics, dict(receipt, check=report, problems=list(problems), coverage=coverage,
                                               answer_blockers=answer_blockers,
                                               guard_restored=list(restored)), replace=True)
    print(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))


def _add(a):
    """Save one batch (JSON object/list from a file or stdin) as the next draft_NN.json and check it at once."""
    data = _read_batch(a, draftio._loose_json)
    if data is None:
        return 2
    restored = _guarded_work(a)
    data = draftio.split_rows(data) if isinstance(data, list) else data
    previous = draftio.load(a.work)[0]
    rows, replayed = draftio.identify_claims(data.get("claims", []), previous["claims"])
    answers = data.get("answers", [])
    data["claims"] = rows
    path = _save_part(a.work, data) if any(data.values()) else None
    idx = _index(a.work)
    from nplib import finalize as fz, quality
    vocab = fz.load_vocab()
    report = []
    for i, raw_c in enumerate(rows, 1):
        c = fz.normalise_claim(raw_c, i, vocab)
        fz.bind_evidence(c, idx, vocab)
        c["quality_issues"] = quality.check_claim(c, vocab, idx.text_fn())
        c["support_status"] = quality.support_status(c)
        row = {"claim_id": c["claim_id"], "statement": c["statement"][:70], "support": c["support_status"],
               "evidence": [(e["match"], e.get("pid")) for e in c["evidence"]],
               "fix": [i["code"] for i in c["quality_issues"] if i["severity"] == "error"]}
        if any(e.get("not_found_reason") for e in c["evidence"]):
            row["why"] = [e["not_found_reason"] for e in c["evidence"] if e.get("not_found_reason")]
        hints = _improve_hints(c, idx)
        if hints:
            row["improve"] = hints
        report.append(row)
    saved, total = _import_checkpoint(a, path, previous["claims"])
    checked_answers = {str(answer["question_id"]): answer for answer in saved.get("answers") or []
                       if isinstance(answer, dict) and "question_id" in answer}
    for ans in answers:
        if not isinstance(ans, dict):
            continue
        identifier = str(ans.get("question_id") or ans.get("item_id") or ans.get("id") or "")
        verified = checked_answers.get(identifier)
        if verified:
            report.append({"answer": identifier, "status": verified["status"],
                           "evidence": [(e["match"], e.get("pid")) for e in verified["evidence"]]})
    if answers:
        report.extend(_answer_blockers(answer for answer in checked_answers.values()
                                       if answer.get("answer") is not None or answer.get("evidence")))
    _import_receipt(a, idx, saved, total, {"saved": path, "claims_in_batch": len(rows), "answers_in_batch": len(answers),
                                         "replayed_claims": replayed}, report, restored=restored)
    return 0


def _guarded_work(a):
    """Editing pack.json / doc_*.json breaks every later quote check. Report it and restore the file."""
    from pathlib import Path
    import shutil
    g = os.path.join(a.work, ".guard")
    os.makedirs(g, exist_ok=True)
    fixed = []
    for name in ["pack.json"] + [n for n in os.listdir(a.work) if n.startswith("doc_") and n.endswith(".json")]:
        cur = os.path.join(a.work, name)
        snap = os.path.join(g, name)
        if not os.path.isfile(cur):
            continue
        if not os.path.isfile(snap):
            shutil.copyfile(cur, snap)
        elif Path(cur).read_bytes() != Path(snap).read_bytes():
            shutil.copyfile(snap, cur)
            fixed.append(name)
    return fixed


_SIMPLE_TRIPLE = re.compile(
    r"^(?P<subject>[^,;:().!?]+?)\s+"
    r"(?P<verb>increases?|increased|decreases?|decreased|reduces?|reduced|outperforms?|outperformed|"
    r"exceeds?|exceeded|produces?|produced|requires?|required)\s+"
    r"(?P<object>[^;!?]+?)\s*[.!?]?$",
    re.I,
)


def _apply_fields(statement, edits, vocab):
    """Infer common direct triples only when both entity spans can be read from the statement."""
    match = _SIMPLE_TRIPLE.fullmatch(statement)
    fields = {name: edits.get(name) or "" for name in ("subject", "relation", "object", "relation_text")}
    if match and not re.search(r"\b(?:and|whereas|while|respectively)\b", statement, re.I):
        fields["subject"] = fields["subject"] or match["subject"]
        fields["object"] = fields["object"] or match["object"]
        fields["relation_text"] = fields["relation_text"] or match["verb"]
    if fields["relation_text"] and not fields["relation"]:
        fields["relation"] = finalize.map_relation_text(fields["relation_text"], vocab) or "other"
    return fields


def _apply(a, edits):
    """Save clause-based claims and retain missing entity fields for review."""
    from nplib import textnorm as tn, finalize as fz, quality
    vocab = fz.load_vocab()
    fixed = _guarded_work(a)
    idx = _index(a.work)
    os.makedirs(a.work, exist_ok=True)
    existing = draftio.load(a.work)[0]["claims"]
    made, problems = [], []
    for row_number, ed in enumerate(edits, 1):
        if not isinstance(ed, dict):
            continue
        ref = str(ed.get("from") or ed.get("clause") or ed.get("ref") or "")
        pid, _, part = ref.partition("#")
        p = idx.get(pid.strip())
        text = tn.clause_ref_text(p["text"], part) if p and part else None
        if not text and p and (ed.get("table_ref") or part == "row"):
            text = tn.collapse(p["text"])
        if not text and p and not part:
            text = tn.collapse(p["text"])
        if not text:
            if ref.strip():
                hint = "Unresolved selector. Run np.py show <pid> and correct the reference."
            elif ed.get("evidence"):
                hint = "Explicit evidence without a selector. Save this row with np.py add <batch-file>."
            else:
                hint = "Missing selector. Run np.py show <pid> and put a displayed reference in 'from'."
            problem = {"row": row_number, "ref": ref, "problem": hint}
            if ed.get("claim_id"):
                problem["claim_id"] = str(ed["claim_id"])
            problems.append(problem)
            continue
        stmt = tn.collapse(ed.get("statement") or text).strip(" ,;")
        stmt = stmt[:1].upper() + stmt[1:]
        if stmt and not stmt.endswith((".", "%", "。")) and not re.search(r"\d$", stmt):
            stmt += "."
        fields = _apply_fields(stmt, ed, vocab)
        ct = ed.get("claim_type") or (
            "quantitative_finding" if tn.numbers(stmt) else "finding"
        )
        certainty = ed.get("certainty") or ("hedged" if tn.has_any(text, tn.HEDGES) else "asserted")
        evidence = ed.get("evidence")
        if not evidence:
            selector = {"table_ref": ref} if ref.endswith("#row") else {"clause": ref}
            evidence = [dict(selector, evidence_type=ed.get("evidence_type") or "direct_statement")]
        row = {"statement": stmt, **fields, "claim_type": ct, "certainty": certainty,
               "qualifiers": ed.get("qualifiers") or [], "evidence": evidence}
        if ed.get("claim_id"):
            row["claim_id"] = str(ed["claim_id"])
        made.append(row)
    made, replayed = draftio.identify_claims(made, existing)
    path = _save_part(a.work, {"claims": made}) if made else None
    rep = []
    for raw_c in made:
        c = fz.normalise_claim(raw_c, 1, vocab)
        fz.bind_evidence(c, idx, vocab)
        c["quality_issues"] = quality.check_claim(c, vocab, idx.text_fn())
        rep.append({"claim_id": c["claim_id"], "support": quality.support_status(c),
                    "evidence": [(e["match"], e.get("pid")) for e in c["evidence"]],
                    "fix": [i["code"] for i in c["quality_issues"] if i["severity"] == "error"]})
    saved, total = _import_checkpoint(a, path, existing)
    _import_receipt(a, idx, saved, total, {"saved": path if made or replayed else False, "claims_added": len(made),
                                         "replayed_claims": replayed}, rep, problems, restored=fixed)
    return 0 if made or replayed else 2


def _tables(a):
    """Find captions and number-rich passage candidates with nearby, same-source context."""
    idx = _index(a.work)
    query = " ".join(a.args).strip()
    table_label = re.compile(r"^(?:table\s*|表\s*)[A-Z]?\d+[A-Z]?(?!\w)", re.I)
    named_table = table_label.fullmatch(query)
    if named_table:
        label = re.sub(r"\s+", "", query).casefold()
    term = re.compile(re.escape(" ".join(a.query.split())), re.I) if a.query and a.query.strip() else None

    def matches_caption(caption):
        if named_table:
            return re.sub(r"\s+", "", caption["label"]).casefold() == label
        return not query or query.casefold() in caption["text"].casefold() or query.casefold() == caption["pid"].casefold()

    captions, rows = [], []
    last_caption, header_candidates = {}, {}
    for para, *_ in idx.paras:
        text = " ".join(para["text"].split())
        source = para["pid"].split(":", 1)[0]
        location = {"page": para["page"], "section": para.get("section"), "text": text[:320]}
        heading = table_label.match(text)
        if heading and (para["kind"] == "caption" or re.match(r"[.:：]", text[heading.end():].lstrip())):
            caption = {"pid": para["pid"], "label": heading.group(), **location}
            last_caption[source] = caption
            header_candidates[source] = []
            if matches_caption(caption):
                captions.append(caption)
            continue
        if para["kind"] in ("heading", "caption"):
            last_caption.pop(source, None)
            continue
        if para["kind"] not in ("body", "fragment"):
            continue
        caption = last_caption.get(source)
        if caption and (caption["section"] != location["section"] or not 0 <= para["page"] - caption["page"] <= 1):
            caption = None
        cells = re.findall(r"(?<!\w)[−-]?\d+(?:[.,]\d+)?(?:%|\b)", text)
        if len(cells) < 3 and not (caption and len(cells) >= 2 and len(text.split()) <= 22):
            if caption and para["page"] == caption["page"] and len(text) <= 100 and not cells:
                headers = header_candidates[source]
                if len(headers) < 6:
                    headers.append({"pid": para["pid"], "text": text})
            continue
        if named_table and (not caption or not matches_caption(caption)):
            continue
        if query and not named_table and query.casefold() not in text.casefold() and not (caption and matches_caption(caption)):
            continue
        match = term.search(text) if term else None
        if term and not match:
            continue
        if match:
            start = max(0, match.start() - 36)
            location["text"] = text[start:start + 320]
        row = {"ref": para["pid"] + "#row", **location, "layout_args": ["page", source, str(para["page"])]}
        if caption:
            row["nearby_caption_pid"] = caption["pid"]
            if term and para["page"] == caption["page"] and header_candidates[source]:
                row["header_candidates"] = header_candidates[source].copy()
        rows.append(row)
    return json.dumps({"captions": captions[:a.top], "row_candidates": rows[:a.top],
                       "more_rows": max(0, len(rows) - a.top),
                       "how": "Confirm row, column and unit with layout_args when needed. Save the reported value "
                              "as a claim and cite its exact row slice by quote and pid with add. Header candidates "
                              "are nearby text and need a layout check before assigning cells."},
                      ensure_ascii=False, indent=1)


def _numbered_spans(text, limit=None):
    from nplib import textnorm as tn

    lines = []
    for number, sentence in enumerate(tn.sentences(text), 1):
        clauses = tn.clauses(sentence)
        if len(clauses) == 1:
            lines.append("  (%d) %s" % (number, sentence))
        else:
            for offset, clause in enumerate(clauses):
                lines.append("     (%d%s) %s" % (number, chr(97 + offset), clause))
    display = "\n".join(lines)
    if limit and len(display) > limit:
        return display[:limit] + "\n  […] Open the full paragraph with show."
    return display


def _scope(a, index, blocks):
    requested = _section_title(" ".join(a.args))
    pages = set()
    if a.pages:
        try:
            for part in a.pages.split(","):
                bounds = [int(n) for n in part.split("-")]
                first, last = bounds[0], bounds[-1]
                if len(bounds) > 2 or not 1 <= first <= last <= 10000:
                    raise ValueError
                pages.update(range(first, last + 1))
        except ValueError:
            print("Use a page range such as --pages 4-6,9.")
            return 2
    paragraphs = [para for para, *_ in index.paras]
    run_in_labels = {_section_title(block["label"]) for block in blocks if block.get("run_in")}
    if requested in run_in_labels:
        # Resolve block ownership before filtering pages, since the anchor can be on an earlier page.
        block_ids = set()
        for block, paragraph_ids in _scope_block_paragraphs(blocks, index):
            if block.get("run_in") and _section_title(block["label"]) == requested:
                block_ids.update(paragraph_ids)
        sections = [para for para in paragraphs if para["pid"] in block_ids]
    else:
        abstract_ids = _structured_abstract_ids(paragraphs) if requested == "abstract" else set()
        sections = [para for para in paragraphs if para["kind"] not in ("reference", "heading")
                    and (_matches_scope(para, requested) or para["pid"] in abstract_ids)]
    if pages:
        sections = [para for para in sections if para["page"] in pages]
    if a.query:
        positions = {p["pid"]: i for i, p in enumerate(index.search(a.query, top=len(index.paras)))}
        sections.sort(key=lambda p: positions.get(p["pid"], len(positions)))
    for para in sections[:a.top]:
        excerpt = " ".join(para["text"].split())
        prefix = "[%s] page %s | %s" % (para["pid"], para["page"], para.get("section") or "Front matter")
        if a.spans:
            print(prefix)
            print(_numbered_spans(para["text"], limit=900))
        else:
            print(prefix + " | " + excerpt[:220])
    if len(sections) > a.top:
        print("%s matching paragraphs. Narrow by section or page, or increase --top." % len(sections))
    if not sections:
        print("No matching paragraphs. Try the page range without a section name, or use find.")
    return 0


def _page(a):
    from pathlib import Path
    import shutil
    import subprocess

    if len(a.args) != 2 or not re.fullmatch(r"S\d+", a.args[0]) or not a.args[1].isdigit():
        print("Use np.py page S1 4 with a source ID and 1-based PDF page.")
        return 2
    source, number = a.args[0], int(a.args[1])
    pack = json.loads((Path(a.work) / "pack.json").read_text(encoding="utf-8"))
    material = next((row for row in pack["sources"] if row["source_id"] == source), None)
    if not material or material.get("format") != "pdf" or not 1 <= number <= material["page_count"]:
        print("No PDF page %d for source %s." % (number, source))
        return 2
    folder = Path(a.work) / "page_previews"
    folder.mkdir(exist_ok=True)
    target = folder / ("%s-p%d.png" % (source, number))
    layout = target.with_suffix(".txt")
    if not target.is_file():
        try:
            import fitz
        except ImportError:
            renderer = shutil.which("pdftoppm")
            if not renderer:
                print("PDF rendering requires PyMuPDF or pdftoppm. Inspect the original PDF with available tools.")
                return 2
            try:
                with open(material["file"], "rb") as pdf:
                    completed = subprocess.run([renderer, "-f", str(number), "-l", str(number), "-singlefile",
                                                "-png", "-r", "140", "-"], stdin=pdf, capture_output=True, timeout=35)
                rendered = completed.returncode == 0 and completed.stdout.startswith(b"\x89PNG")
                if rendered:
                    target.write_bytes(completed.stdout)
            except (OSError, subprocess.TimeoutExpired):
                rendered = False
            if not rendered:
                print("PDF rendering failed. Inspect the original PDF with available tools.")
                return 2
        else:
            with fitz.open(material["file"]) as pdf:
                page = pdf[number - 1]
                page.get_pixmap(dpi=140).save(str(target))
                lines = {}
                for x0, y0, x1, _, word, *_ in page.get_text("words"):
                    lines.setdefault(round(y0 / 3), []).append((x0, x1, word))
                if lines:
                    rows = []
                    for cells in (sorted(lines[y]) for y in sorted(lines)):
                        row, previous = "", cells[0][0]
                        for left, right, word in cells:
                            gap = left - previous
                            row += (" " * max(1, min(30, round(gap / 4))) if row else "") + word
                            previous = right
                        rows.append(row)
                    layout.write_text("\n".join(rows) + "\n", encoding="utf-8")
    data = {"source_id": source, "page": number, "image": str(target.resolve()),
            "next": "Read the layout text for rows and headers. Use the image when image input is available."}
    if layout.is_file():
        data["layout_text"] = str(layout.resolve())
    print(json.dumps(data, ensure_ascii=False))
    return 0


FINALIZE_RESERVE = 180
WRITE_REMINDER_READS = 5


def _budget(work, reset=False, bump=False):
    """Advise on the remaining budget while preserving access to evidence."""
    b = {"start": None, "calls": 0, "writes": 0}
    path = os.path.join(work, "budget.json") if work else None
    if path and os.path.isfile(path) and not reset:
        try:
            with open(path, encoding="utf-8") as source:
                b = json.load(source)
        except Exception:
            pass
    if reset or not b.get("start"):
        b = {"start": time.time(), "calls": 0, "writes": 0}
    if bump:
        b["calls"] = int(b.get("calls", 0)) + 1
    if path:
        try:
            os.makedirs(work, exist_ok=True)
            with open(path, "w", encoding="utf-8") as output:
                json.dump(b, output)
        except Exception:
            pass
    used, elapsed = b.get("calls", 0), time.time() - (b.get("start") or time.time())
    b.pop("stop", None)
    if elapsed >= 900 - FINALIZE_RESERVE:
        b["notice"] = "%d s elapsed. Save current decisions and finalize before gathering more evidence." % elapsed
    elif used >= WRITE_REMINDER_READS and not b.get("writes"):
        b["notice"] = "Some source spans may already answer the task. Save those decisions before more reading."
    else:
        b.pop("notice", None)
    return b


def _finalization_receipt(a, result, output, elapsed):
    rows = [{"claim_id": c["claim_id"], "support": c["support_status"], "conf": c["confidence"],
             "evidence": [(e["match"], e.get("pid")) for e in c["evidence"]],
             "issues": ["%s:%s" % (i["code"], i["severity"][0]) for i in c["quality_issues"]]}
            for c in result["claims"]]
    answers = [(x["question_id"], x["status"]) for x in result["answers"]]
    not_reported = [x["question_id"] for x in result["answers"]
                    if x["kind"] == "question" and x["status"] == "not_reported"]
    answer_blockers = _answer_blockers(result["answers"])
    contract = result.get("contract_check") or {}
    trig = result["exports"].get("trig_check")
    missing = contract.get("unfilled_paths") or []
    invalid = contract.get("invalid_paths") or []
    blockers = []
    for row in rows:
        errors = [issue[:-2] for issue in row["issues"] if issue.endswith(":e")]
        if errors:
            blockers.append({"claim_id": str(row["claim_id"])[:32], "fix": errors[:3]})
    publication = "preview"
    digest = None
    ready = False
    next_step = "Finalize to publish the checked result and exports."
    if a.cmd == "finalize":
        digest = finalize.published_result_hash(a.work, output)
        publication = "verified" if digest else "unverified"
        ready = bool(digest and result["run_status"] == "success" and not (
            blockers or answer_blockers or missing or invalid or result.get("scope_gaps") or
            (trig and trig.get("problems"))))
        if ready:
            next_step = "Finish now with a brief final response. The published result and exports are ready."
            if not_reported:
                next_step += " Use the saved uncertainty for not-reported items. Reserve positive evidence rows for supported findings."
        elif not digest:
            next_step = "The published result does not match its checked copy. Run finalize to republish from the saved draft."
        else:
            next_step = "Fix consequential gaps by item ID and finalize again, or keep the saved partial result."
    diagnostics = a.cmd + "-details.json"
    details = {"run_status": result["run_status"], "status_reason": result["status_reason"],
               "claims": rows, "answers": answers, "contract_check": contract, "trig_check": trig,
               "publication": publication, "ready_to_deliver": ready, "result_sha256": digest,
               "written_to": output, "finalize_seconds": round(elapsed, 1), "next": next_step}
    if answer_blockers:
        details.update(answer_blocker_count=len(answer_blockers), answer_blockers=answer_blockers)
    if not_reported:
        details.update(not_reported_count=len(not_reported), not_reported_items=not_reported)
    if result.get("scope_gaps"):
        details["scope_gaps"] = result["scope_gaps"]
    _publish_json(a.work, diagnostics, details, replace=True)
    if a.all:
        return dict(details, diagnostics=diagnostics)

    receipt = {key: details[key] for key in ("run_status", "ready_to_deliver", "publication", "result_sha256",
                                            "written_to", "finalize_seconds", "next")}
    receipt.update(_answer_blocker_summary(answer_blockers))
    if not_reported:
        receipt.update(not_reported_count=len(not_reported),
                       not_reported_items=[str(item)[:32] for item in not_reported[:3]])
    if "scope_gaps" in details:
        receipt["scope_gaps"] = [label[:96] for label in details["scope_gaps"][:8]]
    return dict(receipt, diagnostics=diagnostics, status_reason=details["status_reason"][:240],
                claims_total=len(rows), answers_total=len(answers), blocker_count=len(blockers), blockers=blockers[:3],
                contract_check={"unfilled_count": len(missing), "unfilled_paths": [p[:96] for p in missing[:4]],
                                "invalid_count": len(invalid), "invalid_paths": [p[:96] for p in invalid[:4]]},
                trig_check={"problem_count": len(trig.get("problems") or []),
                            "rdflib_triples": trig.get("rdflib_triples")} if trig else None)


def main(argv=None):
    ap = argparse.ArgumentParser(description="nanopub-claims")
    ap.add_argument("cmd", choices=["prepare", "find", "show", "scope", "locate", "add", "apply", "tables", "page",
                                    "check", "finalize", "verify"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--input")
    ap.add_argument("--work")
    ap.add_argument("--output")
    ap.add_argument("--draft", help="read a draft file for add, apply, check or finalize")
    ap.add_argument("--pages", help="scope: 1-based PDF page numbers or ranges, such as 1,4-6")
    ap.add_argument("--query", help="scope: rank by these terms; tables: find a literal row label or value")
    ap.add_argument("--spans", action="store_true", help="scope: include numbered evidence spans")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--all", action="store_true", help="show all requested paragraphs or print full check details")
    a = _defaults(ap.parse_intermixed_args(argv))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if a.cmd != "prepare":
        b = _budget(a.work, bump=a.cmd in ("find", "show", "scope", "tables", "locate", "page"))
        if a.cmd in ("apply", "add"):
            b["writes"] = int(b.get("writes", 0)) + 1
            try:
                with open(os.path.join(a.work, "budget.json"), "w", encoding="utf-8") as output:
                    json.dump(b, output)
            except Exception:
                pass
        if b.get("notice") and a.cmd in ("find", "show", "scope"):
            print(b["notice"])

    if a.cmd == "prepare":
        try:
            pack, docs, cands = prepare.run(a.input, a.work, a.output)
        except prepare.PrepareConflict as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
        _budget(a.work, reset=True)
        sources = []
        for source in pack["sources"]:
            metadata = source["metadata"]
            sources.append({"source_id": source["source_id"], "pages": source["page_count"],
                            "paragraphs": source["paragraph_count"], "backend": source["extraction"].get("backend"),
                            "ocr": source["extraction"].get("ocr"), "title": metadata.get("title"),
                            "year": metadata.get("year"), "identifier": metadata.get("doi") or metadata.get("arxiv_id"),
                            "metadata_missing": source["metadata_missing"]})
        receipt = {"case_id": pack["case_id"], "task_md": pack["task_path"], "sources": sources,
                   "contract_fields": [f["name"] for f in pack["contract_fields"]],
                   "problems": pack["problems"], "candidates": len(cands)}
        if pack["task_items"]:
            receipt["next"] = "Read the task and items.md. Save the supported answers with np.py add, then finalize."
        elif pack.get("requested_blocks") and any(doc["paragraphs"] for doc in docs):
            receipt["first_scope_args"] = prepare.scope_args(pack["requested_blocks"][0])
            receipt["next"] = ("Read the task and pass first_scope_args to np.py as literal arguments. "
                               "Save the first grounded finding with np.py apply. See hints.md for the other blocks.")
        else:
            receipt["next"] = "Read hints.md and save the first grounded finding with np.py apply or add."
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "scope":
        with open(os.path.join(a.work, "pack.json"), encoding="utf-8") as stream:
            pack = json.load(stream)
        return _scope(a, _index(a.work, pack=pack), pack.get("requested_blocks", []))
    if a.cmd in ("find", "show", "locate"):
        idx = _index(a.work)
        q = " ".join(a.args)
        if a.cmd == "find":
            for p in idx.search(q, top=a.top):
                print("[%s] (%s) %s\n" % (p["pid"], p.get("section") or "-", p["text"][:700]))
        elif a.cmd == "show":
            from nplib import textnorm as tn
            pids = a.args if a.all else a.args[:3]
            for pid in pids:
                p = idx.get(pid)
                if not p:
                    print("[%s] not found. Paragraph ids look like S1:p3.2 (source:page.paragraph)." % pid)
                    continue
                if p["kind"] == "heading":
                    nxt = [q for q in idx.neighbours(pid, 3) if q["kind"] == "body" and q.get("section") == p.get(
                        "section") and q["pid"] != pid]
                    if nxt:
                        print("[%s] is the heading '%s'; its first paragraph is %s:" % (pid, p["text"], nxt[0]["pid"]))
                        pid, p = nxt[0]["pid"], nxt[0]
                sents = tn.sentences(p["text"])
                print("[%s] page %s, section %s, kind %s, %d sentences" % (pid, p["page"], p["section"], p["kind"],
                                                                         len(sents)))
                print(_numbered_spans(p["text"]))
                print()
            if len(pids) < len(a.args):
                print("Remaining paragraph IDs: %s" % " ".join(a.args[len(pids):]))
            if pids:
                print("Cite a displayed span with its paragraph ID and number, such as %s#1." % pids[0])
        else:
            print(json.dumps(idx.locate(q), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "apply":
        data = _read_batch(a, json.loads)
        if data is None:
            return 2
        edits = data.get("claims") if isinstance(data, dict) else data
        return _apply(a, edits or [])
    if a.cmd == "tables":
        print(_tables(a))
        return 0
    if a.cmd == "page":
        return _page(a)
    if a.cmd == "add":
        return _add(a)
    if a.cmd == "verify":
        print(json.dumps(finalize.guard(a.work, a.output), ensure_ascii=False, indent=1))
        return 0
    if a.cmd in ("check", "finalize"):
        out = a.output if a.cmd == "finalize" else os.path.join(a.work, "check_preview")
        t0 = time.time()
        r = finalize.run(a.work, out, a.draft, canonical=True, guarded=a.cmd == "finalize")
        receipt = _finalization_receipt(a, r, out, time.time() - t0)
        print(json.dumps(receipt, ensure_ascii=False, indent=1 if a.all else None))
        return 0


if __name__ == "__main__":
    sys.exit(main())
