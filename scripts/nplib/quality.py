"""Reproducible quality rules for claims. Each rule has a code, a severity and a plain test.

Severity: ``error`` makes the claim not count as supported; ``warn`` is reported for review.
All tests are deterministic string/structure tests, so two runs on the same draft give the same verdicts.
"""
import re
from decimal import Decimal, InvalidOperation

from . import textnorm as tn

RULES = {
    "Q01_NO_EVIDENCE": ("error", "claim has no evidence item"),
    "Q02_EVIDENCE_NOT_FOUND": ("error", "no evidence quote was found in the source text (exact or fuzzy)"),
    "Q03_COMPOUND_CLAIM": ("warn", "statement looks like several claims joined (and/while/whereas/; or 2+ main verbs)"),
    "Q04_TOO_BROAD": ("warn", "statement is long (>45 words) or copies a whole paragraph; split it"),
    "Q05_LOW_OVERLAP": ("warn", "few content words of the statement appear in its evidence"),
    "Q06_NUMBER_MISMATCH": ("error", "a number in the statement does not occur in any located evidence"),
    "Q25_NUMBER_NOT_IN_QUOTE": ("warn", "a number of the statement is in the paragraph but not in the quoted "
                                       "span: quote the clause that carries it"),
    "Q26_MIXED_CLAUSE_EVIDENCE": ("error", "contrasting clauses assign the claimed direction or value to a "
                                          "different subject; cite the clause that supports this subject"),
    "Q07_HEDGE_LOST": ("warn", "evidence is hedged (may/suggest/...) but the claim says it is certain"),
    "Q08_NEGATION_MISMATCH": ("error", "evidence is negated but the claim is not (or the reverse)"),
    "Q09_SUBJECT_NOT_IN_EVIDENCE": ("warn", "subject term does not appear in evidence or its paragraph"),
    "Q10_OBJECT_NOT_IN_EVIDENCE": ("warn", "object term does not appear in evidence or its paragraph"),
    "Q11_RELATION_UNKNOWN": ("error", "relation is not in the controlled vocabulary"),
    "Q12_RELATION_CUE_CONFLICT": ("warn", "relation contradicts the direction words in the evidence (increase vs decrease)"),
    "Q13_CITE_THROUGH": ("warn", "evidence cites other work; claim should be typed background, evidence citation"),
    "Q14_EVIDENCE_IN_REFERENCES": ("error", "evidence comes from the reference list"),
    "Q15_EVIDENCE_TOO_LONG": ("warn", "evidence span is longer than needed (>80 words); give the minimal span"),
    "Q16_DUPLICATE": ("warn", "near-duplicate of another claim"),
    "Q17_MISSING_FIELD": ("error", "required claim field is empty"),
    "Q18_INFERENCE_WITHOUT_NOTE": ("warn", "indirect_inference evidence without inference_note"),
    "Q19_SOURCE_INCOMPLETE": ("warn", "source metadata lacks title, authors, year or an identifier"),
    "Q20_CONTRADICTED": ("error", "an evidence item is marked as contradicting the claim"),
    "Q22_EVIDENCE_NOT_MINIMAL": ("info", "evidence span also carries another result; a shorter span would be minimal"),
    "Q21_OWN_RESULT_TYPED_BACKGROUND": ("warn", "compares this paper's own result with cited work; typed comparison, "
                                                "not background (corrected automatically)"),
    "Q23_NOT_SELF_CONTAINED": ("warn", "statement depends on context (we/our/this/these/it/such, or an acronym "
                                       "not spelled out); rewrite so it is understood without the paper"),
    "Q28_UNDER_BUDGET": ("warn", "the scope holds more conclusions than the claims written so far; check that "
                                 "every conclusion of the scope has at least one claim"),
    "Q24_SELF_REFERENCE": ("warn", "statement is framed as reporting ('the study shows', 'results indicate'); "
                                   "state the finding itself and keep the hedge in certainty"),
}

# Decontextualisation (Choi et al., TACL 2021) and AIDA "Independent" (Kuhn et al., ESWC 2013):
# a claim must be understood without the surrounding text.
CONTEXT_WORDS = re.compile(r"^(this|these|those|such|it|they|its|their|the latter|the former|here|there)\b|"
                           r"\b(we|our|us)\b|\b(this|these) (decline|effect|result|finding|study|work|method|"
                           r"model|approach|increase|decrease|trend|pattern|observation|value|difference)\b", re.I)
# AIDA "Absolute" and SciClaims "no self-reference": the claim is the finding, not a report about it
SELF_REF = re.compile(r"^(the|this|our)\s+(study|paper|analysis|work|authors?|results?|data|findings?)\s+"
                      r"(show|shows|showed|indicate|indicates|demonstrate|demonstrates|suggest|suggests|reveal|"
                      r"reveals|found|find|finds|report|reports|document|documents)\b|^(it is|it was) (shown|found)",
                      re.I)
ACRONYM = re.compile(r"\b([A-Z]{2,6}s?)\b")
COMMON_ACRONYMS = {"DNA", "RNA", "USA", "UK", "EU", "PCR", "CI", "SD", "SE", "GPU", "CPU", "BLEU", "ROUGE", "HIV",
                   "COVID", "WHO", "NASA", "ICU", "BMI", "MRI", "CT", "UV", "IR", "NMR", "AI", "ML", "OR", "HR",
                   "RR", "GDP", "CO2", "PM", "API", "URL", "PDF", "ID", "IQ", "LLM", "NLP"}

REQUIRED = ["statement", "subject", "relation", "object", "claim_type", "certainty"]
COMPOUND_RE = re.compile(r"\b(whereas|while|but also|as well as|respectively|in addition|moreover)\b|;|，并且|同时|而且",
                         re.I)
CITE_RE = re.compile(r"\[\d+(?:[-–,]\s*\d+)*\]|\([A-Z][A-Za-z\-]+( et al\.?)?,? (19|20)\d{2}[a-z]?\)|"
                     r"\b(previous(ly)? (studies|work|reported)|has been (shown|reported)|were reported)\b")
NO_ASSOC = ["regardless", "irrespective", "independent of", "independently of", "unaffected", "unrelated",
            "no difference", "did not differ", "not differ", "similar across", "与…无关",
            "不受"]
CRITICAL = {"Q02_EVIDENCE_NOT_FOUND", "Q06_NUMBER_MISMATCH", "Q08_NEGATION_MISMATCH", "Q14_EVIDENCE_IN_REFERENCES",
            "Q11_RELATION_UNKNOWN", "Q01_NO_EVIDENCE", "Q26_MIXED_CLAUSE_EVIDENCE"}
UP = ("increase", "increased", "higher", "elevat", "upregulat", "enhanc", "rise", "raised", "gain", "more")
DOWN = ("decrease", "decreased", "decline", "lower", "reduc", "downregulat", "loss", "drop", "fewer", "less")


TABLE_ROW_RE = re.compile(r"(?:\b\d+(?:[.,]\d+)?[KkMm%]?\s+){4,}")
MASS_SCALES = {
    "kilograms": 3, "kilogram": 3, "kgs": 3, "kg": 3,
    "grams": 0, "gram": 0, "g": 0,
    "milligrams": -3, "milligram": -3, "mg": -3,
    "micrograms": -6, "microgram": -6, "μg": -6, "ug": -6,
    "nanograms": -9, "nanogram": -9, "ng": -9,
    "picograms": -12, "picogram": -12, "pg": -12,
}
NUMBER_RE = re.compile(
    r"((?:(?<![a-z0-9])[+-]\s*)?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|(?<!\d)\.\d+)"
    r"(?:e[+-]?\d+)?)(?:\s*(?:×|\bx\b|\*)\s*10\s*\^\s*([+-]?\d+))?"
    r"(?:\s*([%‰]|percentage\s+points?\b|percent\b|per\s+cent\b))?", re.I
)
UNIT_RE = re.compile(r"\s*(" + "|".join(MASS_SCALES) + r"|[μu]?[mM]L|[mdc]?L|mm|cm|km|m|[μu]m|nm|"
                     r"kPa|MPa|Pa|kHz|MHz|Hz|ms|s|hours?|minutes?|seconds?)\b"
                     r"(?:\s*(?:/|·|\*)\s*(?:kg|g|mg|[μu]g|ng|mL|L|m|cm|mm|s)\b)?")


def numeric_tokens(text):
    """Map each signed quantity to a comparable value and its input spelling."""
    values = {}
    normalized = tn.clean(text)
    for match in NUMBER_RE.finditer(normalized):
        number, exponent, unit = match.groups()
        unit = (unit or "").lower()
        if unit.startswith("percentage"):
            unit = "percentage point"
        elif unit.startswith("per"):
            unit = "%"
        unit_match = UNIT_RE.match(normalized, match.end()) if not unit else None
        if unit_match:
            unit = re.sub(r"\s+", "", unit_match.group())
        try:
            number = re.sub(r"[\s,]", "", number)
            value = Decimal(number + "e" + exponent if exponent else number)
        except InvalidOperation:
            continue
        if unit in MASS_SCALES:
            sign, digits, exp = value.as_tuple()
            value = Decimal((sign, digits, exp + MASS_SCALES[unit]))
            unit = "g"
        values.setdefault((value, unit), normalized[match.start():unit_match.end() if unit_match else match.end()])
    return values


def missing_quantities(requested, evidence):
    """Compare values against their quotes, allowing a bare value when the answer omits its unit."""
    absent = []
    for quantity, spelling in requested.items():
        value, unit = quantity
        if quantity in evidence:
            continue
        if not unit and any(e_value == value and e_unit not in ("%", "‰", "percentage point")
                            for e_value, e_unit in evidence):
            continue
        if unit not in ("%", "‰", "percentage point") and (value, "") in evidence:
            continue
        absent.append(spelling)
    return absent


def _contains_term(term, texts):
    if not term:
        return True
    tc = tn.compact(term)
    if not tc:
        return True
    hay = tn.compact(" ".join(texts))
    if tc in hay:
        return True
    toks = [t for t in tn.tokens(term) if len(t) > 2]
    if not toks:
        return True
    have = set(tn.tokens(" ".join(texts)))
    stems = {t[:5] for t in have}
    hit = sum(1 for t in toks if t in have or t[:5] in stems)
    return hit / len(toks) >= 0.5


def _dir(words):
    low = " ".join(words).lower()
    up = any(w in low for w in UP)
    down = any(w in low for w in DOWN)
    return "up" if up and not down else "down" if down and not up else None


CONTRAST_CLAUSE = re.compile(r"\s*[,;，；]\s*(?:whereas\b|while\b|but\b|而|但)\s*", re.I)
EXPLICIT_DIRECTION = re.compile(
    r"(?P<up>\b(?:increase[sd]?|raise[sd]?|rose|risen)\b|增加|升高|上升|提高)"
    r"|(?P<down>\b(?:decrease[sd]?|reduce[sd]?|lower(?:ed|s)?|fell|decline[sd]?)\b|降低|减少|下降)", re.I
)
REFERENTIAL_SUBJECT = re.compile(
    r"^(?:it|they|this|these|that|those)\b|\b(?:same|former|latter)\b|^(?:该|此|其|同一|前者|后者)", re.I
)
EXPLICIT_HEDGE = re.compile(r"\b(?:may|might|could)\s+(?=[a-z])|\b(?:possibly|potentially)\b|可能|或许|也许", re.I)
QUALIFIED_WORDING = [*tn.HEDGES, "can", "consistent with", "不能排除", "不排除"]
ADDITIVE_NOT = re.compile(
    r"\bnot(?=\s+only\s+[^.!?;。！？；\s][^.!?;。！？；]*?\bbut\s+also\s+[^.!?;。！？；\s])", re.I
)
RANGE_WITH_OUTCOME = re.compile(
    r"(?P<trend>[^;]+?),\s*(?:rising|falling|ranging|varying|increasing|decreasing)\s+from\s+"
    r"(?P<start>[^,;]+?)\s+to\s+(?P<end>[^,;]+),\s*(?P<outcome>[^;]+)", re.I
)
RANGE_TREND = re.compile(r"\b(?:ranges?|ranged|varies|varied|changes?|changed|fluctuates?|fluctuated)\b", re.I)
OUTCOME_VERB = re.compile(
    r"\b(?:(?P<reach>reach(?:es|ed|ing)?)|(?P<achieve>achiev(?:e[sd]?|ing))"
    r"|(?P<attain>attain(?:s|ed|ing)?)|(?P<meet>meet(?:s|ing)?|met)"
    r"|(?P<exceed>exceed(?:s|ed|ing)?)|(?P<cross>cross(?:es|ed|ing)?))\s+", re.I
)
SUBJECT_QUALIFIER = re.compile(r"\b(?:between|in|of|among|within|from|for|under)\s+", re.I)
TREND_COMPARATOR = re.compile(r"(?:between|in|of|among|within)\s+", re.I)
SUBJECT_SINGULAR = {"differences": "difference", "levels": "level", "rates": "rate",
                    "responses": "response", "scores": "score", "values": "value"}
COPULA = re.compile(r"\b(?:is|are|was|were)\s+", re.I)
UNRELATED_CLAUSE = re.compile(r"([^,;:.!?]+?)\s+(?:is|are|was|were)\s+unrelated to\s+([^,;:.!?]+)", re.I)
DURATION_OF = re.compile(r"\bduration of ([a-z][a-z-]*)(?=\s+(?:and|or)\s|$)", re.I)
ASSOCIATION_OR_CONDITION = re.compile(
    r"\b(?:associat\w*|correlat\w*|related|unrelated|only|except|unless|adjust\w*)\b", re.I)


def _has_negation(text):
    return bool(tn.has_any(text, tn.NEGATIONS) or tn.has_any(text, NO_ASSOC))


def _subject_parts(text):
    text = re.sub(r"^(?:the|a|an)\s+", "", tn.collapse(text), flags=re.I)
    qualifier = SUBJECT_QUALIFIER.search(text)
    boundary = qualifier.start() if qualifier else len(text)
    head = text[:boundary].strip()
    # Allow normal sentence casing and a common head noun's singular/plural form.
    # Keep the rest of the phrase, including scientific labels, literal.
    if head[:1].isupper() and head[1:2].islower():
        head = head[0].lower() + head[1:]
    prefix, space, noun = head.rpartition(" ")
    return prefix + space + SUBJECT_SINGULAR.get(noun, noun), text[boundary:]


def _same_bound_subject(trend, movement, statement):
    head, qualifier = _subject_parts(trend[:movement.start()])
    predicate_tail = trend[movement.end():].strip()
    if TREND_COMPARATOR.match(predicate_tail):
        if qualifier:
            return False
        qualifier = predicate_tail
    return bool(head) and (head, qualifier) == _subject_parts(statement)


def _unrelated_subject(text):
    return _subject_parts(DURATION_OF.sub(r"\1 duration", text))


def _unrelated_scope(text, *, citation=False):
    text = tn.collapse(text).rstrip(".")
    if citation and text.lower().startswith("although "):
        text, _, remainder = text[len("although "):].partition(",")
        if ASSOCIATION_OR_CONDITION.search(remainder):
            return None
    match = UNRELATED_CLAUSE.fullmatch(text)
    if match:
        subject, outcome = match.groups()
        return _unrelated_subject(subject), outcome


def _direct_unrelated_claim(claim, statement, evidence):
    """Recognize a no-association predicate bound to the same subject and outcome."""
    if claim.get("relation") != "other" or len(evidence) != 1 or evidence[0].get("match") != "exact":
        return False
    cited = evidence[0]
    scope = _unrelated_scope(statement)
    return bool(scope and scope == (_unrelated_subject(claim.get("subject") or ""), claim.get("object"))
                and scope == _unrelated_scope(cited.get("span"), citation=True)
                and scope == _unrelated_scope(cited.get("sentence"), citation=True))


def _negation_belongs_to_range(evidence, span, statement):
    """Keep a negated endpoint separate from a stated outcome or bound positive endpoint."""
    span = tn.collapse(span)
    sentence = tn.collapse(evidence.get("sentence"))
    if evidence.get("match") != "exact" or span.rstrip(".") != sentence.rstrip("."):
        return False
    match = RANGE_WITH_OUTCOME.fullmatch(span)
    if not match or len(tn.sentences(span)) != 1:
        return False
    trend, start, end, outcome = match.group("trend", "start", "end", "outcome")
    if not _has_negation(f"{start} to {end}") or _has_negation(trend) or _has_negation(outcome):
        return False
    movement = EXPLICIT_DIRECTION.search(trend) or RANGE_TREND.search(trend)
    if not movement:
        return False
    result = OUTCOME_VERB.match(outcome)
    asserted = OUTCOME_VERB.search(statement)
    if (result and asserted and result.lastgroup == asserted.lastgroup
            and _same_bound_subject(trend, movement, statement[:asserted.start()])
            and outcome[result.end():].rstrip(".").casefold() == statement[asserted.end():].rstrip(".").casefold()):
        return True

    # Both endpoints must name the same measured quantity as the trend subject.
    copula = COPULA.search(statement)
    if not copula or not _same_bound_subject(trend, movement, statement[:copula.start()]) or _has_negation(end):
        return False
    head, _ = _subject_parts(trend[:movement.start()])
    measurement = head.rsplit(" ", 1)[-1]
    first = re.match(r"(?:virtually\s+|almost\s+)?no\s+(\w+)\s+", start, re.I)
    qualifier = SUBJECT_QUALIFIER.search(end)
    article = re.match(r"(?:a|an)\s+", end, re.I)
    if (not first or not qualifier or not article or first[1] != measurement
            or _has_negation(start[first.end():])):
        return False
    level, _, endpoint_measurement = end[article.end():qualifier.start()].strip().rpartition(" ")
    scoped_level = f"{level} {end[qualifier.start():]}"
    return bool(level and endpoint_measurement == measurement
                and scoped_level == statement[copula.end():].rstrip("."))


def _quantitative_clause_conflict(claim, located, paras, quantities):
    """Keep an explicit directional quantity attached to its named subject within a contrast."""
    subject = tn.collapse(claim.get("subject"))
    expected = {"increases": "up", "decreases": "down"}.get(claim.get("relation"))
    if not subject or not quantities or not expected:
        return False
    if tn.is_cjk(subject):
        subject_re = re.compile(re.escape(tn.compact(subject)))
    else:
        subject_re = re.compile(r"(?<!\w)" + re.escape(subject) + r"(?!\w)", re.I)

    mismatch = False
    for evidence, paragraph in zip(located, paras):
        span = evidence.get("span") or ""
        if evidence.get("match") != "exact" or missing_quantities(quantities, numeric_tokens(span)):
            continue
        compact_span = tn.compact(span)
        context = evidence.get("sentence") or paragraph or span
        for sentence in tn.sentences(context):
            if not compact_span or compact_span not in tn.compact(sentence):
                continue
            named_outcomes = []
            for part in CONTRAST_CLAUSE.split(sentence):
                direction = EXPLICIT_DIRECTION.search(part)
                if not direction or tn.has_any(part, tn.NEGATIONS):
                    continue
                prefix = re.split(r"[,，]", part[:direction.start()])[-1].strip()
                if not prefix or REFERENTIAL_SUBJECT.search(prefix):
                    continue
                subject_context = tn.compact(prefix) if tn.is_cjk(subject) else tn.collapse(prefix)
                own = bool(subject_re.search(subject_context))
                compact_part = tn.compact(part)
                quoted = compact_span in compact_part or compact_part in compact_span
                right_outcome = direction.lastgroup == expected and not missing_quantities(
                    quantities, numeric_tokens(part[direction.end():])
                )
                named_outcomes.append((own, quoted, right_outcome))

            if any(own and quoted and right_outcome for own, quoted, right_outcome in named_outcomes):
                return False
            other_has_value = any(not own and quoted and right_outcome
                                  for own, quoted, right_outcome in named_outcomes)
            named_subject_differs = any(own and not right_outcome for own, _, right_outcome in named_outcomes)
            mismatch |= other_has_value and named_subject_differs
    return mismatch


def _mixed_clause_conflict(claim, spans, quantities):
    """Detect a direction swap when opposing clauses and the named subject are explicit."""
    relation = claim.get("relation")
    expected = {"increases": "up", "decreases": "down"}.get(relation)
    subject = tn.compact(claim.get("subject"))
    if not expected or len(subject) < 5:
        return False
    clauses = [(part, tn.compact(part), _dir([part])) for span in spans for part in CONTRAST_CLAUSE.split(span)]
    if any(subject in compact and (direction == expected or direction is None)
           for _, compact, direction in clauses):
        return False
    for span in spans:
        parts = CONTRAST_CLAUSE.split(span)
        if len(parts) < 2:
            continue
        has_subject_conflict = any(subject in tn.compact(part) and _dir([part]) not in (None, expected)
                                   for part in parts)
        has_other_outcome = any(subject not in tn.compact(part) and _dir([part]) == expected and
                                not missing_quantities(quantities, numeric_tokens(part)) for part in parts)
        if has_subject_conflict and has_other_outcome:
            return True
    return False


def check_claim(c, vocab, para_text_of):
    issues = []

    def add(code, detail=None):
        sev, msg = RULES[code]
        issues.append({"code": code, "severity": sev, "message": msg, "detail": detail})

    for f in REQUIRED:
        if not str(c.get(f) or "").strip():
            add("Q17_MISSING_FIELD", f)
    rel = c.get("relation")
    if rel and rel not in vocab["relation_types"]:
        add("Q11_RELATION_UNKNOWN", rel)
    ev = c.get("evidence") or []
    if not ev:
        add("Q01_NO_EVIDENCE")
    located = [e for e in ev if e.get("match") in ("exact", "fuzzy")]
    if ev and not located:
        add("Q02_EVIDENCE_NOT_FOUND", [e.get("quote", "")[:80] for e in ev])
    st = c.get("statement") or ""
    wc = tn.word_count(st)
    if wc > 45:
        add("Q04_TOO_BROAD", "%d words" % wc)
    verbs = re.findall(r"\b(is|are|was|were|increase[sd]?|decrease[sd]?|reduce[sd]?|cause[sd]?|show(s|ed)?|"
                       r"lead[s]?|outperform(s|ed)?|correlate[sd]?|bind[s]?|require[sd]?)\b", st, re.I)
    if COMPOUND_RE.search(st) or len(verbs) >= 3:
        add("Q03_COMPOUND_CLAIM")
    if re.match(r"^(he|she|it|they|them|this|these|those|such)\b", (c.get("subject") or "").strip(), re.I):
        add("Q23_NOT_SELF_CONTAINED", "subject is a pronoun: %r" % c.get("subject"))
    m = CONTEXT_WORDS.search(st)
    if m and c.get("claim_type") not in ("method",):
        add("Q23_NOT_SELF_CONTAINED", m.group(0))
    else:
        defined = set(ACRONYM.findall(" ".join([c.get("subject") or "", c.get("object") or ""])))
        for ac in ACRONYM.findall(st):
            base = ac.rstrip("s")
            if base not in COMMON_ACRONYMS and ac not in defined and not re.search(
                    r"\(%s\)|%s \(" % (re.escape(ac), re.escape(ac)), st):
                add("Q23_NOT_SELF_CONTAINED", "acronym %s not spelled out" % ac)
                break
    if SELF_REF.search(st):
        add("Q24_SELF_REFERENCE", SELF_REF.search(st).group(0))
    spans = [e.get("span") or "" for e in located]
    paras = [para_text_of(e.get("pid")) or "" for e in located]
    for e in located:
        if e.get("kind") == "reference":
            add("Q14_EVIDENCE_IN_REFERENCES", e.get("pid"))
        if tn.word_count(e.get("span") or "") > 80:
            add("Q15_EVIDENCE_TOO_LONG", e.get("pid"))
        if e.get("evidence_type") == "indirect_inference" and not (e.get("inference_note") or "").strip():
            add("Q18_INFERENCE_WITHOUT_NOTE", e.get("pid"))
        if e.get("stance") == "contradicts":
            add("Q20_CONTRADICTED", e.get("pid"))
    if located:
        st_t = set(t for t in tn.tokens(st) if len(t) > 2)
        ev_t = set(tn.tokens(" ".join(spans + [e.get("sentence") or "" for e in located])))
        ev_stems = {t[:5] for t in ev_t}
        if st_t:
            ov = sum(1 for t in st_t if t in ev_t or t[:5] in ev_stems) / len(st_t)
            if ov < 0.4:
                add("Q05_LOW_OVERLAP", round(ov, 2))
        nums = numeric_tokens(st)
        span_nums = numeric_tokens(" ".join(spans))
        span_pct = {k: v for k, v in span_nums.items() if k[1] == "%"}
        claim_pct = {k for k in nums if k[1] == "%"}
        extra = [display for value, display in span_pct.items() if value not in claim_pct]
        if claim_pct and extra and len(span_pct) >= 2 and c.get("claim_type") != "comparison" and c.get(
                "relation") not in ("exceeds", "outperforms", "comparable_to", "differs_from"):
            add("Q22_EVIDENCE_NOT_MINIMAL", "evidence also states %s, which this claim does not use" % ", ".join(extra))
        para_nums = numeric_tokens(" ".join(paras))
        miss = missing_quantities(nums, {**para_nums, **span_nums})
        if miss:
            add("Q06_NUMBER_MISMATCH", miss)
        else:
            # the number exists somewhere in the paragraph but not in the quoted span: the quote itself
            # does not support the claim, which is what a reviewer checks first
            outside = missing_quantities(nums, span_nums)
            if outside:
                add("Q25_NUMBER_NOT_IN_QUOTE", outside)
        if _mixed_clause_conflict(c, spans, nums) or _quantitative_clause_conflict(c, located, paras, nums):
            add("Q26_MIXED_CLAUSE_EVIDENCE")
        ev_hedge = tn.has_any(" ".join(spans), tn.HEDGES)
        explicit_hedge_omitted = (ev_hedge and not tn.has_any(st, QUALIFIED_WORDING)
                                  and all(e["match"] == "exact" and EXPLICIT_HEDGE.search(tn.clean(span))
                                          for e, span in zip(located, spans)))
        if ev_hedge and (c.get("certainty") == "asserted" or explicit_hedge_omitted):
            add("Q07_HEDGE_LOST", ev_hedge)
        # A complete "not only X but also Y" construction asserts X and Y. Require the pair
        # in one quoted span and preserve any other negation tokens inside either operand.
        polarity_spans = [ADDITIVE_NOT.sub("", span) for span in spans]
        neg_claim = c.get("certainty") == "negated" or c.get("relation") == "not_associated_with" or bool(
            tn.has_any(ADDITIVE_NOT.sub("", st), tn.NEGATIONS))
        neg_ev = _has_negation(" ".join(polarity_spans))
        if neg_ev and not neg_claim:
            neg_claim = _direct_unrelated_claim(c, st, located)
            if not neg_claim:
                neg_ev = _has_negation(" ".join(polarity for e, span, polarity in zip(located, spans, polarity_spans)
                                               if not _negation_belongs_to_range(e, span, st)))
        if neg_ev != neg_claim and c.get("claim_type") != "limitation":
            add("Q08_NEGATION_MISMATCH", {"evidence_negated": neg_ev, "claim_negated": neg_claim})
        ctx = spans + paras
        # table rows carry no subject words: also read the table caption and neighbouring rows
        context_of = getattr(para_text_of, "context", None)
        if context_of:
            for e in located:
                if TABLE_ROW_RE.search(e.get("span") or "") or (e.get("kind") == "caption"):
                    ctx += context_of(e.get("pid"))
        if not _contains_term(c.get("subject"), ctx):
            add("Q09_SUBJECT_NOT_IN_EVIDENCE", c.get("subject"))
        if not _contains_term(c.get("object"), ctx):
            add("Q10_OBJECT_NOT_IN_EVIDENCE", c.get("object"))
        d = _dir(spans)
        if (rel == "increases" and d == "down") or (rel == "decreases" and d == "up"):
            add("Q12_RELATION_CUE_CONFLICT", {"relation": rel, "evidence_direction": d})
        if any(CITE_RE.search(s) for s in spans) and c.get("claim_type") not in ("background", "comparison"):
            add("Q13_CITE_THROUGH")
        if own_result_vs_citation(c):
            add("Q21_OWN_RESULT_TYPED_BACKGROUND", c.get("relation"))
    return issues


def dedupe(claims):
    """Flag near duplicates (same subject/relation/object or >0.85 token Jaccard on statements)."""
    seen = []
    for c in claims:
        key = (tn.compact(c.get("subject")), c.get("relation"), tn.compact(c.get("object")))
        toks = set(tn.tokens(c.get("statement")))
        for other_id, okey, otoks in seen:
            jac = len(toks & otoks) / max(1, len(toks | otoks))
            if (key == okey and key[0] and tn.compact(c.get("qualifiers_text", "")) == "") or jac > 0.85:
                c.setdefault("quality_issues", []).append(
                    {"code": "Q16_DUPLICATE", "severity": RULES["Q16_DUPLICATE"][0],
                     "message": RULES["Q16_DUPLICATE"][1], "detail": other_id})
                c["duplicate_of"] = other_id
                break
        seen.append((c["claim_id"], key, toks))
    # restatements: the same numbers with the same relation in another section (abstract vs discussion)
    for i, c in enumerate(claims):
        nums = set(tn.numbers(c.get("statement") or ""))
        if not nums or c.get("duplicate_of"):
            continue
        sec = ((c.get("evidence") or [{}])[0] or {}).get("section")
        for o in claims[:i]:
            osec = ((o.get("evidence") or [{}])[0] or {}).get("section")
            if o.get("relation") == c.get("relation") and nums == set(tn.numbers(o.get("statement") or "")) \
                    and sec != osec:
                c["restates"] = o["claim_id"]
                break


def own_result_vs_citation(c):
    """True when a 'background' claim compares the paper's own result with cited work (should be comparison)."""
    st = (c.get("statement") or "").lower()
    return c.get("claim_type") == "background" and c.get("relation") in ("exceeds", "outperforms", "comparable_to",
                                                                          "differs_from") and bool(re.search(
        r"\b(our|the present|this study|estimated|we)\b", st))


def under_budget(claims, scope_paragraphs):
    """Compare claim count with the conclusions-carrying sentences of the scope. Returns (claims, expected, ok)."""
    from . import textnorm as tn
    sents = 0
    for text in scope_paragraphs:
        for s in tn.sentences(text):
            if tn.word_count(s) >= 6:
                sents += 1
    expected = max(2, round(sents * 0.6))
    return len(claims), expected, len(claims) >= expected


def support_status(c):
    ev = [e for e in (c.get("evidence") or []) if e.get("match") in ("exact", "fuzzy")]
    errors = [i for i in c.get("quality_issues", []) if i["severity"] == "error"]
    if any(e.get("stance") == "contradicts" for e in ev):
        return "contradicted"
    if not ev:
        return "not_supported"
    direct = [e for e in ev if e.get("evidence_type") in ("direct_statement", "direct_data")]
    if c.get("claim_type") == "background":
        # a claim the paper attributes to other work is supported when the paper states it (as a report)
        direct += [e for e in ev if e.get("evidence_type") == "citation"]
    if any(i["code"] in CRITICAL for i in errors):
        return "not_supported"
    if errors:
        return "partially_supported" if direct else "not_supported"
    downgrade = {"Q07_HEDGE_LOST", "Q12_RELATION_CUE_CONFLICT", "Q09_SUBJECT_NOT_IN_EVIDENCE", "Q25_NUMBER_NOT_IN_QUOTE",
                 "Q10_OBJECT_NOT_IN_EVIDENCE", "Q13_CITE_THROUGH"}
    if direct and not any(i["code"] in downgrade for i in c.get("quality_issues", [])):
        return "supported"
    return "partially_supported"


def confidence(c):
    """0..1 score from explicit factors; the factors are written next to the number."""
    ev = [e for e in (c.get("evidence") or []) if e.get("match") in ("exact", "fuzzy")]
    f = {"located_evidence": 0.0, "direct_evidence": 0.0, "exact_match": 0.0, "no_errors": 0.0, "no_warnings": 0.0,
         "not_hedged": 0.0}
    if ev:
        f["located_evidence"] = 0.3
        if any(e.get("evidence_type") in ("direct_statement", "direct_data") for e in ev) or (
                c.get("claim_type") == "background" and any(e.get("evidence_type") == "citation" for e in ev)):
            f["direct_evidence"] = 0.25
        if any(e.get("match") == "exact" for e in ev):
            f["exact_match"] = 0.15
    iss = c.get("quality_issues", [])
    if not any(i["severity"] == "error" for i in iss):
        f["no_errors"] = 0.15
    if not any(i["severity"] == "warn" for i in iss):
        f["no_warnings"] = 0.05
    if c.get("certainty") in ("asserted", "negated"):
        f["not_hedged"] = 0.1
    total = sum(f.values())
    cap = {"supported": 1.0, "partially_supported": 0.6, "not_supported": 0.2, "contradicted": 0.1}
    st = c.get("support_status")
    if st in cap and total > cap[st]:
        f["cap_for_" + st] = round(cap[st] - total, 2)
        total = cap[st]
    return round(total, 2), f
