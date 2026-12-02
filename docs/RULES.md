# Extraction rules and quality checks

The agent judges meaning; the script checks what can be checked mechanically and reports it with a code.
`error` blocks the item (it stays in `unresolved` and is not exported as a nanopublication); `warn` is
advice shown in the receipt and kept in `issues`.

## 1. Assertion granularity (what the agent is asked to do)

An assertion is **one checkable fact**: one subject, one relation, one object, with the conditions that make
it true. Criteria, adapted from AIDA sentences (Kuhn et al. 2013), SciFact (Wadden et al. 2020), Dense X
propositions (Chen et al. 2024) and Claimify (Metropolitansky & Larson 2025):

| Rule | Split or keep | Example |
| --- | --- | --- |
| Coordinated results | split | "Drug improvement was 9.60 and placebo 7.80" → two `has_value` assertions |
| A comparison with its numbers | keep as one `comparison` when the contrast is the finding | "Drug-placebo difference was 1.80 HRSD points" |
| Statistic attached to a result | keep (`qualifiers.statistic`) | "… (p = 0.004)" |
| Cause and effect in one sentence | split into the effect and the attribution | "X declined; the authors attribute this to Y" |
| Hedged sentence | keep the hedge, `certainty: hedged` | "Shading **may** reduce irrigation demand" |
| Negative result | its own assertion, `not_associated_with` / `below` | "Grape yield did not differ" |
| Another study's result | `kind: background`, attribution in the text | "A prior meta-analysis reported …" |
| Authors' explanation | `kind: interpretation` | "The authors attribute the pattern to …" |
| Aims, narrative, funding, boilerplate | skip unless asked | — |

Self-containment test: the assertion must be understandable and true-or-false without the paper open
(no "this", "we", "these results"; name population, dataset, measure and comparator).

## 2. Minimal sufficient evidence

The quote is the shortest span (clause or sentence) that supports the whole assertion. Every number in the
assertion must appear in its evidence; two values from two sentences need two quotes. Table values use
`evidence_type: table` and quote the row (and header when needed). Build never accepts paraphrase as
evidence: it locates the quote in the extracted text and stores the source's own span.

Locating order: exact text → same letters and digits ignoring spacing, punctuation, ligatures and PDF glyph
noise → a sentence continued across a page or column (captions in between skipped) → elided `A ... B` inside
one paragraph → approximate (≥ 86 % character similarity, replaced by the source span, warned). Short quotes
prefer the paragraph named in `at`, then the requested pages.

## 3. Check codes

| Code | Severity | Fires when | Fix |
| --- | --- | --- | --- |
| `E_NO_TEXT` | error | assertion text empty | write the assertion |
| `E_NO_EVIDENCE` | error | no quote, and the item is not `not_reported` / `cannot_determine` | quote the passage |
| `E_QUOTE_NOT_FOUND` | error | a quote is not in the source (closest passage and similarity shown) | copy the words exactly or drop the row |
| `E_NUMBER_NOT_IN_EVIDENCE` | error | a number in the assertion/answer is in none of its quotes (after normalising 1.80 = 1.8, 1,841 = 1841, decimal commas, %) and no sentence in the same or adjacent paragraph states it | quote where it is stated, or `evidence_type: calculation` + `note` |
| `E_NO_ANSWER` | error | answer text empty for an answered item | write the answer |
| `E_ROW_INVALID` | error | a row cannot be read | rewrite it in the documented format |
| `W_QUOTE_REPAIRED` | warn | quote matched approximately and was replaced by the source span | check the meaning is unchanged |
| `W_AMBIGUOUS_QUOTE` | warn | a short quote occurs several times | quote more words or give `at` |
| `W_LONG_EVIDENCE` | warn | evidence over 70 words (160 CJK characters) | quote the smallest sufficient span |
| `W_HEDGE_DROPPED` | warn | evidence hedges (may, suggest, likely, 可能 …) but the assertion does not | keep the hedge or set `certainty: hedged` |
| `W_NEGATION_MISMATCH` | warn | assertion negative, evidence has no negation | check the direction |
| `W_CITED_WORK` | warn | evidence carries a citation marker ([12], Smith et al., 2010) but the item is a finding | `kind: background` and attribute |
| `W_NOT_SELF_CONTAINED` | warn | assertion starts with this/these/it/we/our/该/本研究 … | name the subject |
| `W_COMPOUND` | warn | semicolon with ≥ 2 numbers, ≥ 7 numbers, or > 60 words | split unless the values belong together |
| `W_SUBJECT_NOT_IN_TEXT` | warn | the subject phrase does not occur in the assertion | align subject and text |
| `W_NO_SUBJECT`, `W_NO_OBJECT` | warn | triple part empty | fill it |
| `W_PREDICATE_FREE` | warn | predicate not in the vocabulary; mapped to `related_to` | pick a vocabulary predicate |
| `W_OUT_OF_SCOPE` | warn | evidence outside the requested pages (finding/comparison kinds) | check scope |
| `W_DUPLICATE` | warn | same normalised text as another assertion | drop or merge |
| `W_UNKNOWN_ITEM` | warn | answer/verdict id not among the case's items | use the case id |
| `W_NO_EXPLANATION` | warn | `contradicted` verdict without an explanation | say what the paper states |

## 4. Confidence

Computed from evidence, not from model self-report: base 0.55; +0.20 verbatim/normalised match (+0.10
approximate); +0.15 directly stated or table row (+0.05 figure or calculation; +0 inference/background);
+0.05 when the item has numbers and all are in the quote; −0.15 hedged; −0.04 per warning (max 3).
Clamped to 0.05–0.98. Items with an error get 0.2 (located but blocked) or 0.0 (no evidence).
`confidence_basis` spells out the factors, e.g. "verbatim quote located on PDF p.4 (Results); directly
stated; all 3 number(s) present in the quote".

## 5. Deduplication and merging

Assertions with the same text after normalisation are flagged `W_DUPLICATE`. Rows with the same `id` in a
later draft replace earlier ones, so corrections never create duplicates. Evidence spans identical to an
existing one are not attached twice.

## 6. What is not checked mechanically

Whether the quote *entails* the assertion (beyond numbers, hedges and negation), whether the subject and
relation direction are right, and whether the coverage is complete are the reading agent's judgement. The
receipt shows per-block coverage so gaps are visible; `report.md` puts each assertion next to its verbatim
evidence and location for human review.
