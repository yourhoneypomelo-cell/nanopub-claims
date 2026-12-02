# Field dictionary

Version 2.0.0. Three layers: the **draft** the agent writes, the **canonical record** `build` derives
(kept in `/app/work/build.json`), and the **outputs** (`result.json` shaped by the case contract, plus the
exports). Every value marked *script* is computed from the source file, never typed by the agent.

## 1. Draft files (`/app/work/draft-NN.json`, written by the agent)

All files matching `draft*.json` are merged in name order; a later row with the same `id` replaces the
earlier one, `{"id": "A3", "delete": true}` removes it. JSON with comments, trailing commas, a code fence or
JSON Lines is repaired and reported in the receipt.

| Key | Type | Meaning |
| --- | --- | --- |
| `assertions` (also `claims`, `nanopublications`, `断言`) | list | atomic assertions (split tasks) |
| `answers` (also `qa`, `答案`) | list | one row per case question id |
| `verdicts` (also `verifications`, `判定`) | list | one row per case statement id |
| `source` | object | corrections to detected metadata: `title`, `authors`, `year`, `doi`, `version`, `venue` |
| `unresolved` | list of strings | not reported, ambiguous, conflicting or illegible items |
| `status`, `status_reason` | string | only to be *more* cautious than build (`partial`, `cannot_determine`, `refused`) |
| `fields` | object | literal values for contract fields build cannot fill (e.g. `summary`) |
| `notes` | string/list | added to `limitations` |

### Assertion row

| Field | Required | Values / meaning |
| --- | --- | --- |
| `id` | recommended | local id, e.g. `A1`; generated (`A01`…) if absent |
| `text` | yes | one self-contained declarative sentence (AIDA: atomic, independent, declarative, absolute-or-hedged) |
| `subject`, `object` | yes | noun phrases of the triple; the object may carry the value ("mean improvement of 9.60 points") |
| `predicate` | yes | a vocabulary id (`docs/PREDICATES.md`); free text is mapped by cue words and kept as `relation_text` |
| `relation_text` | no | the source's own verb ("duplicated", "attenuated") |
| `qualifiers` | no | object: `population`, `condition`, `measure`, `comparator`, `statistic`, `time`, `location`, `dose`, `sample_size`, … |
| `quote` | yes | exact source words; a list for several spans; `"A ... B"` for an elided span inside one paragraph |
| `at` | no | paragraph id `p4.3` / `S2:p4.3` or `page 4`; disambiguates short quotes |
| `evidence_type` | no | `direct` (default), `table`, `figure`, `calculation`, `inference`, `background`, `method` |
| `kind` | no | `finding` (default), `comparison`, `interpretation`, `method`, `background`, `limitation`, `recommendation`, `definition`, `hypothesis` |
| `certainty` | no | `definite`, `hedged`, `speculative` (default: `hedged` if the text contains a hedge word) |
| `note` | for calculation/inference | the arithmetic or reasoning step |

### Answer row

`id` (case question id), `answer`, `status` (`answered`, `partially_answered`, `not_reported`,
`cannot_determine`, `conflicting`), `assertion` (the answer as a self-contained sentence; becomes a
nanopublication), `quote`/`at`, optional `value`, `unit`, `note`, `evidence_type`.

### Verdict row

`id` (case statement id), `verdict` (`supported`, `partially_supported`, `contradicted`, `not_reported`,
`cannot_determine`), `explanation`, `corrected` (what the paper actually says, for `contradicted`),
`quote`/`at`, `evidence_type`.

## 2. Evidence record (*script*)

Produced for every located quote and attached to its item.

| Field | Meaning |
| --- | --- |
| `quote` | the source's own text for the span (not the agent's copy) |
| `source_id`, `pid` | source and paragraph id (`S1:p4.4`) |
| `page` | 1-based physical PDF page index |
| `page_label` | printed page number when it differs (PDF page labels or running footer numbers) |
| `section` | heading the paragraph belongs to; abstract parts are `Abstract — Results` etc. |
| `start`, `end` | character offsets in the paragraph text of `/app/work/doc.json` (`end_pid`/`end_offset` when the span continues into the next paragraph) |
| `prefix`, `suffix` | up to 40 characters around the span (W3C TextQuoteSelector) |
| `match` | `exact`, `normalized` (same letters/digits, different spacing or glyphs), `elided`, `fuzzy` (≥ 86 % similar; replaced by the source text) |
| `similarity` | 0–1 |
| `ambiguous_matches` | how many places the quote occurs when > 1 |
| `rects`, `highlight` | page rectangles (PDF points) and the highlighted page image `evidence/S1-page-004.png` |
| `locator` | one readable line: file, PDF page, printed page, section, paragraph, offsets |
| `role`, `auto` | `context` / `true` when build attached the sentence that states a number the item uses |

## 3. Canonical assertion (*script* unless noted)

`id`, `np_id` (stable IRI `https://w3id.org/nanopub-claims/<case>/<id>-<hash12>`; hash of case, id, text and
quotes), `text`*, `subject`*, `predicate` (vocabulary id), `predicate_label`, `predicate_iri`,
`relation_text`*, `object`*, `qualifiers`*, `kind`*, `certainty`*, `evidence_type`*, `evidence` (records
above), `page`, `section` (of the first evidence), `issues` (check codes, `docs/RULES.md`),
`check_status` (`verified`, `warning`, `failed`), `confidence` (0–1) and `confidence_basis` (readable
reason). Fields marked * come from the draft.

## 4. `result.json`

Shaped by the case's `output_contract`:

- **JSON Schema contracts**: every property is filled by name. Nested objects are filled recursively from
  the same item (e.g. `assertion{text,subject,predicate,object,qualifiers}`,
  `provenance{evidence_quote,page,section,evidence_type}`, `pubinfo{confidence,confidence_basis}`). Types and
  enums are coerced; violations are listed in the receipt.
- **Description or list contracts**: each field gets a role by name and description (English or Chinese):
  case id, status, source, assertions, answers, verdicts, evidence, uncertainties, change log, summary. List
  fields receive the canonical flat items; when the contract keys are Chinese, item keys are Chinese too
  (`编号, 断言, 主体, 关系, 客体, 限定条件, 原文证据, 页码, 章节, 段落编号, 定位, 证据类型, 置信度, 置信度依据, 标识符`).
- If the contract has no answers or verdicts field, answers and verdicts are also written as assertions in
  the assertion field.

Added when the contract allows extra keys: `status_reason`, `uncertainties` (if not already a contract
field), `limitations`, `change_log` (one entry per prepare/build: time, drafts, counts, status), `exports`,
`generated_by`.

### Status

| Value | When |
| --- | --- |
| `success` | split: every requested block has at least one checked assertion and no item fails; QA/verify: every case item is resolved (answered with located evidence, or explicitly `not_reported` / `cannot_determine`) and no item fails |
| `partial` | something is missing or still fails; `status_reason` names it |
| `cannot_determine` | no readable text, or the agent says the material does not allow a decision |
| `refused` | the agent declines (reason required) |

### Uncertainty entries

`{"item": id|null, "type": ..., "text": ...}` with `type` one of `agent_note`, `not_reported`,
`cannot_determine`, `conflicting`, `partially_answered`, `not_answered`, `unverified_assertion`,
`metadata_missing`, `extraction`, `scope_gap`.

### Source object

`title`, `authors`, `year`, `doi`, `arxiv_id`, `venue`, `version`, `url` (DOI or arXiv URL), `language`,
`file`, `sha256`, `pages`, `page_labels`, `citation` (when printed), `found_at` (where each value was found,
or `agent-confirmed; found at p1.2` / `agent-supplied; not found verbatim in the text`).

## 5. Exports

| File | Content |
| --- | --- |
| `nanopubs.trig` | one nanopublication per checked item; graphs `…/Head`, `…/assertion` (triple, labels, `hycl:AIDA-Sentence` statement with `rdf:subject/predicate/object`, qualifiers), `…/provenance` (`prov:wasDerivedFrom` DOI or `urn:sha256`, `oa:Annotation` with `oa:TextQuoteSelector` exact/prefix/suffix and an RFC 3778 `page=N` `oa:FragmentSelector`, paragraph, section, match type, source description), `…/pubinfo` (`dct:created`, creator, CC BY 4.0, `npx:introduces`, confidence and basis) |
| `nanopubs.jsonld` | the same quads as JSON-LD named graphs |
| `assertions.csv` | one row per assertion × evidence span |
| `report.md` | source and metadata provenance, scope coverage, item tables, uncertainty, check findings |
| `evidence/S1-page-NNN.png` | PDF pages with each located quote highlighted and labelled by item id (PyMuPDF) |

Work files (`/app/work`): `brief.md` (prepare output), `paper.md`, `scope.md`, `doc.json` (paragraphs),
`state.json`, `build.json` (canonical items and issues), `receipt.txt` (last build receipt), `changes.json`.
