# Method, scope and limits

## Problem chosen

Assertion splitting plus evidence binding with checkable provenance: given a fixed paper and a scope, produce
atomic claims, each tied to the smallest verbatim span that supports it, with page/paragraph location and
source metadata, exported as machine-readable nanopublications. Quality checks are part of the output.

## Division of labour

| Step | Who | Why |
| --- | --- | --- |
| Text extraction with page + paragraph ids | script (`extract.py`) | an agent reading a PDF loses page numbers and copies hyphenation artefacts |
| Ranking candidate sentences | script (`prepare.py`) | saves model requests: section weight x cue words x numbers |
| Splitting, choosing subject/relation/object, qualifiers, certainty | agent | needs reading comprehension |
| Locating quotes (exact, cross-boundary, fuzzy >= 0.88) | script (`align.py`) | agents paraphrase quotes; the source span replaces the quote and the change is logged |
| Number, negation, hedge, direction, cite-through checks | script (`quality.py`) | deterministic, reproducible verdicts |
| Support status and confidence | script | never taken from the agent's draft |
| Metadata with a recorded basis per field | script (`meta.py`) | case.json > PDF metadata > first-page text; missing fields listed, never invented |
| TriG / JSON-LD / CSV | script (`export.py`) | valid syntax every time (checked with rdflib when installed) |

## Rules that make claims atomic and faithful

Split on coordination and contrast markers and on each reported number; keep conditions as qualifiers;
keep hedges and negations in `certainty`; type cite-through statements as `background`. The quality rules in
`QUALITY_RULES.md` test the result of these rules.

## Applicable scope

English and Chinese text; PDFs with or without a text layer (OCR via tesseract when available); plain
text, Markdown, HTML, JATS/XML, JSON materials and inline text in `case.json`. Works offline.

## Limits

- Values shown only inside figure images are not read; the caption text can be claimed.
- Table cells can be extracted as text blocks with lost column alignment. Render the original
  page with `np.py page SOURCE PAGE` to inspect the layout and retain its page location.
- `page` is the PDF page index, not the printed page number.
- Checks of quantities and wording catch several inconsistencies. Scientific interpretation,
  table cell attribution and proof of entailment remain reading tasks.
- Confidence is a rule score (factors listed), not a calibrated probability.

## Self-check

`python3 scripts/selftest.py` builds a synthetic case with eight claims (correct, negated, wrong number,
lost hedge, cite-through, reversed negation, invented quote, typographic variant) and two answers, then
asserts each verdict and that all exports exist and parse. Expected output: `"failed": 0`.

## Maintenance

Version 1.0.0. Vocabulary version in `resources/vocab.json`. Add a relation: add it to `relation_types`
with cues and IRI; no code change needed.
