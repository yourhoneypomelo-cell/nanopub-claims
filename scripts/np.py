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


def _index(work):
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
    blockers = [row for row in report if row.get("fix")]
    receipt["blocker_count"] = len(blockers)
    receipt["blockers"] = [{"claim_id": str(row["claim_id"])[:32], "fix": row["fix"][:3]} for row in blockers[:3]]
    if coverage:
        receipt["coverage"] = coverage[:8]
        receipt["coverage_more"] = max(0, len(coverage) - 8)
        receipt["next"] = ("Save a key finding in the next uncovered block before fixing individual claims."
                           if any(not block["with_evidence"] for block in coverage) else
                           "Review any important gaps against the original task, then finalize.")
    else:
        receipt["next"] = "Continue with the requested items or finalize. Read diagnostics for details."
    if restored:
        receipt["restored_file_count"] = len(restored)
    if not receipt.get("replayed_claims") or receipt["saved"] or not os.path.isfile(diagnostics_path):
        _publish_json(a.work, diagnostics, dict(receipt, check=report, problems=list(problems), coverage=coverage,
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
        identifier = str(ans.get("question_id") or ans.get("id") or "")
        verified = checked_answers.get(identifier)
        if verified:
            report.append({"answer": identifier, "status": verified["status"],
                           "evidence": [(e["match"], e.get("pid")) for e in verified["evidence"]]})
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
    for ed in edits:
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
            problems.append({"ref": ref, "problem": "no such clause; run np.py show <pid> to see refs"})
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
    query = " ".join(a.args).casefold().strip()
    captions, rows = [], []
    last_caption = {}
    for para, *_ in idx.paras:
        text = " ".join(para["text"].split())
        source = para["pid"].split(":", 1)[0]
        location = {"page": para["page"], "section": para.get("section"), "text": text[:320]}
        if re.match(r"^(?:table\s*|表\s*)[A-Z]?\d+(?!\d)", text, re.I):
            caption = {"pid": para["pid"], **location}
            last_caption[source] = caption
            if not query or query in text.casefold() or query == para["pid"].casefold():
                captions.append(caption)
        elif para["kind"] in ("body", "fragment") and re.search(r"\d", text):
            caption = last_caption.get(source)
            if caption and not 0 <= para["page"] - caption["page"] <= 1:
                caption = None
            cells = re.findall(r"(?<!\w)[−-]?\d+(?:[.,]\d+)?(?:%|\b)", text)
            if not (len(cells) >= 3 or (caption and len(cells) >= 2 and len(text.split()) <= 22)):
                continue
            if query and query not in text.casefold() and (not caption or query not in caption["text"].casefold()):
                continue
            rows.append({"ref": para["pid"] + "#row", **location,
                         **({"nearby_caption_pid": caption["pid"]} if caption else {})})
    return json.dumps({"captions": captions[:a.top], "row_candidates": rows[:a.top],
                       "more_rows": max(0, len(rows) - a.top),
                       "how": "Run np.py page SOURCE PAGE for the original layout, and np.py show PID "
                              "for the full extract before assigning values to columns."},
                      ensure_ascii=False, indent=1)


def _section_title(title):
    return re.sub(r"[\s:]+", " ", title.casefold()).strip()


ABSTRACT_LABEL = re.compile(r"^\s*(?:a\s*b\s*s\s*t\s*r\s*a\s*c\s*t\b|摘\s*要)\s*[:：]?", re.I)
ABSTRACT_END = re.compile(
    r"^\s*(?:(?:\d+\.\s*)?(?:introduction|keywords?|index terms)\b|关键词|引言|"
    r"the editors[’'] summary of this article\b)", re.I)


def _structured_abstract_ids(paragraphs):
    """Recover first-page body paragraphs under a standalone, spatially aligned abstract label."""
    label_x = {}
    matched = set()
    for para in paragraphs:
        box = para.get("bbox")
        if para["page"] != 1 or not box:
            continue
        pid = para["pid"]
        source = pid.split(":", 1)[0]
        text = para["text"].strip()
        if ABSTRACT_LABEL.fullmatch(text):
            label_x[source] = box[0]
            continue
        if source not in label_x or abs(box[0] - label_x[source]) > 12:
            continue
        if ABSTRACT_END.match(text):
            del label_x[source]
        elif para["kind"] == "body":
            matched.add(pid)
    return matched


def _matches_scope(para, requested):
    if not requested:
        return True
    section = _section_title(para.get("section") or "")
    text = para.get("text") or ""
    number = re.fullmatch(r"(?:section\s+)?(\d+(?:\.\d+)*)", requested)
    if number:
        return bool(re.match(r"^" + re.escape(number[1]) + r"(?:\.|\s|$)", section))
    if requested in section:
        return True
    if requested == "abstract":
        return bool(para["page"] == 1 and ABSTRACT_LABEL.match(text) and not ABSTRACT_LABEL.fullmatch(text))
    return _section_title(text[:220]).startswith(requested)


def _scope_coverage(blocks, index, claims):
    if not blocks:
        return []
    paragraphs = [para for para, *_ in index.paras]
    grounded = set()
    for claim in claims:
        if not isinstance(claim, dict) or claim.get("support_status") not in {"supported", "partially_supported"}:
            continue
        for evidence in claim.get("evidence") or []:
            if not isinstance(evidence, dict):
                continue
            if evidence.get("match") in {"exact", "fuzzy"} and evidence.get("page") is not None:
                grounded.update(evidence.get("pids") or [evidence.get("pid")])

    anchors = {}
    for i, paragraph in enumerate(paragraphs):
        for block in blocks:
            bounds = block["page_range"]
            title = _section_title(block["label"])
            if (block.get("run_in") and (not bounds or bounds[0] <= paragraph["page"] <= bounds[1])
                    and _section_title(paragraph["text"][:220]).startswith(title)):
                anchors.setdefault(i, title)
    abstract_ids = _structured_abstract_ids(paragraphs)
    coverage = []
    for block in blocks:
        title = _section_title(block["label"])
        bounds = block["page_range"]
        active = None
        found = []
        for i, paragraph in enumerate(paragraphs):
            if bounds and not bounds[0] <= paragraph["page"] <= bounds[1]:
                active = None
                continue
            scope = (index.source_ids[i], paragraph.get("section"))
            if i in anchors:
                active = scope if title == anchors[i] else None
            elif active != scope:
                active = None
            if paragraph["kind"] in {"heading", "reference", "fragment"}:
                continue
            if (active == scope or _matches_scope(paragraph, title)
                    or (title == "abstract" and paragraph["pid"] in abstract_ids)):
                found.append(paragraph["pid"])
        coverage.append({"label": block["label"], "page_range": bounds, "first_pid": found[0] if found else None,
                         "with_evidence": any(pid in grounded for pid in found)})
    return coverage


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


def _scope(a, index):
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
    abstract_ids = _structured_abstract_ids(paragraphs) if requested == "abstract" else set()
    sections = [
        para for para in paragraphs
        if para["kind"] not in ("reference", "heading")
        and (not pages or para["page"] in pages)
        and (_matches_scope(para, requested) or para["pid"] in abstract_ids)
    ]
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
    next_step = "Finalize to publish the checked result and exports."
    if a.cmd == "finalize":
        next_step = ("Finish with the saved result and exports." if result["run_status"] == "success" else
                     "Fix consequential gaps by item ID and finalize again, or keep the saved partial result.")
    diagnostics = a.cmd + "-details.json"
    contract = result.get("contract_check") or {}
    trig = result["exports"].get("trig_check")
    details = {"run_status": result["run_status"], "status_reason": result["status_reason"],
               "claims": rows, "answers": answers, "contract_check": contract, "trig_check": trig,
               "written_to": output, "finalize_seconds": round(elapsed, 1), "next": next_step}
    _publish_json(a.work, diagnostics, details, replace=True)
    if a.all:
        return dict(details, diagnostics=diagnostics)

    blockers = []
    for row in rows:
        errors = [issue[:-2] for issue in row["issues"] if issue.endswith(":e")]
        if errors:
            blockers.append({"claim_id": str(row["claim_id"])[:32], "fix": errors[:3]})
    missing = contract.get("unfilled_paths") or []
    invalid = contract.get("invalid_paths") or []
    receipt = {key: details[key] for key in ("run_status", "written_to", "finalize_seconds", "next")}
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
    ap.add_argument("--query", help="scope: rank matching paragraphs by these terms")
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
        print(json.dumps({"case_id": pack["case_id"], "task_md": pack["task_path"],
                          "sources": sources,
                          "contract_fields": [f["name"] for f in pack["contract_fields"]],
                          "problems": pack["problems"], "candidates": len(cands),
                          "next": "Read %s, gather evidence for the first required items, then immediately run "
                                  "np.py add or apply on the drafted batch."
                                  % os.path.join(a.work, "hints.md")},
                         ensure_ascii=False, indent=2))
        return 0
    if a.cmd in ("find", "show", "scope", "locate"):
        idx = _index(a.work)
        q = " ".join(a.args)
        if a.cmd == "scope":
            return _scope(a, idx)
        elif a.cmd == "find":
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
