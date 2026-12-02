"""Deterministic quality checks for assertions, answers and verdicts.

Each issue has a stable code, a severity (error blocks READY, warn is advice) and a fix hint.
Rule definitions with examples: docs/RULES.md.
"""
import re

from . import textnorm as tn

HEDGE_WORDS = ["may", "might", "could", "suggest", "suggests", "suggested", "suggesting", "likely", "possibly",
               "possible", "potentially", "appear", "appears", "appeared", "seem", "seems", "presumably", "perhaps",
               "probably", "tentative", "speculate", "hypothesize", "hypothesise", "unclear", "not clear",
               "remains to be", "can be", "would",
               "可能", "或许", "也许", "推测", "提示", "似乎", "疑似", "有待"]
NEG_WORDS = ["not", "no", "never", "neither", "nor", "without", "none", "failed", "fail", "fails", "absence",
             "lack", "lacked", "lacks", "unable", "cannot", "unrelated", "insignificant", "nonsignificant",
             "non-significant", "did not", "does not", "do not", "no longer",
             "未", "不", "没有", "无", "并非", "缺乏", "不显著"]
PRONOUN_START = re.compile(r"^\s*(this|these|those|that|it|its|they|their|we|our|us|here|such|the (?:former|"
                           r"latter|authors?|study|paper|present study|current study)|这|该|此|其|我们|本研究|本文)\b",
                           re.I)
CITATION_MARK = re.compile(r"\[\d+(?:[,–-]\s*\d+)*\]|\(\s*[A-Z][A-Za-z-]+(?: et al\.?)?(?:,| and [A-Z][a-z]+,)?\s*"
                           r"(?:19|20)\d{2}[a-z]?\s*\)|\bet al\.,?\s*(?:19|20)\d{2}")
NUM_IN_TEXT = re.compile(r"(?<![A-Za-z])[-+−]?\d+(?:[.,]\d+)*\s*%?")
YEARISH = re.compile(r"^(19|20)\d{2}$")

EVIDENCE_TYPES = {"direct", "table", "figure", "calculation", "inference", "background", "method"}
EVIDENCE_ALIASES = {
    "direct_statement": "direct", "statement": "direct", "text": "direct", "explicit": "direct", "直接": "direct",
    "原文": "direct", "tabular": "table", "表格": "table", "figure_caption": "figure", "caption": "figure", "图": "figure",
    "computed": "calculation", "derived": "calculation", "calculated": "calculation", "计算": "calculation",
    "indirect": "inference", "inferred": "inference", "interpretation": "inference", "推断": "inference",
    "间接": "inference", "citation": "background", "prior_work": "background", "cited": "background",
    "literature": "background", "背景": "background", "methods": "method", "方法": "method",
}
KINDS = {"finding", "method", "background", "interpretation", "comparison", "limitation", "recommendation",
         "definition", "hypothesis"}


def norm_evidence_type(v):
    s = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not s:
        return "direct"
    if s in EVIDENCE_TYPES:
        return s
    return EVIDENCE_ALIASES.get(s, next((t for t in EVIDENCE_TYPES if t in s), "direct"))


def numbers(s):
    """Significant numbers written in the text (years and list markers kept; '1.80' == '1.8')."""
    out = []
    for m in NUM_IN_TEXT.finditer(tn.clean(s or "")):
        tok = m.group(0).replace(" ", "").replace("−", "-").lstrip("+")
        core = tok.rstrip("%").lstrip("-")
        if not re.search(r"\d", core):
            continue
        out.append(tok)
    return out


def canon(tok):
    t = tok.replace("−", "-").replace(" ", "")
    pct = t.endswith("%")
    t = t.rstrip("%").lstrip("+")
    neg = t.startswith("-")
    t = t.lstrip("-")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = t.replace(",", ".")
    if "." in t:
        t = t.rstrip("0").rstrip(".") or "0"
    t = t.lstrip("0") or "0"
    if t.startswith("."):
        t = "0" + t
    return ("-" if neg else "") + t, pct


def missing_numbers(text, evidence_text):
    """Numbers in the assertion that its evidence does not contain (same digits after normalising
    trailing zeros, thousands separators and decimal commas)."""
    have = {canon(t)[0].lstrip("-") for t in numbers(evidence_text)}
    have_raw = tn.compact(evidence_text)
    miss = []
    for tok in numbers(text):
        c = canon(tok)[0].lstrip("-")
        if c in have:
            continue
        # ordinal/list numbers and single digits written as words are not checked
        if len(c) == 1 and not re.search(r"[.%]", tok):
            continue
        if tn.compact(tok) and tn.compact(tok) in have_raw and len(tn.compact(tok)) >= 3:
            continue
        miss.append(tok)
    return miss


def _has(words, s):
    return tn.has_any(s, words)


def check_assertion(a, ev_records, scope_pages=None):
    """Issues for one assertion. ``a`` is the normalized assertion; ``ev_records`` located evidence."""
    issues = []
    text = a.get("text") or ""
    etype = a.get("evidence_type")

    def add(code, sev, msg):
        issues.append({"code": code, "severity": sev, "message": msg})

    if not text.strip():
        add("E_NO_TEXT", "error", "assertion text is empty")
        return issues
    if not a.get("_requests"):
        add("E_NO_EVIDENCE", "error", "no quote given; add \"quote\" with the exact source words")
    for miss in a.get("_not_found") or []:
        hint = ""
        if miss.get("closest"):
            c = miss["closest"]
            hint = " Closest (%.0f%%) at %s: \"%s\"" % (100 * miss.get("similarity", 0), c["pid"].split(":")[-1],
                                                       c["quote"][:160])
        add("E_QUOTE_NOT_FOUND", "error", "quote not found in the source: \"%s\".%s Copy the words exactly from "
                                          "paper.md." % (miss["quote"][:120], hint))
    ev_text = " ".join(e["quote"] for e in ev_records)
    if ev_records:
        miss = missing_numbers(text, ev_text)
        if miss and etype not in ("calculation",):
            add("E_NUMBER_NOT_IN_EVIDENCE", "error",
                "number(s) %s are not in the quoted evidence; quote the passage that states them, or set "
                "\"evidence_type\":\"calculation\" with a \"note\" showing the computation" % ", ".join(miss[:5]))
        ev_hedge = _has(HEDGE_WORDS, ev_text)
        tx_hedge = _has(HEDGE_WORDS, text)
        if ev_hedge and not tx_hedge and a.get("certainty") not in ("hedged", "speculative"):
            add("W_HEDGE_DROPPED", "warn", "evidence is hedged (%s) but the assertion is not; keep the hedge or set "
                                           "\"certainty\":\"hedged\"" % ", ".join(ev_hedge[:3]))
        ev_neg = _has(NEG_WORDS, ev_text)
        tx_neg = _has(NEG_WORDS, text)
        if tx_neg and not ev_neg:
            add("W_NEGATION_MISMATCH", "warn", "assertion is negative (%s) but the evidence has no negation"
                % ", ".join(tx_neg[:3]))
        if CITATION_MARK.search(ev_text) and etype not in ("background",) and a.get("kind") not in (
                "background", "comparison"):
            add("W_CITED_WORK", "warn", "evidence cites other work (%s); if the finding is not this paper's own, "
                                        "set \"kind\":\"background\" and name the cited source"
                % CITATION_MARK.search(ev_text).group(0)[:40])
        for e in ev_records:
            if e["match"] == "fuzzy":
                add("W_QUOTE_REPAIRED", "warn", "quote matched approximately (%.0f%%) and was replaced by the "
                                                "source text at %s" % (100 * e["similarity"], e["pid"].split(":")[-1]))
            if e.get("ambiguous_matches", 0) > 1 and len(tn.compact(e["quote"])) < 25:
                add("W_AMBIGUOUS_QUOTE", "warn", "short quote occurs %d times; quote a longer span or give \"at\""
                    % e["ambiguous_matches"])
            words = tn.word_count(e["quote"])
            if words > 70 or (tn.is_cjk(e["quote"]) and len(e["quote"]) > 160):
                add("W_LONG_EVIDENCE", "warn", "evidence at %s is long (%d words); quote the smallest span that "
                                               "supports the assertion" % (e["pid"].split(":")[-1], words))
            if scope_pages and e["page"] not in scope_pages and etype not in ("background", "method"):
                add("W_OUT_OF_SCOPE", "warn", "evidence on PDF page %d is outside the requested pages %s"
                    % (e["page"], ",".join(map(str, sorted(scope_pages)))))
    if PRONOUN_START.match(text):
        add("W_NOT_SELF_CONTAINED", "warn", "assertion starts with \"%s\"; name the subject so it stands alone"
            % PRONOUN_START.match(text).group(1))
    nums = [n for n in numbers(text) if not YEARISH.match(n)]
    if (len(re.findall(r";|；", text)) >= 1 and len(nums) >= 2) or len(nums) >= 7 or tn.word_count(text) > 60:
        add("W_COMPOUND", "warn", "assertion may combine several findings; split it unless the values only make "
                                  "sense together")
    subj = a.get("subject") or ""
    if not subj.strip():
        add("W_NO_SUBJECT", "warn", "subject is empty")
    elif tn.compact(subj) and tn.compact(subj) not in tn.compact(text) and not _overlap(subj, text):
        add("W_SUBJECT_NOT_IN_TEXT", "warn", "subject \"%s\" does not appear in the assertion text" % subj[:60])
    if not (a.get("object") or "").strip():
        add("W_NO_OBJECT", "warn", "object is empty")
    if a.get("_predicate_unmapped"):
        add("W_PREDICATE_FREE", "warn", "predicate \"%s\" is not in the vocabulary; mapped to \"%s\""
            % (a.get("relation_text"), a.get("predicate")))
    return issues


def _overlap(a, b):
    ta, tb = set(tn.tokens(a)), set(tn.tokens(b))
    return bool(ta) and len(ta & tb) >= max(1, len(ta) // 2)


def check_answer(r, ev_records, kind="answer"):
    issues = []

    def add(code, sev, msg):
        issues.append({"code": code, "severity": sev, "message": msg})

    status = r.get("status")
    text = r.get("answer") or ""
    for miss in r.get("_not_found") or []:
        hint = ""
        if miss.get("closest"):
            c = miss["closest"]
            hint = " Closest (%.0f%%) at %s: \"%s\"" % (100 * miss.get("similarity", 0), c["pid"].split(":")[-1],
                                                       c["quote"][:160])
        add("E_QUOTE_NOT_FOUND", "error", "quote not found: \"%s\".%s" % (miss["quote"][:120], hint))
    resolved_without_quote = status in ("not_reported", "cannot_determine")
    if not ev_records and not resolved_without_quote:
        add("E_NO_EVIDENCE", "error", "no located evidence; quote the passage, or set status not_reported / "
                                      "cannot_determine with a reason")
    if kind == "answer" and not text.strip() and status not in ("not_reported", "cannot_determine"):
        add("E_NO_ANSWER", "error", "answer text is empty")
    if ev_records and kind == "answer" and status in ("answered", "partially_answered"):
        miss = missing_numbers(text, " ".join(e["quote"] for e in ev_records))
        if miss and not r.get("note"):
            add("E_NUMBER_NOT_IN_EVIDENCE", "error", "answer value(s) %s are not in the quoted evidence; quote "
                                                     "where each value is stated (one quote per value is fine)"
                % ", ".join(miss[:5]))
    if ev_records and kind == "verdict" and r.get("corrected") and not r.get("note"):
        miss = missing_numbers(str(r.get("corrected")), " ".join(e["quote"] for e in ev_records))
        if miss:
            add("E_NUMBER_NOT_IN_EVIDENCE", "error", "corrected statement value(s) %s are not in the quoted "
                                                     "evidence; quote where each value is stated"
                % ", ".join(miss[:5]))
    if kind == "verdict" and status == "contradicted" and not (r.get("corrected") or r.get("explanation")):
        add("W_NO_EXPLANATION", "warn", "a contradicted verdict needs an explanation stating what the source says")
    for e in ev_records:
        if e["match"] == "fuzzy":
            add("W_QUOTE_REPAIRED", "warn", "quote matched approximately (%.0f%%) and was replaced by the source "
                                            "text" % (100 * e["similarity"]))
        if e.get("ambiguous_matches", 0) > 1 and len(tn.compact(e["quote"])) < 12:
            add("W_AMBIGUOUS_QUOTE", "warn", "very short quote occurs %d times; quote the full clause"
                % e["ambiguous_matches"])
    return issues


def confidence(item, ev_records, issues):
    """Score in [0, 1] and a readable basis. Evidence quality, not model self-report."""
    errors = [i for i in issues if i["severity"] == "error"]
    warns = [i for i in issues if i["severity"] == "warn"]
    if errors or not ev_records:
        basis = "no located supporting quote" if not ev_records else "blocked: " + errors[0]["code"]
        return 0.2 if ev_records else 0.0, basis
    best = max(ev_records, key=lambda e: e["similarity"])
    score = 0.55
    parts = []
    if best["match"] in ("exact", "normalized", "elided"):
        score += 0.2
        parts.append("verbatim quote located on PDF p.%d%s" % (best["page"], " (%s)" % best["section"]
                                                               if best.get("section") else ""))
    else:
        score += 0.1
        parts.append("quote matched approximately (%.0f%%) on PDF p.%d" % (100 * best["similarity"], best["page"]))
    et = item.get("evidence_type") or "direct"
    if et in ("direct", "table"):
        score += 0.15
        parts.append("directly stated" if et == "direct" else "stated in a table row")
    elif et in ("figure", "calculation"):
        score += 0.05
        parts.append("read from a figure" if et == "figure" else "computed from stated values")
    elif et == "inference":
        parts.append("inferred, not stated verbatim")
    elif et == "background":
        parts.append("attributed to cited work")
    nums = numbers(item.get("text") or item.get("answer") or "")
    if nums:
        score += 0.05
        parts.append("all %d number(s) present in the quote" % len(nums))
    if item.get("certainty") in ("hedged", "speculative"):
        score -= 0.15
        parts.append("source is hedged")
    if warns:
        score -= 0.04 * min(3, len(warns))
        parts.append("warnings: " + ", ".join(sorted({w["code"] for w in warns})))
    return round(max(0.05, min(0.98, score)), 2), "; ".join(parts)
