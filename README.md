# nanopub-claims 2.0 — evidence-bound assertions from scientific papers

Contest: 阅读14｜Nanopublication (`product-arena-09-0e8befd4`). A Skill for agent harnesses (DeepSeek Harness,
Claude Code, Codex, …) that turns a paper into **atomic assertions, answers or verdicts, each bound to a
verbatim quote with its PDF page, paragraph, section, character offsets and page highlight**, plus
bibliographic provenance, and writes the case's `result.json` and nanopublication exports.

拆得细 (one fact per assertion, conditions kept) · 对得上 (the script locates every quote in the source and
stores the source's own span) · 追得回 (DOI/title/authors/year/version with where each was found, file
SHA-256, printed page numbers) · 读得懂 (contract-shaped JSON, TriG/JSON-LD nanopublications, CSV, report).

## How it works

```
prepare  ─ extract text (PyMuPDF → poppler → pdfplumber → pypdf → Tesseract OCR), detect metadata,
           map the requested scope to PDF pages, write scope.md / paper.md, initial result.json
agent    ─ reads scope.md, writes draft-01.json, draft-02.json … (assertions | answers | verdicts with quotes)
build    ─ locate each quote → evidence record; check numbers, hedges, negation, self-containment,
           duplicates; confidence from evidence; project onto output_contract; write result.json,
           nanopubs.trig/.jsonld, assertions.csv, report.md, evidence/*.png; print a short receipt
```

The agent never transcribes page numbers, offsets or metadata, and never writes `result.json` by hand. The
receipt names each failing item with a concrete fix, so a typical case needs 10–20 tool calls.

## Use

```bash
S=/skills/weekly-skill/scripts           # or <this folder>/scripts
python3 $S/np.py prepare                 # --input /input --work /app/work --output /app/output (defaults)
# read /app/work/scope.md, write /app/work/draft-01.json (format: SKILL.md)
python3 $S/np.py build                   # repeat after each new draft file; stop at READY
python3 $S/np.py find "phrase"           # locate a passage
python3 $S/np.py page 6                  # one page with table columns kept (+ PNG)
python3 $S/selftest.py                   # offline self-test, expects "failed": 0
```

Try it on the synthetic example: `python3 scripts/np.py prepare --input examples/minimal/input --work /tmp/w
--output /tmp/o`, copy `examples/minimal/draft-01.json` to `/tmp/w/`, then `python3 scripts/np.py build --work
/tmp/w --output /tmp/o`. The expected outputs are in `examples/minimal/output/` (marked as examples).

## Requirements

Python 3.8+ standard library. PDF text needs one of PyMuPDF (`fitz`), poppler `pdftotext`, pdfplumber or
pypdf; page highlights and rectangles need PyMuPDF; scanned PDFs need Tesseract (`eng`, `chi_sim`) and a page
renderer (PyMuPDF or `pdftoppm`); rdflib, when present, validates the TriG. Missing tools degrade to the next
backend and are reported in `result.json` (`limitations`, `uncertainties`). No network access is used.

## Files

| Path | Purpose |
| --- | --- |
| `SKILL.md` | the agent-facing workflow, draft format and quality rules |
| `scripts/np.py` | CLI: `prepare`, `build`, `find`, `page` |
| `scripts/nplib/extract.py`, `textnorm.py` | PDF/text/markup/image extraction with column order, running-header removal, cross-page links, OCR |
| `scripts/nplib/source.py` | case reading, materials, page labels, metadata with locations, scope → pages, reading files |
| `scripts/nplib/locate.py` | quote → exact source span (exact, normalised, continued, elided, approximate) |
| `scripts/nplib/checks.py` | check codes and evidence-based confidence |
| `scripts/nplib/contract.py` | output_contract projection (JSON Schema, field descriptions, field lists; EN/ZH) |
| `scripts/nplib/export.py` | nanopublication quads → TriG/JSON-LD, CSV, report, highlighted pages |
| `scripts/nplib/draft.py` | lenient draft parsing and merging |
| `resources/vocab.json` | predicates with ontology IRIs and EN/ZH cue words; controlled values |
| `docs/FIELDS.md`, `docs/RULES.md`, `docs/PREDICATES.md` | field dictionary, extraction rules and check codes, predicate table |
| `docs/BENCHMARK.md` | measured paired runs (base vs Skill) and how to reproduce them |
| `examples/` | synthetic minimal case, draft and outputs; 20 example assertions |
| `benchmark/cases.json` | reusable question set of open-access papers with checkable key facts |

## Scope and limits

- Works on any task phrased as assertion decomposition, question answering or statement verification over
  PDFs, text, HTML/JATS or images; other reading tasks can still use `assertions` plus `fields`.
- Mechanical checks cover location, numbers, hedges, negation, citations, duplicates and self-containment.
  Entailment, relation direction and completeness remain the reading agent's judgement (see RULES §6).
- Text inside figures is not read; figure values are reported only when the text or caption states them.
- Quotes follow the PDF text layer. Some PDFs map symbols to wrong glyphs (`=` as `¼`, `<` as `,`); the
  quote keeps the layer's characters so it can be found again, and the agent notes the glyph issue.
- Identifiers are local, stable IRIs; publishing to a nanopublication server (trusty URIs, signing) is a
  separate step, e.g. with nanopub-py.

## Maintenance

Version 2.0.0 (December 2026). Issues and changes: the GitHub repository in `GITHUB_URL.txt`. The vocabulary
is versioned in `resources/vocab.json`; `docs/PREDICATES.md` is generated from it. Licence: CC BY 4.0 for
docs and outputs, MIT for code.
