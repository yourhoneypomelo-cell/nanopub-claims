#!/usr/bin/env python3
"""nanopub-claims command line. Python 3.8+, stdlib only (PyMuPDF/pdfplumber/pypdf/pdftotext/tesseract used if present).

  python np.py prepare  [--input /input] [--work /app/work] [--output /app/output]
  python np.py find     "words to search"          # paragraphs ranked by term overlap
  python np.py show     S1:p3.2 [S1:p3.3 ...]      # full paragraph text
  python np.py locate   "exact words from paper"   # where a quote is (exact/fuzzy/not_found)
  python np.py check    [--draft /app/work/draft.json]   # dry run of finalize; prints issues per claim
  python np.py finalize [--draft /app/work/draft.json]   # writes result.json + exports into --output
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from nplib import align, finalize, prepare  # noqa: E402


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
    a.work = a.work or os.environ.get("NP_WORK")
    if not a.work or not os.path.isfile(os.path.join(a.work, "pack.json")) if a.work else True:
        found = _find_work()
        if found:
            a.work = found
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


def _add(a):
    """Save one batch (JSON object/list from a file or stdin) as the next draft_NN.json and check it at once."""
    from nplib import draftio
    src = a.args[0] if a.args else "-"
    raw = sys.stdin.read() if src == "-" else open(src, encoding="utf-8-sig").read()
    try:
        data = draftio._loose_json(raw)
    except Exception as e:
        print(json.dumps({"saved": False, "error": "batch is not valid JSON: %s" % e,
                          "hint": "send an object {\"claims\": [...]} or a list of claims"}))
        return 2
    os.makedirs(a.work, exist_ok=True)
    existing = draftio.load(a.work)[0]["claims"]
    used = {str(c.get("claim_id")) for c in existing if c.get("claim_id")}
    k = len(existing)
    for row in (data.get("claims", []) if isinstance(data, dict) else data):
        if isinstance(row, dict) and not row.get("claim_id") and "statement" in row:
            k += 1
            while "C%02d" % k in used:
                k += 1
            row["claim_id"] = "C%02d" % k
            used.add(row["claim_id"])
    n = len(draftio.parts(a.work)) + 1
    path = os.path.join(a.work, "draft_%02d.json" % n)
    while os.path.exists(path):
        n += 1
        path = os.path.join(a.work, "draft_%02d.json" % n)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    idx = _index(a.work)
    from nplib import finalize as fz, quality
    vocab = fz.load_vocab()
    rows = data.get("claims", []) if isinstance(data, dict) else [r for r in data if isinstance(r, dict)]
    answers = data.get("answers", []) if isinstance(data, dict) else []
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
    for ans in answers:
        ev = ans.get("evidence") or []
        ev = ev if isinstance(ev, list) else [ev]
        locs = []
        for e in ev:
            q = e.get("quote") if isinstance(e, dict) else e
            locs.append(idx.locate(q or "")["match"])
        report.append({"answer": ans.get("question_id") or ans.get("id"), "status": ans.get("status"),
                       "evidence": locs})
    total = len(fz.draftio.load(a.work)[0]["claims"])
    print(json.dumps({"saved": os.path.basename(path), "claims_in_batch": len(rows), "answers_in_batch": len(answers),
                      "claims_so_far": total, "check": report,
                      "next": "to fix a claim, add it again with the same claim_id (it replaces the old one); "
                              "to drop one, add {'remove': ['C05']}; then continue or run finalize"},
                     ensure_ascii=False, indent=1))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="nanopub-claims")
    ap.add_argument("cmd", choices=["prepare", "find", "show", "locate", "add", "check", "finalize", "verify"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--input")
    ap.add_argument("--work")
    ap.add_argument("--output")
    ap.add_argument("--draft")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--all", action="store_true", help="show: print every paragraph given")
    a = _defaults(ap.parse_args(argv))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if a.cmd == "prepare":
        pack, docs, cands = prepare.run(a.input, a.work, a.output)
        print(json.dumps({"case_id": pack["case_id"], "task_md": pack["task_path"],
                          "sources": [{"source_id": s["source_id"], "file": s["file"], "pages": s["page_count"],
                                       "paragraphs": s["paragraph_count"],
                                       "backend": s["extraction"].get("backend"), "ocr": s["extraction"].get("ocr"),
                                       "metadata": s["metadata"], "metadata_missing": s["metadata_missing"]}
                                      for s in pack["sources"]],
                          "contract_fields": [f["name"] for f in pack["contract_fields"]],
                          "problems": pack["problems"], "candidates": len(cands),
                          "read_next": [os.path.join(a.work, "paragraphs.md"), os.path.join(a.work, "candidates.md")]},
                         ensure_ascii=False, indent=2))
        return 0
    if a.cmd in ("find", "show", "locate"):
        idx = _index(a.work)
        q = " ".join(a.args)
        if a.cmd == "find":
            for p in idx.search(q, top=a.top):
                print("[%s] (%s) %s\n" % (p["pid"], p.get("section") or "-", p["text"][:700]))
        elif a.cmd == "show":
            from nplib import textnorm as tn
            pids = a.args[:1] if not a.all else a.args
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
                refs = []
                for i, s in enumerate(sents, 1):
                    cl = tn.clauses(s)
                    if len(cl) == 1:
                        refs.append("%d" % i)
                        print("  (%d) %s" % (i, s))
                    else:
                        print("  (%d)" % i)
                        for j, c in enumerate(cl):
                            refs.append("%d%s" % (i, chr(97 + j)))
                            print("     (%d%s) %s" % (i, chr(97 + j), c))
                print()
                print("  CLAIM STUBS for %s - each line is one claim to fill in; write them with `np.py add` using "
                      "these clause references (do not read more paragraphs first):" % pid)
                shown = 0
                for i, s in enumerate(sents, 1):
                    cl = tn.clauses(s)
                    if len(cl) == 1:
                        pieces = [(str(i), s)]
                    else:
                        pieces = [("%d%s" % (i, chr(97 + j)), c) for j, c in enumerate(cl)]
                    for ref, piece in pieces:
                        if tn.word_count(piece) < 5:
                            continue
                        w = tn.word_count(piece)
                        if w > 45:
                            print("  (%s) [LONG, %d words: split it into 2-3 claims] %s" % (ref, w, piece))
                            continue
                        print('  (%s) %s' % (ref, piece))
                        shown += 1
                print('  skeleton: {"claims": [{"statement": "<the sentence as a standalone claim>", "subject": '
                      '"<term>", "relation": "<from the list>", "object": "<term>", "claim_type": "finding", '
                      '"certainty": "asserted", "evidence": [{"clause": "%s#%s"}]}]}' % (pid, refs[0] if refs else "1"))
            if len(a.args) > 1 and not a.all:
                print("NEXT: write the claims of %s now with `np.py add` (at most 8 per call, one fact each, quote "
                      "the sentence words exactly). Then run `np.py show %s`." % (pids[0], " ".join(a.args[1:])))
            else:
                print("NEXT: write the claims of this paragraph now with `np.py add` (at most 8 per call).")
        else:
            print(json.dumps(idx.locate(q), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "add":
        return _add(a)
    if a.cmd == "verify":
        print(json.dumps(finalize.guard(a.work, a.output), ensure_ascii=False, indent=1))
        return 0
    if a.cmd in ("check", "finalize"):
        out = a.output if a.cmd == "finalize" else os.path.join(a.work, "check_preview")
        if a.cmd == "finalize":
            os.environ["NP_WORK_DIR_FOR_GUARD"] = a.work
        r = finalize.run(a.work, out, a.draft)
        rows = []
        for c in r["claims"]:
            rows.append({"claim_id": c["claim_id"], "support": c["support_status"], "conf": c["confidence"],
                         "evidence": [(e["match"], e.get("pid")) for e in c["evidence"]],
                         "issues": ["%s:%s" % (i["code"], i["severity"][0]) for i in c["quality_issues"]]})
        print(json.dumps({"run_status": r["run_status"], "status_reason": r["status_reason"], "claims": rows,
                          "answers": [(x["question_id"], x["status"]) for x in r["answers"]],
                          "trig_check": r["exports"].get("trig_check"),
                          "written_to": out,
                          "next": ("DONE. Do not edit files in the output folder: the checked result is "
                                   "guarded and a hand edit is reverted. To change content, use np.py add and "
                                   "finalize again." if a.cmd == "finalize" else "fix, then finalize")},
                         ensure_ascii=False, indent=1))
        return 0


if __name__ == "__main__":
    sys.exit(main())
