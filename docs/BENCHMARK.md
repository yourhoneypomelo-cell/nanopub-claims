# Measured gain: paired runs with and without the Skill

All numbers below are measured, not estimated. They come from local runs of the real DeepSeek Harness
(dsh 0.2.2-rc.5, headless) with model `cn:deepseek-v4.1-flash`, under the contest budget enforced inside the
harness: at most 64 model requests, 900 s wall clock and 16,384 tokens per reply. "Base" is the same harness,
model, case input, prompt and budget with no Skill installed; base and Skill runs of one repetition were
started in the same minutes on the same gateway. Hidden contest cases, the official judge and the official
model were not available; these are local cases from `benchmark/cases.json`.

## 1. Paired runs (repetitions 110 and 112, December 2026)

| Case (task) | Run | Base: result · time · requests · output tokens | Skill: result · time · requests · output tokens |
| --- | --- | --- | --- |
| Kirsch 2008, PLoS Med (wide split, 3 blocks) | r110 | 97.3 · **900.9 s timeout** · 55 · 67.7k | 97.9 · 330.2 s · 24 · 27.7k |
| | r112 | 89.2 · 521.5 s · **request cap hit** · 62 · 59.3k | 84.3* · 401.2 s · 18 · 29.8k |
| MDPI Buildings civil engineering (wide split, Abstract + §4 + §5) | r110 | **no result** (reply token cap) · 274.6 s · 23 · 25.1k | 87.3 · 452.4 s · 22 · 25.9k |
| | r112 | **no result** (reply token cap) · 205.8 s · 12 · 24.7k | 98.5 · 252.2 s · 16 · 28.0k |
| Chinese psychology mediation (6 questions, 1 not reported) | r110 | 98.8 · 223.0 s · 16 · 10.8k | 100 · 240.0 s · 14 · 7.0k |
| | r112 | — | 100 · 97.1 s · 9 · 4.5k |
| Adam, arXiv (verify 6 statements) | r110 | 98.8 · 280.6 s · 30 · 13.6k | 98.8 · 172.6 s · 10 · 5.7k |
| | r112 | — | 93.8 · 114.2 s · 12 · 5.8k |

"Result" is the project's local proxy rubric (0–100): output-contract completeness, coverage of the key
findings or answers, quotes independently found on the cited page, metadata, and no forbidden overclaims.
It is a proxy, not the contest score. *Kirsch r112 split every composite result into separate atomic
assertions (9.60, 7.80 and 1.80 HRSD points each on its own); the proxy key expects the three values in
one item, so it marks two findings missing although all values are present with verified quotes.

What the runs show:

- **Completion on wide splits.** Without the Skill, the model failed 3 of 4 wide-split runs: two produced
  no `result.json` at all (a reply hit the 16k token cap while writing the whole result), one timed out at
  900 s and one exhausted the 64-request cap. With the Skill all 4 completed, each in 252–452 s, because
  results are saved incrementally in small draft files and `build` writes the contract-shaped result.
- **Efficiency.** Summed over the four r110 pairs, the Skill used 70 instead of 124 model requests (−44 %),
  1,195 s instead of 1,679 s (−29 %, although the base Kirsch run was cut off at 900 s) and 66.2k instead of
  117.2k output tokens (−44 %). Per pair: requests 55→24, 23→22, 16→14, 30→10.
- **Answer quality on short tasks** was already high without the Skill (98.8); the Skill matched or
  slightly exceeded it while adding the verifiable evidence below.

## 2. Evidence properties of the same outputs (r110)

Measured with `benchmark/compare_outputs.py`, which locates every quoted string in the PDF with the Skill's
locator and compares the stated page with the page where the words are.

| Measure | Kirsch base | Kirsch Skill | Chinese QA base | Chinese QA Skill | Adam base | Adam Skill |
| --- | --- | --- | --- | --- | --- | --- |
| items with a quote | 81 | 71 | 6 | 11 | 6 | 6 |
| quotes found verbatim in the PDF | 77 (95 %) | 71 (100 %) | 4 (67 %) | 11 (100 %) | 6 | 6 |
| stated page correct | 77 | 71 | 4 | 11 | 6 | 6 |
| predicates from a controlled vocabulary | 1 of 81 | 71 of 71 | — | 6 of 6 | — | — |
| source metadata fields (title, authors, year, DOI/ID, version) | 5 | 5 | 3 | 5 | 2 | 4 |
| nanopublication TriG that parses (rdflib) | no | yes | no | yes | no | yes |
| character offsets, paragraph ids, highlighted page images | no | yes | no | yes | no | yes |

The base model writes good prose answers but paraphrases some quotes, mixes printed and PDF page numbers,
invents free-form predicates (`has_benefit_of_magnitude`) and produces no machine-readable nanopublications.
With the Skill every exported item is bound to a span the script found in the file.

## 3. Coverage of other formats (Skill only, single runs)

| Case | Result | Time | Requests | Note |
| --- | --- | --- | --- | --- |
| Scanned PDF, night-sky light pollution (QA, OCR) | 100 | 363 s | 22 | text from Tesseract OCR, flagged in `uncertainties` |
| Chinese medical review (verify, Chinese contract) | 98.8 | 106 s | 8 | Chinese item keys in `result.json` |
| Event Horizon Telescope (split, 4 blocks on given pages) | 85.4 | 231 s | 18 | |
| ResNet, arXiv (split, list contract) | 72.1 | 653 s | 61 | the model kept polishing style warnings after READY until the request cap; the receipt now separates blocking errors, optional meaning checks and style notes, and shows elapsed minutes |

## 4. Earlier iterations (same cases, before the fixes they motivated)

| Run | Observation | Change made |
| --- | --- | --- |
| r101 QA | `at` given as a list crashed `build`; the model then read the script source | lenient `at` lists; per-row error isolation; friendly error text |
| r103 Civil | "Section 4"/"Section 5" not mapped, coverage reported for one merged block, READY too early, 858 s | numbered and Roman section mapping, table/figure references, READY only with mapped coverage (r110: 452 s, r112: 252 s) |
| r101 Kirsch | a sentence broken by a page break and captions was matched approximately | continuation matching across captions; fuzzy matching restricted to one text block |

## 5. Reproduce

```bash
# one paired run (local harness wrapper from the development workspace)
python ops/sim/run_dsh.py --case <case dir> --mode base|skill --rep N --model cn:deepseek-v4.1-flash --skill-src <this folder>
# evidence comparison of two outputs for the same paper
python3 benchmark/compare_outputs.py --paper paper.pdf --a base/result.json --b skill/result.json --names base,skill
```

Limits: Windows host with a shared, sometimes congested gateway (times vary by up to 3× between
repetitions; compare pairs, not runs from different repetitions); 2 repetitions per paired case; proxy rubric
written by the project; hidden contest cases and the official judge may weigh things differently.
