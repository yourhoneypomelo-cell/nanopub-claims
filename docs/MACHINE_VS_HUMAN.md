# What the machine checks, what a human must judge

## Checked by the skill itself (deterministic, no model)

| Check | Rule | Where |
| --- | --- | --- |
| quote is in the source | exact match on the normalised text, or fuzzy >= 0.88 with the span replaced by the source's own words | `scripts/nplib/align.py` |
| page is right | the quote is searched as words on the PDF page; a wrong page is corrected and marked `page_verified` | `scripts/nplib/snapshot.py` |
| numbers | every number in a claim occurs in its evidence | Q06 |
| negation, hedges, direction | evidence wording against claim certainty and relation | Q07, Q08, Q12 |
| self-contained claim | no this/it/we, acronyms spelled out, subject is not a pronoun | Q23 |
| not a report | "the study shows ..." is flagged | Q24 |
| relation in vocabulary | unknown relations are rejected | Q11 |
| citation vs finding | a claim resting on cited work must be typed `background` | Q13, Q21 |
| evidence minimal | a span carrying a second result is flagged | Q22 |
| source metadata | title, authors, year, DOI/arXiv, sha256, and where each was found | `scripts/nplib/meta.py` |
| export validity | TriG parses (rdflib when installed) and each nanopublication passes nanopub-py's structure checks | `scripts/nplib/export.py` |

## Only a human (or a judge model) can decide

- **Whether a claim is what the authors meant.** The checks prove the words exist and the numbers agree;
  they cannot prove the claim is the paper's intended conclusion. A verbatim quote that supports a subtly
  different statement passes every rule.
- **Whether the split granularity suits the reader.** Two claims that a reviewer would merge still pass.
- **Whether a table number belongs to the column it is cited under.** The skill copies the row and reads the
  header from the caption; column order in a broken PDF can only be confirmed by eye (the screenshots in
  `evidence/` exist for this).
- **Whether "not reported" is complete.** The skill marks what it looked for and did not find; a human knows
  whether the paper reports it elsewhere (supplement, erratum).
- **The reading of a scanned page.** OCR text is checked against itself, not against the image.
