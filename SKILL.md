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
| Answer questions | `/app/work/items.md`, then `show` or `find` for unresolved evidence | Save one answer batch with `add`, then finalize |
| Verify supplied statements | `/app/work/items.md`, then passages that support or refute each statement | Save one verdict batch with `add`, then finalize |
| Split, extract or structure conclusions | Use `first_scope_args` in the prepare receipt when present, or locate the requested block in `/app/work/sections.md` | Save the first grounded claim with `apply`, then open the next requested block |

Save the first small batch as soon as the source supports a requested finding or decision.
Write UTF-8 JSON to `/app/work/batch.json` and use the matching command below. A `saved` file
path confirms that `result.json` and any claim exports were updated. Use the receipt to decide
which fields or source passages to inspect next.

```bash
python3 "$S/np.py" show S1:p1.6 S1:p2.3
python3 "$S/np.py" scope "Results" --pages 3-8 --top 4 --spans
python3 "$S/np.py" find "a distinctive source phrase or metric"
python3 "$S/np.py" tables "Table 2" --query "distinctive row label"
python3 "$S/np.py" page S1 6
```

Cite the displayed reference when its text is sufficient. Use `scope` with a requested section
name or page range. If a named lookup misses a passage, search its requested pages or use `find`.
`show` displays the first three supplied IDs by default. Use `--all` for a longer list of selected
IDs. Use `page` for table or figure layout.

### First claim in a split

Once the first source span supports a claim, write a batch with that claim. Replace the example
values with a displayed span and the finding it supports, including its essential conditions.

```json
{"claims":[
  {"from":"S1:p2.3#4a","statement":"Model A reduced mean error on the validation set to 14.2 points.",
   "subject":"Model A","relation_text":"reduced","object":"mean error"}
]}
```

Run `python3 "$S/np.py" apply /app/work/batch.json` before collecting more source text.
For a wide split, read one requested block per tool call and save its key findings before opening
the next block. In a quantitative finding, keep the reported values with their metric, group,
comparator and unit. The receipt's `coverage` shows where evidence has been saved. Check each
block against the task. If a block has no `first_pid`, check the source headings and requested
pages once. Preserve any unresolved section as an explicit gap and finalize the saved findings.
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
Use the supplied item IDs as `question_id`. Save the available decisions before spending time
on a difficult item. A descriptive output list can reuse the grounded answers. Write separate
claim rows if the task asks for independent assertions or the contract requires atomic claim
fields. After a clean receipt, finish as described below. Substitute your shell's Python 3
executable and the actual batch path where needed.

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
If a cited sentence reports outcomes with different polarity, locate the exact clause that
supports the claim and preserve its group, metric and conditions. Submit that narrower quote
with `add` and the existing `claim_id` when it gives sufficient evidence.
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
- If the requested finding depends on a table, open its named table or physical page and save
  the concrete finding while the row and header are in view. State the entity, measured value,
  column meaning and unit together. Use `add` with the exact row slice and its paragraph ID
  and include the header as a separate citation when it supplies the column or unit. Use
  `evidence_type: direct_data` for measurements from the source. Use
  `{"table_ref":"S1:p6.14#row"}` when the displayed selector covers one clear row.
  If the extract joins several rows or the column mapping is ambiguous, run the returned
  `layout_args` and inspect the layout text or page image. Cite a figure's page and label and
  record any unresolved mapping.
- For a scan, inspect the saved OCR output and available page image. Report missing or illegible pages.
  If sources disagree, cite both with their own locations and explain the conflict.

## 3. Finalize and check the requested result

```bash
python3 "$S/np.py" finalize
```

Before finalizing, check that each requested section has its key findings and that a quantitative
finding includes its values. When `finalize` returns `ready_to_deliver: true`, reply briefly with
the saved result path. The receipt has already compared the published bytes with the checked copy.
Make corrections to the draft through `add` and finalize again when a consequential gap remains.
For QA, `answer_blockers` identifies unresolved item IDs. A `not_reported_items` entry is a saved
decision, recorded as uncertainty when allowed by the contract.
The summary points to `finalize-details.json` in the work directory for full diagnostics when
needed. Leave an honest partial result if a gap remains. Keep the result and exports together.

`/app/output/result.json` follows the case's output contract and carries the case ID, result status,
sources, evidence and limitations where the contract permits. Finalize also produces TriG, JSON-LD,
CSV, and a report. Verified PDF-page crops are available when PDF rendering is installed.
See `docs/FIELDS.md` for fields and `docs/QUALITY_RULES.md` for check definitions.
