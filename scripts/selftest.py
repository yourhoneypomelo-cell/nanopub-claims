#!/usr/bin/env python3
"""Offline self-test: runs prepare and build on the synthetic example and on variants that must fail.

    python3 scripts/selftest.py        -> JSON summary, exit 0 when "failed" is 0
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import np as cli  # noqa: E402
from nplib import contract, draft, export  # noqa: E402

EX = os.path.join(ROOT, "examples", "minimal")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})


def run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli.main(argv)
    return buf.getvalue()


def case_dir(tmp, name, case, files):
    d = os.path.join(tmp, name, "input")
    os.makedirs(d)
    with open(os.path.join(d, "case.json"), "w", encoding="utf-8") as f:
        json.dump(case, f, ensure_ascii=False)
    for n, text in files.items():
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            f.write(text)
    return d


def write_draft(work, name, obj):
    with open(os.path.join(work, name), "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    tmp = tempfile.mkdtemp(prefix="npself")
    try:
        # 1. the shipped example end to end
        work, out = os.path.join(tmp, "ex", "work"), os.path.join(tmp, "ex", "out")
        brief = run(["prepare", "--input", os.path.join(EX, "input"), "--work", work, "--output", out])
        check("prepare detects title, authors and DOI",
              "Effects of a Shade Canopy" in brief and "Ana Ribeiro" in brief and "10.9999/jsa.2024.0045" in brief,
              brief[:300])
        check("prepare writes an initial result", os.path.isfile(os.path.join(out, "result.json")))
        shutil.copy(os.path.join(EX, "draft-01.json"), work)
        receipt = run(["build", "--work", work, "--output", out])
        res = load(os.path.join(out, "result.json"))
        bj = load(os.path.join(work, "build.json"))
        check("example builds to READY", "READY" in receipt and res["status"] == "success", receipt[:400])
        check("all 9 example assertions verified",
              sum(1 for a in bj["assertions"] if a["check_status"] != "failed") == 9)
        check("contract schema has no violations", not bj["contract_report"].get("violations"),
              bj["contract_report"].get("violations"))
        np0 = res["nanopublications"][0]
        check("nested contract fields filled",
              np0["assertion"]["text"] and np0["provenance"]["evidence_quote"] and np0["provenance"]["page"] == 1
              and np0["pubinfo"]["confidence"] > 0.5, np0)
        check("context number attached automatically",
              any(e.get("role") == "context" for a in bj["assertions"] for e in a["evidence"]))
        trig = open(os.path.join(out, "nanopubs.trig"), encoding="utf-8").read()
        ok, detail = export.check_trig(trig)
        check("TriG parses", ok, detail)
        check("one nanopublication per checked assertion", trig.count("a np:Nanopublication") == 9)

        # 2. failures that must be caught
        write_draft(work, "draft-02.json", """```json
{"assertions": [
  {"id": "A4", "text": "Mean volumetric soil moisture at 10 cm depth was 23.9% in shaded plots.",
   "subject": "shaded plots", "predicate": "has_value", "object": "23.9%",
   "quote": "Mean volumetric soil moisture at 10 cm was 21.9% in shaded plots"},
  {"id": "A10", "text": "Shade canopies cooled the leaves of the vines.", "subject": "shade canopy",
   "predicate": "decreases", "object": "leaf temperature", "quote": "the canopy made the leaves much cooler"},
  {"id": "A11", "text": "Shaded plots retained more soil moisture than open plots at 10 cm depth.",
   "subject": "shaded plots", "predicate": "exceeds", "object": "open plots",
   "quote": "Shaded plots retained ... than open plots at 10 cm depth"},
]}
```""")
        receipt = run(["build", "--work", work, "--output", out])
        bj = load(os.path.join(work, "build.json"))
        by = {a["id"]: a for a in bj["assertions"]}
        codes = lambda i: {x["code"] for x in by[i]["issues"]}  # noqa: E731
        check("fenced JSON with trailing comma is repaired", "repaired" in receipt or "removed code fence" in receipt,
              receipt[:300])
        check("wrong number is blocked", "E_NUMBER_NOT_IN_EVIDENCE" in codes("A4"), codes("A4"))
        check("paraphrased quote is blocked", "E_QUOTE_NOT_FOUND" in codes("A10"), codes("A10"))
        check("elided quote is located", by["A11"]["check_status"] != "failed" and by["A11"]["evidence"], codes("A11"))
        check("blocked items are not exported and status is partial",
              load(os.path.join(out, "result.json"))["status"] == "partial")

        # 3. Chinese QA contract without an answers field, with a not-reported item
        zh = case_dir(tmp, "zh", {
            "case_id": "EX-zh-qa", "material": {"file": "paper.txt"},
            "output_contract": {"case_id": "字符串", "断言列表": "每条断言含原文证据与页码", "来源": "论文题名、作者、年份、DOI",
                                "运行状态": "success/partial/cannot_determine", "不确定项": "未报告或无法判断的内容"},
            "questions": [{"id": "Q1", "question": "共调查了多少名学生？"}, {"id": "Q2", "question": "平均睡眠时长是多少？"}]},
            {"paper.txt": "大学生压力研究\n张三，李四\n心理学报 2024, 10(2), 1-9. doi:10.9999/xlxb.2024.001\n\n摘要\n"
                          "本研究共调查了 428 名大学生。压力与睡眠质量显著相关（r = 0.41）。\n"})
        work, out = os.path.join(tmp, "zh", "work"), os.path.join(tmp, "zh", "out")
        run(["prepare", "--input", zh, "--work", work, "--output", out])
        write_draft(work, "draft-01.json", {"answers": [
            {"id": "Q1", "answer": "428 名大学生", "assertion": "本研究共调查了 428 名大学生。", "quote": "本研究共调查了 428 名大学生"},
            {"id": "Q2", "answer": "论文未报告", "status": "not_reported", "note": "全文仅报告睡眠质量，无时长"}]})
        receipt = run(["build", "--work", work, "--output", out])
        res = load(os.path.join(out, "result.json"))
        check("Chinese contract keys filled", set(res) >= {"case_id", "断言列表", "来源", "运行状态", "不确定项"}, list(res))
        check("answers become assertions with Chinese item keys",
              res["断言列表"] and res["断言列表"][0].get("原文证据") and res["断言列表"][0].get("页码") == 1,
              res.get("断言列表"))
        check("not reported item is success with an uncertainty entry",
              res["运行状态"] == "success" and any(u.get("对象") == "Q2" for u in res["不确定项"]), res["不确定项"])

        # 4. exception handling: no material, empty material, a contract field the draft must supply
        nom = case_dir(tmp, "nomat", {"case_id": "EX-none", "material": {"file": "missing.pdf"},
                                      "output_contract": ["case_id", "claims", "sources", "run_status"]}, {})
        work, out = os.path.join(tmp, "nomat", "work"), os.path.join(tmp, "nomat", "out")
        brief = run(["prepare", "--input", nom, "--work", work, "--output", out])
        res = load(os.path.join(out, "result.json"))
        check("missing material is reported, status cannot_determine",
              "NO MATERIAL" in brief and res.get("run_status") == "cannot_determine", (brief[:200], res.get("run_status")))
        emp = case_dir(tmp, "empty", {"case_id": "EX-empty", "material": {"file": "paper.txt"},
                                      "output_contract": {"case_id": "string", "assertions": "list",
                                                          "experiment_count": "number of experiments", "status": "s"}},
                       {"paper.txt": "Results\nThree experiments were run. All three replicated the effect.\n"})
        work, out = os.path.join(tmp, "empty", "work"), os.path.join(tmp, "empty", "out")
        run(["prepare", "--input", emp, "--work", work, "--output", out])
        write_draft(work, "draft-01.json", {"assertions": [
            {"id": "A1", "text": "Three experiments were run.", "subject": "study", "predicate": "has_value",
             "object": "three experiments", "quote": "Three experiments were run"}]})
        receipt = run(["build", "--work", work, "--output", out])
        check("unknown contract field is reported as unfilled", "unfilled: experiment_count" in receipt, receipt[:500])
        write_draft(work, "draft-02.json", {"fields": {"experiment_count": 3}})
        run(["build", "--work", work, "--output", out])
        check("fields override fills it", load(os.path.join(out, "result.json")).get("experiment_count") == 3)
        write_draft(work, "draft-03.json", "{not json at all")
        receipt = run(["build", "--work", work, "--output", out])
        check("unreadable draft is reported and earlier drafts are kept",
              "DRAFT NOT READ draft-03.json" in receipt and "1 assertions" in receipt, receipt[:300])

        # 5. metadata/unresolved-only draft note suppression, table discovery, and contradicted verdict export
        tbl = case_dir(tmp, "tbl", {
            "case_id": "EX-tbl", "material": {"file": "paper.txt"},
            "scope": "Results",
            "assertions_to_check": [{"id": "C1", "text": "The effect size was 0.50."}]},
            {"paper.txt": "Results\nTable 4 Summary of outcomes.\nThe effect size was 0.32 in group A.\n"})
        work, out = os.path.join(tmp, "tbl", "work"), os.path.join(tmp, "tbl", "out")
        brief = run(["prepare", "--input", tbl, "--work", work, "--output", out])
        check("prepare surfaces tables in scope", "tables in scope" in brief and "Table 4 (p.1)" in brief, brief[:400])
        write_draft(work, "draft-01.json", {"verdicts": [
            {"id": "C1", "verdict": "contradicted", "explanation": "The paper reports 0.32, not 0.50.",
             "quote": "The effect size was 0.32 in group A."}]})
        write_draft(work, "draft-02.json", {"unresolved": ["Minor caption detail omitted"]})
        receipt = run(["build", "--work", work, "--output", out])
        check("unresolved-only draft emits no missing-rows warning",
              "no assertions/answers/verdicts found" not in receipt, receipt[:400])
        trig = open(os.path.join(out, "nanopubs.trig"), encoding="utf-8").read()
        check("contradicted verdict with explanation exports to TriG",
              "a np:Nanopublication" in trig and "0.32" in trig, trig[:300])
        write_draft(work, "draft-03.json", {"verdicts": [
            {"id": "C1", "verdict": "contradicted", "explanation": "The paper reports 0.32, not 0.50.",
             "corrected": "The effect size was 0.99 in group A.",
             "quote": "The effect size was 0.32 in group A."}]})
        receipt = run(["build", "--work", work, "--output", out])
        check("contradicted corrected numeric mismatch is caught",
              "E_NUMBER_NOT_IN_EVIDENCE" in receipt, receipt[:400])

        # 6. contract parsing helpers
        f, schema, _ = contract.parse_contract(["case_id", "claims", "sources", "run_status"])
        roles = {n: contract.role_of(n) for n, _ in f}
        check("list contract roles", roles == {"case_id": "case_id", "claims": "assertions", "sources": "source",
                                               "run_status": "status"}, roles)
        check("lenient JSON lines", len(draft.loads_lenient('{"id":"A1"}\n{"id":"A2"}')[0]) == 2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r["ok"]]
    print(json.dumps({"passed": len(RESULTS) - len(failed), "failed": len(failed),
                      "failures": failed}, ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
