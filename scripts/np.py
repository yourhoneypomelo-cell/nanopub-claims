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
import re
import json
import os
import sys
import time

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
    k = max([int(re.sub("[^0-9]", "", str(c.get("claim_id"))) or 0) for c in existing] + [0]) + 1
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


def _stdin_payload(args):
    """A weak model may forget the `-` after `add` and write the JSON into a pipe (`add <<EOF ...`), where it
    would be silently ignored. If no file argument is given and stdin carries the JSON, use it."""
    if args:
        return args[0]
    try:
        buf = sys.stdin.read()
    except Exception:
        return "-"
    return buf if buf.strip() else "-"


def _guarded_work(a):
    """Editing pack.json / doc_*.json breaks every later quote check. Report it and restore the file."""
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
        elif open(cur, "rb").read() != open(snap, "rb").read():
            shutil.copyfile(snap, cur)
            fixed.append(name)
    return fixed


def _stub_lines(pid, index, vocab):
    from nplib import textnorm as tn
    p = index.get(pid)
    if not p:
        return []
    rows = []
    for i, s in enumerate(tn.sentences(p["text"]), 1):
        cl = tn.clauses(s)
        pieces = [(str(i), s)] if len(cl) == 1 else [("%d%s" % (i, chr(97 + j)), c) for j, c in enumerate(cl)]
        for ref, piece in pieces:
            if tn.word_count(piece) < 5:
                continue
            rows.append((ref, piece))
    return rows


def _apply(a, edits):
    """Deterministic claim writer for a lazy model: each edit cites a clause and gives only the parts that
    need judgement. statement defaults to the cited words; relation/claim_type are guessed from them."""
    from nplib import draftio, textnorm as tn, finalize as fz
    vocab = fz.load_vocab()
    fixed = _guarded_work(a)
    idx = _index(a.work)
    os.makedirs(a.work, exist_ok=True)
    existing = draftio.load(a.work)[0]["claims"]
    used = {str(c.get("claim_id")) for c in existing if c.get("claim_id")}
    k = max([int(re.sub("[^0-9]", "", str(c.get("claim_id"))) or 0) for c in existing] + [0]) + 1
    made, problems = [], []
    for ed in edits:
        if not isinstance(ed, dict):
            continue
        ref = str(ed.get("from") or ed.get("clause") or ed.get("ref") or "")
        pid, _, part = ref.partition("#")
        p = idx.get(pid.strip())
        text = tn.clause_ref_text(p["text"], part) if p and part else None
        if not text and p and ed.get("table_ref") or (not text and p and part == "row"):
            text = tn.collapse(p["text"])
        if not text and p and not part:
            text = tn.collapse(p["text"])
        if not text:
            problems.append({"ref": ref, "problem": "no such clause; run np.py show <pid> to see refs"})
            continue
        stmt = tn.collapse(ed.get("statement") or text).strip(" ,;")
        stmt = re.sub(r"^(the|this|these|our|we)\s+(study|paper|analysis|results?)\s+(show|shows|showed|found|found that|"
                      r"indicate[s]?|suggest[s]?|demonstrate[s]?|report[s]?)\s+(that\s+)?", "", stmt, flags=re.I)
        stmt = stmt[:1].upper() + stmt[1:]
        if stmt and not stmt.endswith((".", "%", "。")) and not re.search(r"\d$", stmt):
            stmt += "."
        subj = ed.get("subject") or (tn.sentences(text)[0][:60] if text else "")
        rel = ed.get("relation") or ""
        if not rel:
            probe = map_relation_text_(text, vocab)
            if not probe:
                probe = "not_associated_with" if tn.has_any(text, tn.NEGATIONS) else "has_property"
            rel = probe
        obj = ed.get("object") or ""
        if not obj:
            obj = ""
        ct = ed.get("claim_type") or ("recommends" if rel == "recommends" else
                                      "quantitative_finding" if tn.numbers(text) else "finding")
        row = {"statement": stmt, "subject": subj, "relation": rel, "object": obj or "(as stated in the paper)",
               "claim_type": ct, "certainty": ed.get("certainty") or ("hedged" if tn.has_any(text, tn.HEDGES)
                                                                     else "asserted"),
               "qualifiers": ed.get("qualifiers") or [], "evidence": [{"table_ref": ref} if ref.endswith("#row") else {"clause": ref}]}
        if obj == "(as stated in the paper)":
            row["object"] = re.sub(r"^(the|a|an)\s+", "", (tn.sentences(text)[0][:40] if text else "stated"))
        while "C%02d" % k in used:
            k += 1
        row["claim_id"] = "C%02d" % k
        used.add(row["claim_id"])
        k += 1
        made.append(row)
    if not made:
        print(json.dumps({"saved": False, "problems": problems, "guard_restored": fixed}, ensure_ascii=False, indent=1))
        return 2
    n = len(draftio.parts(a.work)) + 1
    path = os.path.join(a.work, "draft_%02d.json" % n)
    while os.path.exists(path):
        n += 1
        path = os.path.join(a.work, "draft_%02d.json" % n)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"claims": made}, f, ensure_ascii=False, indent=1)
    vocab_ok = vocab
    rep = []
    for raw_c in made:
        c = fz.normalise_claim(raw_c, 1, vocab_ok)
        fz.bind_evidence(c, idx, vocab_ok)
        from nplib import quality
        c["quality_issues"] = quality.check_claim(c, vocab_ok, idx.text_fn())
        rep.append({"claim_id": c["claim_id"], "support": quality.support_status(c),
                    "evidence": [(e["match"], e.get("pid")) for e in c["evidence"]],
                    "fix": [i["code"] for i in c["quality_issues"] if i["severity"] == "error"]})
    print(json.dumps({"saved": os.path.basename(path), "claims_added": len(made), "check": rep, "problems": problems,
                      "guard_restored": fixed,
                      "next": "call apply again for the next paragraph, then np.py tables, then np.py finalize"},
                     ensure_ascii=False, indent=1))
    return 0


def _tables(a):
    """List table rows as text with a clause-style reference, so numbers that only live in a table can be
    claimed without hand-building a quote."""
    idx = _index(a.work)
    import json as _j
    out = []
    for p in idx.paras:
        para = p[0]
        t = para["text"]
        if para["kind"] in ("body", "fragment") and len(__import__("re").findall(r"\d", t)) >= 6 and \
                __import__("re").search(r"(\b\d+(?:\.\d+)?\s+){3,}", t):
            prev = idx.paras[[q[0]["pid"] for q in idx.paras].index(para["pid"]) - 1][0] if idx.paras else None
            ctx = prev["text"] if prev and len(prev["text"]) > 20 and prev["kind"] in ("caption", "body") else None
            out.append({"ref": "%s#row" % para["pid"], "page": para["page"], "text": tn_compact_display(t),
                        **({"header_or_caption": tn_compact_display(ctx)} if ctx else {})})
    return _j.dumps({"tables": out[:40], "how": "add a claim with \"evidence\": [{\"table_ref\": \"S1:p4.3#row\"}] "
                                              "for one of these rows"}, ensure_ascii=False, indent=1)


def tn_compact_display(t):
    return " ".join(t.split())[:300]


def map_relation_text_(text, vocab):
    from nplib import quality
    return quality.map_relation_text(text, vocab) if hasattr(quality, "map_relation_text") else None


TIME_LIMIT = 600         # seconds after prepare: time is the real budget, not the number of reads
READ_SOFT = 18           # after this many reads, every `show` also says: start writing with apply
READ_HARD = 35           # only a pathological number of reads is refused


def _budget(work, reset=False, bump=False):
    """Persisted clock and read counter for the run.

    Time is what the platform limits, so time is what this refuses on. Counting every script call proved
    harmful (a run was blocked after 171 s with 26 reads and no claim saved): reads are free until late,
    then nudged, and only a runaway number is refused."""
    b = {"start": None, "calls": 0, "writes": 0}
    path = os.path.join(work, "budget.json") if work else None
    if path and os.path.isfile(path) and not reset:
        try:
            b = json.load(open(path, encoding="utf-8"))
        except Exception:
            pass
    if reset or not b.get("start"):
        b = {"start": time.time(), "calls": 0, "writes": 0}
    if bump:
        b["calls"] = int(b.get("calls", 0)) + 1
    if path:
        try:
            os.makedirs(work, exist_ok=True)
            json.dump(b, open(path, "w", encoding="utf-8"))
        except Exception:
            pass
    used, elapsed = b.get("calls", 0), time.time() - (b.get("start") or time.time())
    if elapsed > TIME_LIMIT:
        b["stop"] = ("BUDGET: %d s used. Stop reading now and run `np.py finalize`; a saved result with the "
                     "claims you have beats a run that is cut off." % int(elapsed))
    elif used > READ_HARD:
        b["stop"] = ("BUDGET: %d reads. A claim set is better than more reading: run `np.py finalize` now, "
                     "or `np.py apply` first if you have claims from what you already read." % used)
    elif used > READ_SOFT and not b.get("writes"):
        b["stop"] = ("BUDGET NOTE: %d reads and no claim written yet. Write the claims of the paragraphs you "
                     "already have with `np.py apply`, then read further if time allows." % used)
    elif b.get("writes"):
        b.pop("stop", None)     # a note from before the first write is stale once claims exist
    return b


def main(argv=None):
    ap = argparse.ArgumentParser(description="nanopub-claims")
    ap.add_argument("cmd", choices=["prepare", "find", "show", "locate", "add", "apply", "tables", "check", "finalize",
                                    "verify"])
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

    # mechanical budget: the run has 900 s and a limited number of model requests, so reading is cut off
    # by the script itself rather than by a rule the model may ignore
    if a.cmd != "prepare":
        b = _budget(a.work, bump=a.cmd not in ("finalize", "verify", "check"))
        if a.cmd in ("apply", "add"):
            b["writes"] = int(b.get("writes", 0)) + 1
            try:
                json.dump(b, open(os.path.join(a.work, "budget.json"), "w", encoding="utf-8"))
            except Exception:
                pass
        if b.get("stop") and a.cmd in ("find", "show", "tables", "locate"):
            print(b["stop"])
            return 0

    if a.cmd == "prepare":
        _budget(a.work, reset=True)
        pack, docs, cands = prepare.run(a.input, a.work, a.output)
        print(json.dumps({"case_id": pack["case_id"], "task_md": pack["task_path"],
                          "sources": [{"source_id": s["source_id"], "file": s["file"], "pages": s["page_count"],
                                       "paragraphs": s["paragraph_count"],
                                       "backend": s["extraction"].get("backend"), "ocr": s["extraction"].get("ocr"),
                                       "metadata": s["metadata"], "metadata_missing": s["metadata_missing"]}
                                      for s in pack["sources"]],
                          "contract_fields": [f["name"] for f in pack["contract_fields"]],
                          "problems": pack["problems"], "candidates": len(cands),
                          "next": "read %s (it has the metadata, contract, items and steps); do not read task.md "
                                  "or case.json" % os.path.join(a.work, "hints.md")},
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
    if a.cmd == "apply":
        raw = sys.stdin.read() if (not a.args or a.args[0] == "-") else open(a.args[0], encoding="utf-8-sig").read()
        try:
            data = json.loads(raw)
        except Exception as e:
            print(json.dumps({"saved": False, "error": "not valid JSON: %s" % str(e)[:150]}))
            return 2
        edits = data.get("claims") if isinstance(data, dict) else data
        return _apply(a, edits or [])
    if a.cmd == "tables":
        print(_tables(a))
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
            t0 = time.time()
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
                          "finalize_seconds": round(time.time() - t0, 1),
                          "next": ("DONE. Do not edit files in the output folder: the checked result is "
                                   "guarded and a hand edit is reverted. To change content, use np.py add and "
                                   "finalize again." if a.cmd == "finalize" else "fix, then finalize")},
                         ensure_ascii=False, indent=1))
        return 0


if __name__ == "__main__":
    sys.exit(main())
