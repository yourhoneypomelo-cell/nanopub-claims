# Quality rules

`scripts/nplib/quality.py` applies these rules to every claim. They are deterministic: the same draft and the
same material always give the same verdicts. `error` rules stop a claim from counting as `supported`;
rules marked *critical* make it `not_supported`.

| Code | Severity | Test |
| --- | --- | --- |
| Q01_NO_EVIDENCE | error, critical | claim has no evidence item |
| Q02_EVIDENCE_NOT_FOUND | error, critical | no quote found verbatim (after normalising case, punctuation, spacing, hyphenation) or with similarity >= 0.88 |
| Q03_COMPOUND_CLAIM | warn | statement contains whereas / while / as well as / respectively / moreover / ";" or 3+ main verbs |
| Q04_TOO_BROAD | warn | statement longer than 45 words |
| Q05_LOW_OVERLAP | warn | under 40% of the statement's content words (or their 5-letter stems) occur in the evidence sentence |
| Q06_NUMBER_MISMATCH | error, critical | a numeric value in the statement has no compatible occurrence in the evidence or its context. Signs, percent, percentage points and supported mass units matter |
| Q07_HEDGE_LOST | warn, downgrades to partially_supported | evidence has a hedge (may, might, suggest, likely, expected, would, ...) but certainty is `asserted` |
| Q08_NEGATION_MISMATCH | error, critical | evidence has a negation or "no association" cue (not, no, cannot, regardless, independent of, ...) and the claim has none, or the reverse (skipped for `limitation`) |
| Q09_SUBJECT_NOT_IN_EVIDENCE | warn, downgrades | subject term (or half its content words) absent from evidence and its paragraph |
| Q10_OBJECT_NOT_IN_EVIDENCE | warn, downgrades | same for object |
| Q11_RELATION_UNKNOWN | error, critical | relation not in `vocab.json` |
| Q12_RELATION_CUE_CONFLICT | warn, downgrades | relation `increases` with only decrease words in the evidence, or the reverse |
| Q13_CITE_THROUGH | warn, downgrades | evidence carries a citation marker ([12], (Smith et al., 2019), "previously reported") but claim_type is not `background` |
| Q14_EVIDENCE_IN_REFERENCES | error, critical | evidence paragraph is in the reference list |
| Q15_EVIDENCE_TOO_LONG | warn | evidence span longer than 80 words |
| Q16_DUPLICATE | warn | same subject/relation/object as an earlier claim, or statement token Jaccard > 0.85 |
| Q17_MISSING_FIELD | error | statement, subject, relation, object, claim_type or certainty empty |
| Q18_INFERENCE_WITHOUT_NOTE | warn | `indirect_inference` evidence without `inference_note` |
| Q19_SOURCE_INCOMPLETE | warn | the evidence's source lacks title, authors, year or an identifier |
| Q20_CONTRADICTED | error | an evidence item has stance `contradicts` |
| Q21_OWN_RESULT_TYPED_BACKGROUND | warn, auto-corrected | a `background` claim compares the paper's own result (our / the present / estimated) with cited work using exceeds / outperforms / comparable_to / differs_from; finalize retypes it `comparison` and logs it |
| Q23_NOT_SELF_CONTAINED | warn | the statement starts with or contains a context word (this / these / it / they / we / our, "this decline") or an acronym that is not spelled out in it or its subject/object (decontextualisation, Choi et al. TACL 2021; AIDA "Independent", Kuhn et al. 2013) |
| Q24_SELF_REFERENCE | warn | the statement reports instead of stating ("The study shows ...", "Results indicate ..."); AIDA "Absolute" and SciClaims (2025) "no self-reference" |
| Q22_EVIDENCE_NOT_MINIMAL | info | the evidence span holds two or more percentages and one of them is not in the claim (skipped for comparisons); a shorter span would be minimal |
| Q25_NUMBER_NOT_IN_QUOTE | warn | a value appears in surrounding context but not in the quoted span |
| Q26_MIXED_CLAUSE_EVIDENCE | error, critical | a contrast clause places the stated value or outcome with another named subject |

`info` rules never change support status or confidence. Claims that restate an earlier claim's numbers in
another section (abstract vs discussion) get `restates: <claim_id>` instead of a duplicate warning.

## Support status

1. Any located evidence with stance `contradicts` gives `contradicted`.
2. No located evidence gives `not_supported`.
3. Any critical error gives `not_supported`.
4. Another error gives `partially_supported` when there is direct evidence, else `not_supported`.
5. Direct evidence (`direct_statement` / `direct_data`) with none of Q07, Q09, Q10, Q12, Q13 gives `supported`.
6. Otherwise `partially_supported`.

## Confidence

Sum of: located evidence 0.30, direct evidence 0.25, an exact match 0.15, no error 0.15, no warning 0.05,
certainty asserted or negated 0.10. It is capped at 0.6 for partially_supported, 0.2 for not_supported and
0.1 for contradicted. Each factor is written to `confidence_basis`.

## Known blind spots

- The checks test the *form* of support (words, numbers, negation, direction). They cannot tell whether a
  verbatim sentence really entails a subtly different statement; that is the agent's reading.
- Numbers written as words ("three-fold") are not compared with digits.
- Negation detection is lexical. Shared values, table columns and double negatives need a reader.
