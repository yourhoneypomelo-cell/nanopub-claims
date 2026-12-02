---
name: nanopub-claims
description: "Scientific paper reading with evidence: split conclusions into atomic assertions (nanopublications), answer questions, or verify statements against a PDF/text/scan. Each item gets a verbatim quote, PDF page, paragraph, section and source metadata; outputs result.json per the case output_contract plus nanopub TriG/JSON-LD, CSV, report and highlighted pages. Use for any case asking for assertions, claims, evidence, QA or verification on a paper."
---

# nanopub-claims

You read and decide; the scripts find your quotes in the source, attach page/paragraph/section/offsets and
metadata, check numbers, hedges and negation, fill the case's `output_contract`, and write the exports.
This page is the complete interface: do not open the scripts. Do not write `result.json` yourself — `build`
rewrites it from your drafts every time.

```bash
S=/skills/weekly-skill/scripts          # use the real skill path if it differs
python3 $S/np.py prepare                # defaults: --input /input --work /app/work --output /app/output
```

## Steps (aim for 10–20 tool calls in total)

1. **prepare** prints the task type (split / qa / verify), detected metadata with where it was found, the
   requested scope mapped to PDF pages, the questions or statements, the output contract and which file to
   read. It already writes an honest initial `result.json`.
2. **Read** the file it names: `/app/work/scope.md` (only the requested blocks) or `/app/work/paper.md`
   (whole paper, no references). Each line is one paragraph: `[p4.3] text` = PDF page 4, paragraph 3.
   `python3 $S/np.py find "phrase"` lists matching paragraphs; `python3 $S/np.py page 6` prints a page
   with table columns kept (always run `page N` for tables listed by prepare instead of guessing collapsed
   columns). Read the case's `task.md` only if prepare reports a missing constraint.
3. **Write** `/app/work/draft-01.json` (format below) and run `python3 $S/np.py build`. For a wide scope,
   write one draft file per requested block (draft-01, draft-02, …), at most ~15 rows each, and build after
   each so a result is always saved. Make the first build within about six tool calls.
4. **Fix** every `ERROR` line: write the corrected rows with the same `id` in the next draft file (later
   files replace earlier rows; `{"id":"A7","delete":true}` removes one). Build again. When build prints
   `READY`, finish with a two-line summary: the outputs are already complete and verified, so do not open
   `result.json` or the exports to check them, and do not loop on wording. `READY*` means coverage of some
   requested part could not be mapped: add assertions for it if you have none, otherwise stop. "check meaning"
   lines are optional; "style notes" never need a fix. The receipt shows the minutes since prepare — after
   about 10, finish with what is saved.

Quotes are matched on letters and digits only: spacing, line breaks, hyphenation, quote marks and broken PDF
symbols (`¼` for `=`, `,` for `<`) do not need to be reproduced exactly, so never inspect raw characters.

Budget: 64 model requests, 900 s, 16,384 tokens per reply (reasoning included). Keep each reply short; never
paste the whole paper into a reply.

## Draft format

Split / extraction (`task: split`):

```json
{"assertions": [
  {"id": "A1",
   "text": "In the FDA dataset of four antidepressants, weighted mean HRSD improvement was 9.60 points in drug groups.",
   "subject": "drug groups", "predicate": "has_value", "object": "weighted mean HRSD improvement of 9.60 points",
   "qualifiers": {"population": "35 FDA trials, 5,133 patients", "measure": "HRSD"},
   "quote": "weighted mean improvement was 9.60 points on the HRSD in the drug groups", "at": "p4.4",
   "evidence_type": "direct", "kind": "finding"}
],
 "source": {"venue": "PLoS Medicine 5(2): e45"},
 "unresolved": ["Figure 2 curve values are not given numerically"]}
```

Questions (`task: qa`) — `id` is the case's question id:

```json
{"answers": [
  {"id": "Q1", "answer": "428 college students", "status": "answered",
   "assertion": "The study surveyed 428 college students.",
   "quote": "共 428 名大学生参与本次调查", "at": "p4.2"},
  {"id": "Q6", "answer": "Not reported in the paper.", "status": "not_reported",
   "note": "Searched methods and results for usage time; only usage rates (87.4%, 52.1%) are reported."}
]}
```

Verification (`task: verify`) — `id` is the case's statement id:

```json
{"verdicts": [
  {"id": "C2", "verdict": "contradicted", "explanation": "The paper reports 0.32, not 0.50.",
   "corrected": "The standardized drug-placebo difference was 0.32.",
   "quote": "the difference between improvement in the drug groups and improvement in the placebo groups was 0.32",
   "at": "p4.4"}
]}
```

Field values:

| Field | Values |
| --- | --- |
| `quote` | exact words copied from scope.md/paper.md; a list when two places are needed (`["…", "…"]`); `"A ... B"` for an elided span in one paragraph |
| `at` | the `[pX.Y]` id where the quote is (optional but makes short quotes unambiguous) |
| `predicate` | `has_value` `increases` `decreases` `causes` `prevents` `treats` `associated_with` `not_associated_with` `predicts` `mediates` `moderates` `depends_on` `outperforms` `underperforms` `comparable_to` `differs_from` `exceeds` `below` `part_of` `consists_of` `is_a` `located_in` `produces` `binds` `used_for` `measured_by` `achieves` `supports` `contradicts` `recommends` `related_to` (+ `relation_text` with the source's verb) |
| `evidence_type` | `direct` (default) `table` `figure` `calculation` (add `note` with the arithmetic) `inference` (add `note`) `background` (a cited study's finding) `method` |
| `kind` | `finding` (default) `comparison` `interpretation` `method` `background` `limitation` `recommendation` `definition` `hypothesis` |
| `certainty` | `definite` (default) `hedged` (source says may/suggests/likely) `speculative` |
| answer `status` | `answered` `partially_answered` `not_reported` `cannot_determine` `conflicting` |
| `verdict` | `supported` `partially_supported` `contradicted` `not_reported` `cannot_determine` |

Optional top-level keys: `source` (correct or complete the detected title, authors, year, doi, version,
venue), `unresolved` (strings: not reported, ambiguous, conflicting, illegible), `status` + `status_reason`
(only to be more cautious than build), `fields` (literal values for contract fields build cannot fill,
e.g. `{"summary": "..."}`).

## What makes a good assertion

- **One checkable fact** per assertion: one subject, one relation, one object. Split "A rose and B fell",
  lists of results and cause-plus-effect sentences. Keep values together only when they mean nothing apart
  (a mean with its CI; "1.24 vs 0.92" may stay one comparison assertion).
- **Self-contained**: name the population, dataset, intervention, measure and comparator; no "this", "we",
  "these results", "the model". Expand abbreviations once if the reader needs them.
- **Faithful**: same direction, magnitude, units, group and condition as the source. Keep hedges ("may",
  "suggests") and negation. A cited study's result is `kind: background`, written as "A prior meta-analysis
  reported …", never as this paper's finding. Authors' interpretation is `interpretation`, not `finding`.
- **Covered**: every key result, comparison, conclusion and stated limitation in the requested scope, from
  every requested block, including the key values of tables in that scope (one assertion per reported
  row/value that the text relies on, `evidence_type: table`) and worked examples or case-study numbers.
  Skip aims, narrative, funding and boilerplate unless asked. A wide scope usually yields 25–60 assertions;
  stop adding once every key result is covered rather than splitting minor details further.
- **Minimal evidence**: the shortest clause or sentence that supports the whole assertion and contains every
  number in it. Two numbers from two sentences → two quotes. A table value → `evidence_type: table`, quote
  the row (and the header if needed; use `page N` to see columns).

## Questions and verdicts

Answer exactly what is asked, with value, unit, group and condition; one quote per value when they sit in
different places. Give `assertion`: the answer as a self-contained sentence (it becomes a nanopublication).
If the paper does not report it, use `not_reported` with a `note` saying what you searched and what the
paper does report — never estimate. Flag internal inconsistencies (e.g. a CI that does not contain its point
estimate) in `note` and `unresolved` while reporting the printed values. `contradicted` needs a quote of what
the paper actually says; `not_reported` means the paper is silent; `partially_supported` says which part fails.
Quote the passage that decides the item — the one that states the asked value or the statement's key term
(e.g. the sentence about the Fisher matrix, not a general sentence from the abstract) — and add a second quote
when the decision needs two places.

## Special cases

- **Scanned PDF / OCR**: prepare OCRs automatically and says so; quote the OCR text as shown in paper.md and
  add an `unresolved` note for illegible parts. Do not run OCR or PDF tools yourself.
- **No or unreadable material**: prepare says NO MATERIAL / almost no text → put the reason in `unresolved`,
  set `"status": "cannot_determine"`, build, stop.
- **Evidence across a table or figure**: cite the caption or row and the sentence that states the value; say
  in `note` which part is read from the figure. Unreadable figure values go to `unresolved`.
- **Conflicts** between sections or sources: one item per value, each with its own quote, and an
  `unresolved` line describing the conflict.
- **Quote not found** (build ERROR shows the closest passage): copy that passage's words exactly, or drop the
  row. Never paraphrase inside `quote`.
- **Several sources**: ids carry the source prefix (`[S2:p3.1]`); use it in `at`.

## Outputs (written by build into /app/output)

`result.json` (every contract field, case_id, status success/partial/…, status_reason, sources, uncertainty,
change log) · `nanopubs.trig` and `nanopubs.jsonld` (one nanopublication per checked item: assertion triple +
AIDA sentence, provenance with W3C quote and page selectors, pubinfo with confidence) · `assertions.csv` ·
`report.md` · `evidence/*.png` (pages with each quote highlighted and labelled). Field definitions:
`docs/FIELDS.md`; check codes: `docs/RULES.md`; predicates: `docs/PREDICATES.md`.
