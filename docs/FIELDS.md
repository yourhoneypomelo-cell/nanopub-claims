# Field dictionary (nanopub-claims 1.0.0)

All enumerated values come from `resources/vocab.json`. "Computed" fields are written by `finalize`; values
for them in `draft.json` are ignored.

## result.json (top level)

| Field | Type | Meaning |
| --- | --- | --- |
| `case_id` | string | From `case.json` (`case_id`, `caseId`, `id`); else the input directory name |
| `run_status` | enum | `success`, `partial`, `cannot_determine`, `refused`, `failed` (computed; `refused`/`failed` may come from the draft) |
| `status_reason` | string | Why that status, including material problems |
| `task_summary` | string | One line from the draft |
| `sources[]` | array | One per material (below) |
| `claims[]` | array | Assertions (below) |
| `answers[]` | array | Answers to explicit questions in the case |
| `quality_summary` | object | Counts by support status and issue code, evidence located/total, the rule table |
| `uncertainties[]` | strings | Not reported items, unsupported claims, hedged claims, empty contract fields, material problems |
| `limitations[]` | strings | Scope limits of this run |
| `change_log[]` | strings | Every change finalize made to the draft (quote replaced by source span, pid corrected, renumbering) |
| `exports` | object | File names of the exports and the TriG syntax check result |
| *contract fields* | any | Every field named in the case's `output_contract`, filled from the matching part of the result (claims, evidence, sources, status, uncertainties...) or from a same-named top-level field of the draft |

## sources[]

| Field | Meaning |
| --- | --- |
| `source_id` | `S1`, `S2`, ... in the order materials were found |
| `file` | Path of the material (or `case.json/<pointer>` for inline text) |
| `format`, `page_count`, `paragraph_count` | What was extracted |
| `sha256` | Hash of the file read, so the same version can be checked later |
| `extraction` | `backend` (pymupdf, pdftotext, pdfplumber, pypdf, tesseract-ocr, text, markup-strip), `ocr`, `errors` |
| `metadata` | `title`, `authors[]`, `year`, `doi`, `arxiv_id`, `pmid`, `pmcid`, `venue`, `version`, `url`, `publisher`, `license` |
| `metadata_basis` | For each metadata field: `value`, `basis` (`case.json`, `pdf_metadata`, a paragraph id, `derived_from_doi`), `confidence` |
| `metadata_missing` | Required fields not found: title, authors, year, an identifier |
| `iri` | `https://doi.org/<doi>`, arXiv/PubMed URL, or `urn:sha256:<hash>` when no identifier exists |

## claims[]

| Field | Type | Meaning |
| --- | --- | --- |
| `claim_id` | string | `C01`, `C02`, ... |
| `statement` | string | One self-contained sentence stating one claim |
| `subject`, `object` | string | Terms as the paper uses them |
| `subject_type`, `object_type` | enum | `entity_types` in vocab |
| `relation` | enum | `relation_types` in vocab (e.g. `increases`, `decreases`, `causes`, `correlated_with`, `not_associated_with`, `has_property`, `outperforms`, `other`) |
| `relation_text` | string | Free text when `relation` is `other` |
| `relation_iri` | IRI/null | Computed: RO/SIO IRI of the relation, if one exists |
| `triple` | [s, r, o] | Computed |
| `qualifiers[]` | {type, value} | Conditions: population, organism, location, time, dose, metric, dataset, baseline, ... |
| `claim_type` | enum | `finding`, `quantitative_finding`, `comparison`, `method`, `hypothesis`, `background`, `definition`, `limitation`, `negative_finding` |
| `certainty` | enum | `asserted`, `hedged`, `speculative`, `negated` |
| `evidence[]` | array | Below |
| `quality_issues[]` | array | Computed: `{code, severity, message, detail}` |
| `support_status` | enum | Computed: `supported`, `partially_supported`, `not_supported`, `contradicted` |
| `confidence` | 0..1 | Computed rule score; `confidence_basis` lists each factor |
| `duplicate_of` | string | Computed when a near-duplicate exists |

## claims[].evidence[]

| Field | Meaning |
| --- | --- |
| `evidence_id` | `C01-E1` |
| `quote_submitted` | What the draft gave |
| `span` | Computed: the words as they appear in the source (identical to the quote on an exact match) |
| `match` | Computed: `exact`, `fuzzy` (similarity >= 0.88; span replaces the quote), `not_found` |
| `similarity` | Computed: 1.0 for exact |
| `pid`, `pids` | Paragraph id(s) `S1:p<page>.<n>`; two when the span crosses a paragraph/page boundary |
| `page` | 1-based page of the PDF file (not the printed page number) |
| `section` | Nearest heading above the paragraph |
| `sentence` | Sentence(s) containing the span |
| `char_start`, `char_end` | Offsets in the paragraph text of `doc_<S>.json` (exact matches) |
| `bbox` | PDF block bounding box [x0, y0, x1, y1] in points (PyMuPDF backend) |
| `evidence_type` | `direct_statement`, `direct_data`, `indirect_inference`, `citation` |
| `stance` | `supports` or `contradicts` |
| `inference_note` | Required for `indirect_inference` |
| `not_found_reason`, `closest_pid` | When not located |

## answers[]

`question_id`, `question`, `answer`, `status` (a `support_status` value, incl. `not_reported`,
`cannot_determine`), `evidence[]` (as above), `claim_ids[]`. An answer marked `supported` without any located
evidence or linked claim is downgraded to `cannot_determine`.

## How to go back to the source

1. Open the file in `sources[].file`; check `sha256`.
2. Go to `evidence.page` (PDF page index, 1-based).
3. Search the `span` text; `section` and `sentence` give context. `bbox` gives the block on the page.
