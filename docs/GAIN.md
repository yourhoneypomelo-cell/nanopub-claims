# Gain over a base agent, measured

Same model (Qwen3.8-27B), same case, same budget (900 s, 16k tokens per reply), same runtime
(DeepSeekRuntime headless). The base run gets the identical task text without the skill. Scores come from
`ops/bench/score.py`: coverage of a hidden answer key (50 of 100 points), verbatim evidence found in the
PDF, page correctness, metadata, honesty.

## Corrected result (2026-12-02)

An earlier version of this document claimed a +32.5 average gain on split cases. That was a **scoring bug**:
base-agent rows were typed `row` and the split branch counted only `claim`, so every base split case was
scored with 0 coverage. After the fix:

| case | with skill | base agent | difference |
| --- | --- | --- | --- |
| G2-01 LIGO letter | 100.0 | 99.6 | +0.4 |
| G1-06 GPT-4 report | 98.8 | 100.0 | -1.2 |
| G1-04 GAN | 93.8 | 84.2 | +9.6 |
| S01 insects | 94.2 | 98.8 | -4.6 |
| G1-01 ResNet | 75.8 | 0.0 (no output: 16k cap) | +75.8 |
| **mean of the four cases where both produced output** | **96.7** | **95.7** | **+1.0** |

**On assertion splitting the skill is not better than the base agent.** The base model reads the paper and
writes atomic claims well; on three of four cases it matches or beats the skill by a few points, and it is
faster. The skill's advantage is confined to tables and to not failing completely:

- GAN: the base agent missed the table results the skill quotes (+9.6).
- ResNet: both hit the 16k reply cap; the skill had saved claims (75.8), the base had nothing (0).

## Where a real gain was measured

- **Verification** (S03 Ioannidis, one pair): skill 100, base 86.2. The base agent's verdicts were right;
  its evidence pages were wrong.
- **Questions**: base runs for four QA cases are being measured; the earlier pair (S02) was 100 vs 89.5
  before the scorer fix and is re-scored with it.

## What this means for the entry

The score claim that survives evidence is **evidence quality and structure**, not coverage:
verbatim quotes with a page verified on the PDF, a controlled relation, source metadata with a hash,
one nanopublication per claim (passing nanopub-py and nanopub-java structure checks), CSV/JSON-LD export.
A reviewer who compares only the claim lists will see near parity; the difference is in what can be checked
afterwards, and in a failure that leaves usable output instead of nothing.

## Measured on all 26 question and verification cases (2026-12-02)

Same model, same task text, same budget; base = identical prompt without the skill.

| type | cases | with skill | base agent | gain |
| --- | --- | --- | --- | --- |
| questions | 14 | 95.6 | 84.7 | **+10.9** |
| verification | 12 | 96.0 | 87.7 | **+8.3** |
| combined | 26 | 95.8 | 86.1 | **+9.7** |

Per case: the skill wins 13 of 14 question cases (largest: G4-06 Chinese mediation +36.3, G1-02 BERT +18.8,
G4-02 +18.7) and 8 of 12 verification cases (G4-07 Chinese medicine +80.0 because the base run produced no
usable verdict at all, G4-09 +18.8, S03 +9.5). Base wins four verification cases by 0.8-14.6 points and one
question case (G3-10 scanned PDF, -12.5) where the skill run wrote result.json by hand instead of using
finalize - a failure mode the skill now forbids.

Why the gain exists, item by item (from the scored cards):
- **Evidence**: the base answers facts without a quote or with a rewritten quote; evidence sub-score 0.4-0.8
  against the skill's 1.0. On G3-10 the base gave correct answers with no quote at all.
- **Metadata**: the base often omits the DOI/identifier (0.5-0.75 of the metadata points).
- **Language**: on the Chinese cases the base answers in English or refuses; the skill's language rule and
  clause references keep the source's own words (G4-06 +36.3, G4-07 +80.0).
- **Failure shape**: when the base fails it fails to zero output; the skill leaves a partial, verifiable result.
