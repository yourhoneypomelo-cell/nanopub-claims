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
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from nplib import align, finalize, prepare  # noqa: E402


def _defaults(a):
    a.input = a.input or os.environ.get("NP_INPUT") or ("/input" if os.path.isdir("/input") else ".")
    a.work = a.work or os.environ.get("NP_WORK") or ("/app/work" if os.path.isdir("/app") else "./work")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="nanopub-claims")
    ap.add_argument("cmd", choices=["prepare", "find", "show", "locate", "check", "finalize"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--input")
    ap.add_argument("--work")
    ap.add_argument("--output")
    ap.add_argument("--draft")
    ap.add_argument("--top", type=int, default=6)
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
            for pid in a.args:
                p = idx.get(pid)
                print("[%s] page %s, section %s, kind %s\n%s\n" % (pid, p["page"], p["section"], p["kind"], p["text"])
                      if p else "[%s] not found" % pid)
        else:
            print(json.dumps(idx.locate(q), ensure_ascii=False, indent=2))
        return 0
    if a.cmd in ("check", "finalize"):
        out = a.output if a.cmd == "finalize" else os.path.join(a.work, "check_preview")
        r = finalize.run(a.work, out, a.draft)
        rows = []
        for c in r["claims"]:
            rows.append({"claim_id": c["claim_id"], "support": c["support_status"], "conf": c["confidence"],
                         "evidence": [(e["match"], e.get("pid")) for e in c["evidence"]],
                         "issues": ["%s:%s" % (i["code"], i["severity"][0]) for i in c["quality_issues"]]})
        print(json.dumps({"run_status": r["run_status"], "status_reason": r["status_reason"], "claims": rows,
                          "answers": [(x["question_id"], x["status"]) for x in r["answers"]],
                          "trig_check": r["exports"].get("trig_check"),
                          "written_to": out}, ensure_ascii=False, indent=1))
        return 0


if __name__ == "__main__":
    sys.exit(main())
