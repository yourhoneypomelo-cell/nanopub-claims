# nanopub-claims 2.0 — evidence-bound assertions from scientific papers

Contest: 阅读14｜Nanopublication (`product-arena-09-0e8befd4`). A Skill for agent harnesses (DeepSeek Harness,
Claude Code, Codex, …) that turns a paper into **atomic assertions, answers or verdicts, each bound to a
verbatim quote with its PDF page, paragraph, section, character offsets and page highlight**, plus
bibliographic provenance, and writes the case's `result.json` and nanopublication exports.

拆得细 (one fact per assertion, conditions kept) · 对得上 (the script locates every quote in the source and
stores the source's own span) · 追得回 (DOI/title/authors/year/version with where each was found, file
SHA-256, printed page numbers) · 读得懂 (contract-shaped JSON, TriG/JSON-LD nanopublications, CSV, report).

## 中文导读

| 题目关注点 | 本 Skill 的做法 | 可核验的产物 |
| --- | --- | --- |
| 拆得细 | SKILL.md 给出原子断言判据（一事实、一主体一关系一客体、保留条件/限定/对照组/单位、保留对冲与否定、他人研究标为 background、作者解释标为 interpretation） | `result.json` 每条断言的 `text/subject/predicate/object/qualifiers/kind/certainty` |
| 对得上 | Agent 只抄原文片段，脚本在抽取文本中定位并替换为原文自身的片段，记录 PDF 页码、印刷页码、章节、段落 id、字符偏移；数字必须出现在证据中；同段落中的上下文数字自动补证 | `evidence_quote/page/section/paragraph/locator`，`evidence/*.png` 高亮页 |
| 追得回 | 题名、作者、年份、DOI/arXiv、期刊、版本逐项记录“在哪里找到的”；文件 SHA-256；DOI 作为 nanopub 的 `prov:wasDerivedFrom` | `source.found_at`，`nanopubs.trig` provenance 图 |
| 读得懂 | 按案例 `output_contract`（JSON Schema / 字段说明 / 字段列表，中英文）自动填充并校验；导出 TriG、JSON-LD、CSV、报告 | `result.json`、`nanopubs.trig`（rdflib 可解析）、`assertions.csv`、`report.md` |
| 质量检查 | 按题面五类问题汇总：断言过宽、证据不足、关系类型错误、主体混淆、来源缺失（另有证据非最小、重复、超范围） | `result.json.quality_summary`，`report.md` 分类表，检查码见 `docs/RULES.md` |
| 异常处理 | 扫描件自动 OCR 并标注；无材料/无文本层给出 `cannot_determine`；找不到证据的断言被阻断并进入 `unresolved`；未报告项 `not_reported`；冲突与字段缺失逐项列出 | `status_reason`、`uncertainties`/`unresolved`、`limitations`、`change_log` |

调用：`python3 /skills/weekly-skill/scripts/np.py prepare` → 读 `/app/work/scope.md` → 写 `draft-01.json` →
`np.py build`（看到 READY 即停止）。字段字典 `docs/FIELDS.md`，规则与检查码 `docs/RULES.md`，谓词表
`docs/PREDICATES.md`，实测对照 `docs/BENCHMARK.md`，示例 `examples/`（合成示例，非正式案例结果）。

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
