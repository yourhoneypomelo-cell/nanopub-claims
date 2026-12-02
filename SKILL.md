---
name: nanopub-claims
description: "Read scientific PDF or text and answer, verify, or split claims with source evidence. Prepare the real case, locate passages and table rows, save decisions as you go, and write the requested result.json with traceable quotes, page locations, provenance and nanopublication exports. Use when the task asks for scientific reading, extraction, verification, or atomic assertions."
---

# Scientific reading with evidence

Read the actual question, scope, sources and output contract. Tie each key decision to the
smallest sufficient original quote, table row or figure location. You decide what the source supports.

## 1. Prepare and identify the task

Use the scripts directory next to this file. The official mount is `/skills/weekly-skill/scripts`.

```bash
S=/skills/weekly-skill/scripts
python3 "$S/np.py" prepare --input /input --work /app/work --output /app/output
```

Read `/app/work/hints.md` for the original task, extracted sources and output fields. Use the
full task or case file if the hints omit a constraint. Follow their requested language and keep
quotes in the source language. Use the flat drafts below. The scripts bind citations, create
identifiers, and map nested fields. Check unresolved paths after the first save.

## 2. Read and save the first supported decisions

| Task | Starting place | Write |
| --- | --- | --- |
| Answer questions | `/app/work/items.md`, then `show` or `find` for targeted passages | Use `add` for one answer per requested item ID |
| Verify supplied statements | `/app/work/items.md`, then passages that can support or refute each statement | Use `add` for one verdict per supplied assertion ID |
| Split, extract or structure conclusions | The task's requested sections or pages, then `/app/work/sections.md` for locations | Use `apply` for independently checkable claims with exact span references |

Write the first supported decisions to `/app/work/batch.json` as UTF-8 JSON and import immediately.
Check that `saved` names a draft file. Each save updates `result.json` and any claim exports.
Open field references or implementation details after the first save if a problem remains.

```bash
python3 "$S/np.py" show S1:p1.6 S1:p2.3
python3 "$S/np.py" scope "Results" --pages 3-8 --top 4 --spans
python3 "$S/np.py" find "a distinctive source phrase or metric"
python3 "$S/np.py" tables "Table 2"
python3 "$S/np.py" page S1 6
```

Cite the displayed reference when its text is sufficient. Use `show` for context, `scope`
with a section number or page range, and `page` for table or figure layout.

### First claim in a split

Once the first source span supports a claim, write a batch with that claim. Replace the example
values with a displayed span and the finding it supports, including its essential conditions.

```json
{"claims":[
  {"from":"S1:p2.3#4a","statement":"Model A reduced mean error on the validation set to 14.2 points.",
   "subject":"Model A","relation_text":"reduced","object":"mean error"}
]}
```

Run `python3 "$S/np.py" apply /app/work/batch.json` before collecting the next block. For wide
tasks, save from each requested block before expanding any one section. The receipt's `coverage`
shows where evidence has been saved. Use the original task to identify specific missing findings.
Leave time to finalize within 64 model requests, 900 seconds and 16,384 tokens per response.

### Questions and verdicts

Answer the actual question directly. Include units, the named metric, conditions or group,
and uncertainty when they change the result. For a result with several parts, cite the passage
for each important part. A caption or legend is evidence about its algorithm, table, or figure
unless the task confines the assertion to a specific part. Check the cited physical PDF page.
Use `contradicted` when the source gives a conflicting fact,
`not_reported` when the requested fact is absent, and `cannot_determine` when the material or
scope prevents a decision. When the source supports only part, state which part.

Import the answer or verdict batch with `python3 "$S/np.py" add /app/work/batch.json`.
Use the supplied item IDs as `question_id`. Add claim rows when the task or output contract asks
for them. Substitute your shell's Python 3 executable and the actual batch path where needed.

```json
{"answers":[
  {"question_id":"Q1","answer":"14.2 points on the validation set","status":"supported",
   "evidence":[{"clause":"S1:p5.4#2"}]},
  {"question_id":"A3","verdict":"contradicted","answer":"The authors used a validation set.",
   "evidence":[{"clause":"S1:p5.4#2"}]}
]}
```

### Claims and evidence

The `from` reference copies the source words. Use `add` for custom evidence or mixed answers and claims,
with `{"quote":"exact source words","pid":"S1:p5.4"}` when you need a smaller span.
If `replayed_claims` is positive and `saved` is null, those rows were already saved. To correct a
claim, submit the same `claim_id`. Read `/app/work/import-check.json` for full details if a blocker
remains after the first pass. Keep the supplied Skill files as installed.

- State one fact with the population, conditions, metric, comparison and units it needs to stand
  alone. Keep linked measurements together when splitting would change their meaning.
- Identify the actual subject and object. Use a short source relation phrase in `relation_text`
  when a vocabulary entry is uncertain. Include these fields explicitly for fragments or table rows.
- Preserve hedges, negation and attribution. Use `background` with `citation` for another study's
  findings, and `comparison` for this paper's result against prior work. Keep an indirect rationale
  in `inference_note`.
- When a symbol or curve label is unclear, state the explicit verbal relationship in the source
  and record the ambiguous glyph. Check that your summary agrees with its direction and magnitude.
- For tables, connect the value to the row, column header and relevant unit. Use
  `{"table_ref":"S1:p6.14#row"}` for the row and a second passage for its header if needed.
  When layout is essential, `page` returns a layout-text file and, when available, a rendered image.
  Use layout text in a text-only session. Cite a figure's page and label and record any unresolved
  mapping.
- For a scan, inspect the saved OCR output and available page image. Report missing or illegible pages.
  If sources disagree, cite both with their own locations and explain the conflict.

## 3. Finalize and check the requested result

```bash
python3 "$S/np.py" finalize
```

Use the status, `scope_gaps`, missing paths and evidence issues in the command summary. For QA,
`answer_blockers` gives the affected item IDs and any values missing from their evidence.
When the output contract and the key findings are covered, finish the case. If you can fix a
consequential gap, use `add` with the existing `claim_id` or `question_id`, then finalize again.
The summary points to `finalize-details.json` in the work directory for full diagnostics when
needed. Leave an honest partial result if a gap remains. Keep the result and exports together.

`/app/output/result.json` follows the case's output contract and carries the case ID, result status,
sources, evidence and limitations where the contract permits. Finalize also produces TriG, JSON-LD,
CSV, and a report. Verified PDF-page crops are available when PDF rendering is installed.
See `docs/FIELDS.md` for fields and `docs/QUALITY_RULES.md` for check definitions.
