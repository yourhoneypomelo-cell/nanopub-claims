---
name: nanopub-claims
description: Turn passages of a scientific paper (PDF, text, HTML/XML) into atomic, checkable nanopublication assertions. Each assertion gets a subject-relation-object triple from a controlled vocabulary, the minimal verbatim evidence span with page and paragraph location, source metadata (title, authors, year, DOI/arXiv, version, file sha256), rule-based quality checks and a support status. Writes result.json plus nanopublication TriG, JSON-LD, JSONL and CSV. Use for claim extraction, evidence binding, assertion checking, provenance recording or nanopub export from research papers.
---

# nanopub-claims

Split research conclusions into single claims that can each be judged true or false, tie each claim to the
smallest passage of the paper that supports it, and export the result in a form programs can read.

You (the agent) do the reading and the splitting. The scripts do what an agent does unreliably: extract
text with page locations, find quotes in the source (verbatim or not at all), check numbers, negation and
hedges, fill provenance from the file, and write valid TriG/JSON. **The scripts never invent claims.**

## When to use

- The task gives a paper (or excerpt) and asks for assertions/claims/nanopublications, evidence for
  conclusions, claim verification, provenance, or structured knowledge export.
- Also fine for "answer the question and give the evidence" tasks: write answers into `answers[]`.

Not for: summarising without evidence, translating whole papers, or judging whether a claim is true in the
world (we only judge whether **this material** supports it).

## Budget rules (the run has 64 model requests and 900 s)

1. Run `prepare` first. It writes an honest partial `/app/output/result.json` immediately.
2. Write `draft.json` in one go, run `check` once, fix, run `finalize`. Aim for about 10-15 tool calls.
3. If time is short, finalize what you have. A smaller verified set beats a large unverified one.

## Procedure

`S=/skills/weekly-skill/scripts` (use the directory this file is in if it is elsewhere).

**1. Prepare** (reads `/input/case.json`, `task.md`, every material file)

```bash
python3 $S/np.py prepare --input /input --work /app/work --output /app/output
```

It prints case_id, sources with metadata and what is missing, the output contract fields, and problems
(no text layer, OCR used, unreadable file). Then read, in this order:

- `/input/task.md` and `/input/case.json`: what is asked, the scope (which section/paragraph/figure), the
  output contract. **The case's own instructions override defaults below**; record any conflict in
  `uncertainties`.
- `/app/work/candidates.md`: ranked claim-bearing sentences with paragraph ids.
- `/app/work/paragraphs.md`: the whole text as `[S1:p3.2] ...` (source:page.paragraph). Read the parts in
  scope fully; use `np.py find "words"` and `np.py show S1:p3.2` instead of re-reading everything.

**2. Write `/app/work/draft.json`** following the rules in the next section. Shape:

```json
{"task_summary": "...",
 "claims": [{
   "statement": "One self-contained sentence, one claim, with its conditions.",
   "subject": "exact term from the paper", "subject_type": "process",
   "relation": "decreases", "relation_text": "only if relation is other",
   "object": "exact term from the paper", "object_type": "quantity",
   "qualifiers": [{"type": "location", "value": "63 protected areas in Germany"},
                  {"type": "time", "value": "1989-2016"}],
   "claim_type": "quantitative_finding", "certainty": "asserted",
   "evidence": [{"quote": "verbatim words copied from the paragraph", "pid": "S1:p1.13",
                 "evidence_type": "direct_data", "stance": "supports"}]}],
 "answers": [{"question": "...", "answer": "...", "status": "supported|not_reported|cannot_determine",
              "evidence": [{"quote": "...", "pid": "..."}], "claim_ids": ["C01"]}],
 "uncertainties": ["anything not reported, ambiguous or conflicting"],
 "limitations": ["what you did not cover and why"]}
```

Allowed values for `relation`, `claim_type`, `certainty`, `evidence_type`, `subject_type`/`object_type` are in
`resources/vocab.json` (summary in `docs/FIELDS.md`). Unknown values are rejected or mapped to `other`.

**3. Check, fix, finalize**

```bash
python3 $S/np.py check            # dry run: support status + issue codes per claim
python3 $S/np.py locate "a quote" # where a quote is, if check says not_found
python3 $S/np.py finalize         # writes /app/output/*
```

Fix every `error` (codes in `docs/QUALITY_RULES.md`): re-copy a quote verbatim, correct a number, add the
hedge or negation, split a compound claim. If evidence cannot be found, **remove the claim or leave it as
not_supported**: never paraphrase evidence to make a check pass. Re-run `check` at most twice, then
`finalize`. If the case's contract asks for fields we do not produce, add them by name to `draft.json` (top
level); finalize copies them into `result.json` and lists empty ones in `uncertainties`.

## Splitting and binding rules (what makes the result better than a plain answer)

**Atomic.** One claim = one subject, one relation, one object, with its qualifiers. Split on "and", "while",
"whereas", ";", "respectively" and on each number: "a seasonal decline of 76%, and mid-summer decline of
82%" is two claims. Do not split a condition from its claim: "in mice fed a high-fat diet, X increased Y"
is one claim with a qualifier.

**Faithful.** Keep the paper's terms for subject and object (they are checked against the evidence). Keep
every condition: population, organism, cell line, dose, time span, place, comparison baseline, metric,
dataset. Keep the direction of the relation (who acts on whom). Keep hedges: "may", "suggest", "is
expected to" => `certainty: hedged` (or `speculative` for hypotheses). A reported absence of effect =>
`negative_finding`/`negated` with relation `not_associated_with`.

**Minimal sufficient evidence.** The quote is the shortest verbatim span that alone supports the claim,
usually one sentence or clause (under 80 words). Copy it character for character from `paragraphs.md`
(hyphenation and quote marks are normalised for you; words are not). Add a second evidence item only when
the claim needs two places (e.g. a number in a table and its definition in the text).

**Evidence type.** `direct_statement` (says the claim), `direct_data` (gives the number it rests on),
`indirect_inference` (you need a step: write `inference_note`), `citation` (the paper attributes it to
other work: set `claim_type: background`). Evidence from the reference list is rejected.

**Coverage.** Cover every conclusion in the scope the task names (abstract, a paragraph, results). Order
claims as they appear. Mark the main conclusions before details. Typical abstract: 6-15 claims.

**Not reported / cannot determine.** If the task asks for something the material does not contain, say so in
`answers[]` with status `not_reported` and no evidence; never fill it from memory. Scanned pages without text
(no OCR), missing files, figures with values only in the image: state it in `uncertainties`, set what is
affected to `cannot_determine`. Conflicting statements in the paper: one claim per version, both cited, and
an uncertainty line naming both paragraph ids.

## What finalize writes to `/app/output`

| File | Content |
| --- | --- |
| `result.json` | `case_id`, `run_status` (success/partial/cannot_determine/refused/failed), `status_reason`, `sources[]` (metadata, basis of each field, sha256, extraction backend), `claims[]`, `answers[]`, `quality_summary`, `uncertainties`, `limitations`, `change_log`, plus every field named in the case's output contract |
| `claims.json` / `claims.jsonl` | claims with evidence, issues, support status, confidence and its factors |
| `nanopubs.trig` | one nanopublication per supported/partially supported claim: Head, assertion, provenance (W3C Web Annotation TextQuoteSelector + page + paragraph id), pubinfo (source title/authors/year/DOI/sha256) |
| `nanopubs.jsonld`, `claims.csv` | the same claims for JSON-LD and spreadsheet users |
| `report.md` | human-readable table of claims, evidence and checks |

`support_status` and `confidence` are computed by the checks, not taken from the draft. Confidence is a
rule score with its factors listed in `confidence_basis`; it is not a probability.

## Failure handling

| Situation | What happens / what you do |
| --- | --- |
| PDF without text layer | prepare tries PyMuPDF, pdftotext, pdfplumber, pypdf, then OCR (tesseract). If OCR was used, say so in `limitations`; expect fuzzy matches |
| No readable material | `run_status: cannot_determine`, problems listed; do not write claims |
| Quote not found | claim becomes `not_supported`; fix the quote or drop the claim |
| Value only in a figure image | do not guess the number; claim the caption text or mark `cannot_determine` |
| Missing metadata (title/authors/year/identifier) | listed in `sources[].metadata_missing`; add a value to `case.json`-derived fields only if the material states it, and say where |
| Task asks to invent data | `run_status: refused` in draft with `status_reason` |
| Script crash | run `python3 $S/np.py prepare` again; result.json from prepare remains as an honest partial |

## Files

- `scripts/np.py` - command line (prepare, find, show, locate, check, finalize). Python 3.8+, stdlib only;
  uses PyMuPDF / pdftotext / pdfplumber / pypdf / tesseract / rdflib when installed.
- `scripts/nplib/` - extract, meta, align, quality, export, caseio, prepare, finalize.
- `resources/vocab.json` - relation types (with RO/SIO IRIs), claim types, evidence types, certainty,
  support status, entity types, run status.
- `docs/FIELDS.md`, `docs/QUALITY_RULES.md`, `docs/METHOD.md` - field dictionary, check rules, method and
  limits. `examples/` - a minimal example (marked as example, not a formal case result).
