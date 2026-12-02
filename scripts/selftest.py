#!/usr/bin/env python3
"""Self-test: builds small cases in a temp dir, runs prepare -> finalize, asserts the checks' verdicts.

No network and no PDF needed (a PDF case runs only if PyMuPDF is installed). Exit code 0 = all passed.
    python3 scripts/selftest.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nplib import finalize, prepare  # noqa: E402

PASSAGE = ("Treatment with compound X reduced tumour volume by 45% in mice (p < 0.01), whereas compound Y had no "
           "significant effect. These results suggest that X may act through inhibition of kinase Z. Previous "
           "studies have shown that kinase Z is overexpressed in breast cancer [12]. In addition, X did not change "
           "body weight over the 21-day treatment period.")

CLAIMS = [
    # (claim, expected support_status, expected issue code or None)
    ({"statement": "In mice, compound X reduced tumour volume by 45% (p < 0.01).", "subject": "compound X",
      "relation": "decreases", "object": "tumour volume", "claim_type": "quantitative_finding",
      "certainty": "asserted", "qualifiers": [{"type": "organism", "value": "mice"}],
      "evidence": [{"quote": "Treatment with compound X reduced tumour volume by 45% in mice (p < 0.01)",
                    "evidence_type": "direct_data"}]}, "supported", None),
    ({"statement": "Compound Y had no significant effect on tumour volume.", "subject": "compound Y",
      "relation": "not_associated_with", "object": "tumour volume", "claim_type": "negative_finding",
      "certainty": "negated",
      "evidence": [{"quote": "compound Y had no significant effect", "evidence_type": "direct_statement"}]},
     "supported", None),
    ({"statement": "Compound X reduced tumour volume by 54%.", "subject": "compound X", "relation": "decreases",
      "object": "tumour volume", "claim_type": "quantitative_finding", "certainty": "asserted",
      "evidence": [{"quote": "compound X reduced tumour volume by 45%", "evidence_type": "direct_data"}]},
     "not_supported", "Q06_NUMBER_MISMATCH"),
    ({"statement": "X acts through inhibition of kinase Z.", "subject": "X", "relation": "decreases",
      "object": "kinase Z", "claim_type": "hypothesis", "certainty": "asserted",
      "evidence": [{"quote": "These results suggest that X may act through inhibition of kinase Z",
                    "evidence_type": "direct_statement"}]}, "partially_supported", "Q07_HEDGE_LOST"),
    ({"statement": "Kinase Z is overexpressed in breast cancer.", "subject": "kinase Z", "relation": "has_property",
      "object": "overexpressed in breast cancer", "claim_type": "finding", "certainty": "asserted",
      "evidence": [{"quote": "kinase Z is overexpressed in breast cancer [12]", "evidence_type": "direct_statement"}]},
     "partially_supported", "Q13_CITE_THROUGH"),
    ({"statement": "X changed body weight over 21 days.", "subject": "X", "relation": "regulates",
      "object": "body weight", "claim_type": "finding", "certainty": "asserted",
      "evidence": [{"quote": "X did not change body weight over the 21-day treatment period",
                    "evidence_type": "direct_statement"}]}, "not_supported", "Q08_NEGATION_MISMATCH"),
    ({"statement": "X is toxic to the liver.", "subject": "X", "relation": "causes", "object": "liver toxicity",
      "claim_type": "finding", "certainty": "asserted",
      "evidence": [{"quote": "X caused severe liver toxicity in all animals", "evidence_type": "direct_statement"}]},
     "not_supported", "Q02_EVIDENCE_NOT_FOUND"),
    ({"statement": "Compound X reduced tumour volume in mice.", "subject": "compound X", "relation": "decreases",
      "object": "tumour volume", "claim_type": "finding", "certainty": "asserted",
      "evidence": [{"quote": "Treatment with compound X reduced tumor volume by 45 % in mice",
                    "evidence_type": "direct_statement"}]}, "supported", None),
]


def run_case(tmp):
    inp, work, out = (os.path.join(tmp, d) for d in ("input", "work", "output"))
    os.makedirs(inp)
    with open(os.path.join(inp, "case.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": "selftest-01", "paper": {"title": "Synthetic passage for self-test", "year": 2024,
                                                       "authors": ["Test Author"], "doi": "10.0000/selftest"},
                   "passage": PASSAGE,
                   "output_contract": {"case_id": "string", "assertions": {"type": "array", "items": [
                       "assertion", "subject", "predicate", "object", "evidence_text", "page"]},
                                       "provenance": "source metadata", "status": "run status"}}, f)
    prepare.run(inp, work, out)
    early = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    assert early["case_id"] == "selftest-01" and early["run_status"] == "partial", early
    with open(os.path.join(work, "draft.json"), "w", encoding="utf-8") as f:
        json.dump({"claims": [c for c, _, _ in CLAIMS],
                   "answers": [{"question": "Which dose was used?", "answer": None, "status": "not_reported"},
                               {"question": "Effect of X?", "answer": "reduced by 45%", "status": "supported",
                                "evidence": [{"quote": "this sentence is not in the paper"}]}]}, f)
    return finalize.run(work, out), out


def main():
    tmp = tempfile.mkdtemp(prefix="npself_")
    fails = []
    try:
        r, out = run_case(tmp)
        for (claim, want, code), got in zip(CLAIMS, r["claims"]):
            codes = [i["code"] for i in got["quality_issues"]]
            if got["support_status"] != want or (code and code not in codes):
                fails.append("%s: want %s/%s got %s/%s" % (got["claim_id"], want, code, got["support_status"], codes))
        a = {x["question"]: x["status"] for x in r["answers"]}
        if a.get("Which dose was used?") != "not_reported" or a.get("Effect of X?") != "cannot_determine":
            fails.append("answers: %s" % a)
        for f in ("result.json", "claims.json", "claims.jsonl", "nanopubs.trig", "nanopubs.jsonld", "claims.csv",
                  "report.md"):
            if not os.path.isfile(os.path.join(out, f)):
                fails.append("missing output " + f)
        for k in ("case_id", "assertions", "provenance", "status"):
            if r.get(k) in (None, []):
                fails.append("contract field %s empty" % k)
        if r["assertions"][0].get("evidence_text") is None:
            fails.append("contract item mapping lost evidence_text")
        tc = r["exports"]["trig_check"]
        if tc["problems"]:
            fails.append("trig: %s" % tc["problems"])
        json.loads(open(os.path.join(out, "nanopubs.jsonld"), encoding="utf-8").read())
        fz = r["claims"][7]["evidence"][0]
        if fz["match"] not in ("exact", "fuzzy") or "tumour" not in (fz["span"] or ""):
            fails.append("normalised/fuzzy match failed: %s" % fz)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    total = len(CLAIMS) + 4
    failed = len(fails)
    if report_path := os.environ.get("CONTINUITY_REPORT"):
        with open(report_path, "w", encoding="utf-8") as report:
            json.dump({"schema": "test-summary.v1", "total": total, "passed": total - failed,
                       "failed": failed, "errors": 0, "skipped": 0}, report)
    print(json.dumps({"tests": total, "failed": failed, "failures": fails}, ensure_ascii=False, indent=1))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
