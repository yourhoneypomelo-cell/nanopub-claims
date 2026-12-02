#!/usr/bin/env python3
"""Compare two result.json files for the same paper on verifiable evidence properties.

    python3 benchmark/compare_outputs.py --paper paper.pdf --a base/result.json --b skill/result.json [--names base,skill]

For every item that carries a quote, the quote is located in the paper with the Skill's own locator and
the stated page is compared with the page where the words actually are. Also counted: items, items with a
page, predicates from the controlled vocabulary, source metadata fields, and nanopublication exports next to
each result. Output: one JSON object per result plus a Markdown table. Standard library only.
"""
import argparse
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

from nplib import export, locate, source  # noqa: E402

QUOTE_KEYS = ("evidence_quote", "quote", "evidence_text", "evidence", "原文证据", "证据", "引文", "span")
PAGE_KEYS = ("page", "页码", "pages", "pdf_page")
PRED_KEYS = ("predicate", "relation", "关系")
SKIP = ("change_log", "uncertainties", "unresolved", "不确定项", "limitations", "exports")


def items_of(obj, out=None, depth=0, in_list=False):
    """Every list element (an item) whose content, nested objects included, has a quote-like field."""
    out = [] if out is None else out
    if depth > 6:
        return out
    if isinstance(obj, dict):
        if in_list and any(k in flat(obj) for k in QUOTE_KEYS):
            out.append(obj)
            return out
        for k, v in obj.items():
            if k not in SKIP:
                items_of(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            items_of(v, out, depth + 1, in_list=True)
    return out


def flat(d, prefix=""):
    o = {}
    for k, v in d.items():
        if isinstance(v, dict) and k not in ("qualifiers",):
            o.update(flat(v, prefix))
        else:
            o.setdefault(k, v)
    return o


def quotes(it):
    f = flat(it)
    qs = []
    for k in QUOTE_KEYS:
        v = f.get(k)
        if isinstance(v, str) and len(v.strip()) >= 6:
            qs.append(v)
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, str):
                    qs.append(x)
                elif isinstance(x, dict):
                    q = x.get("quote") or x.get("text") or x.get("引文") or x.get("原文")
                    if isinstance(q, str):
                        qs.append(q)
        if qs:
            break
    return qs


def page_of(it):
    f = flat(it)
    for k in PAGE_KEYS:
        v = f.get(k)
        if v is None:
            continue
        if isinstance(v, (int, float)):
            return int(v)
        m = re.search(r"PDF\s*第?\s*(\d+)", str(v)) or re.search(r"(\d+)", str(v))
        if m:
            return int(m.group(1))
    return None


def measure(result_path, loc, vocab):
    res = json.load(open(result_path, encoding="utf-8"))
    its = items_of(res)
    located = page_ok = with_page = in_vocab = with_pred = 0
    n_quotes = 0
    for it in its:
        qs = quotes(it)
        pg = page_of(it)
        with_page += pg is not None
        p = flat(it).get("predicate") or flat(it).get("relation") or flat(it).get("关系")
        if p:
            with_pred += 1
            in_vocab += str(p) in vocab
        if not qs:
            continue
        n_quotes += 1
        rec, _ = loc.locate(qs[0])
        if rec and rec["match"] != "fuzzy":
            located += 1
            if pg is not None and (rec["page"] == pg or pg in (rec.get("pages") or [])):
                page_ok += 1
    src = None
    for k in ("source", "provenance", "来源", "source_metadata", "sources"):
        if isinstance(res.get(k), (dict, list)):
            src = res[k][0] if isinstance(res[k], list) and res[k] else res[k]
            break
    meta = sum(1 for k in ("title", "authors", "year", "doi", "version", "题名", "作者", "年份", "DOI", "版本")
               if isinstance(src, dict) and src.get(k))
    d = os.path.dirname(result_path)
    trig = os.path.join(d, "nanopubs.trig")
    trig_ok = os.path.isfile(trig) and export.check_trig(open(trig, encoding="utf-8").read())[0]
    return {"items": len(its), "items_with_quote": n_quotes, "quotes_found_verbatim": located,
            "pages_correct": page_ok, "items_with_page": with_page, "items_with_predicate": with_pred,
            "predicates_in_vocabulary": in_vocab, "metadata_fields": meta,
            "nanopub_trig_parses": bool(trig_ok), "output_files": sorted(os.listdir(d)),
            "status": res.get("status") or res.get("run_status") or res.get("运行状态")}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--paper", required=True)
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--names", default="A,B")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        docs = source.build_sources([a.paper], tmp)
    loc = locate.Locator(docs)
    vocab = set(json.load(open(os.path.join(os.path.dirname(HERE), "resources", "vocab.json"),
                               encoding="utf-8"))["predicates"])
    names = a.names.split(",")
    out = {names[0]: measure(a.a, loc, vocab), names[1]: measure(a.b, loc, vocab)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    keys = ["items", "items_with_quote", "quotes_found_verbatim", "pages_correct", "items_with_predicate",
            "predicates_in_vocabulary", "metadata_fields", "nanopub_trig_parses", "status"]
    print("\n| Measure | %s | %s |\n|-|-|-|" % tuple(names))
    for k in keys:
        print("| %s | %s | %s |" % (k, out[names[0]][k], out[names[1]][k]))


if __name__ == "__main__":
    main()
